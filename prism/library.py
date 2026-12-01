"""The books, searchable: a page index over the Book panel's shelf.

Prism's constructions come out of the books, so the question people actually
have is not "what is on page 95" but "where does Coxeter prove the
fundamental theorem". That needs the text, and both books on the shelf carry
a text layer — they are scans, but OCR'd ones — so `QPdfDocument.getAllText`
is enough and nothing new has to be installed.

**The text is extracted once, into plain Python data.** Searching then
touches no Qt at all, which is what lets the Assistant's worker thread answer
a search without marshalling anything back to the GUI thread. Only
:meth:`Library.load` goes near `QPdfDocument`.

Ranking is BM25 over pages. Not embeddings: two books are 471 pages and 780k
characters, the queries are about named theorems and technical terms that
appear literally on the page, and the measured results put the right chapter
in the top three without a model, a store or a dependency. What BM25 gets
wrong it gets wrong at rank 1 — a query full of common words like
"projective" and "theorem" can favour a chapter that merely says them often
— and the cure for that is the assistant *reading* the candidates before it
answers, which it can do in the same turn.

Two things the books taught us, both handled here:

- **The printed page number is not the PDF's page index.** Coxeter runs a
  constant offset of 11; Whicher prints chapter-relative numbers like
  ``IV/116``. So a printed page is a *label*, a string, not a number, and
  :meth:`Library.printed_label` reports whatever that book actually prints.
- **The OCR is dirty** (``CORRELAnONS``, ``dis`` for ``d is``), so an exact
  phrase search would miss. Tokenised scoring absorbs it; a "find this
  sentence verbatim" feature would not.
"""

import gzip
import hashlib
import json
import math
import os
import re
from collections import Counter

#: Bump when the stored shape changes, so old caches are ignored rather than
#: misread. A cache is a convenience; a wrong one is a bug.
INDEX_VERSION = 1

#: How many hits a search returns when nothing else is asked for.
SEARCH_LIMIT = 5

#: How much of the page to quote around the match.
SNIPPET_CHARS = 320

#: BM25's two knobs, at their ordinary values. Term saturation, and how much
#: to discount a long page.
K1 = 1.5
B = 0.75

#: A word, for indexing: letters, with apostrophes and hyphens inside it.
#: Numbers are left out deliberately — the books are full of page, figure and
#: theorem numbers, and they drown real terms.
_WORD = re.compile(r"[a-z][a-z'\-]+")

#: A chapter-relative printed number, as Whicher sets them: ``IV/116``.
_CHAPTER_PAGE = re.compile(r"\b([IVXL]{1,5})\s*/\s*(\d{1,3})\b")

#: A bare printed page number in a header or footer.
_PLAIN_PAGE = re.compile(r"\b(\d{1,3})\b")

#: How long to wait for a PDF to become ready before giving up on it.
LOAD_CEILING_MS = 20000

#: How much of the top and tail of a page to read a printed number out of.
_EDGE_CHARS = 160

#: What proportion of pages must agree before a constant offset is believed.
_OFFSET_CONFIDENCE = 0.2


#: Words dropped from a query and from the index.
#:
#: Measured, not assumed. The question people actually ask is "where does
#: Coxeter prove the fundamental theorem", and before this the query's own
#: filler — ``where``, ``does``, ``prove`` — pulled an exercises page to
#: rank 1 and pushed Coxeter's statement of the theorem to rank 4. These are
#: ordinary English function words plus the few that a book about geometry
#: uses on every page without saying anything ("let", "any", "same"), which
#: is the same reason: a term on every page distinguishes none of them.
STOP_WORDS = frozenset("""
    the a an and or but if then than that this these those there here
    is are was were be been being am
    do does did doing done
    have has had having
    will would shall should can could may might must
    of in on at to from by for with without into onto upon about as
    it its it's they them their we us our you your he him his she her
    i me my one two also not no nor so such only very more most much many
    any some all both each other another same own just now when where which
    who whom whose what why how while whether because since although though
    let us take taken see seen consider considered thus hence therefore
    say said shall also upon per via ie eg etc cf
""".split())

#: How many of a query's words may be stop words before the stop list is
#: ignored. A search for "the one" is a search for something, and answering
#: it with nothing because every word was filler is worse than answering it
#: badly.
_STOP_FLOOR = 1


def match_book(shelf: list, name: str) -> int:
    """Which book on a shelf a name refers to.

    Matched on a case-insensitive substring of the display name, then of the
    filename, because the name people and assistants use is "Coxeter", not
    "Projective Geometry - Coxeter (1987)". **Several matches is no match**:
    "geometry" is in both titles on this shelf, and turning to one of them
    arbitrarily would be worse than saying so.

    Args:
        shelf: Entries with ``name`` and ``path``, as
            :func:`prism.settings.books` gives them.
        name: A name, or part of one. Empty matches the only book, if there
            is exactly one.

    Returns:
        The index on the shelf, or ``-1`` when nothing matches or more than
            one does.
    """
    if not name or not name.strip():
        return 0 if len(shelf) == 1 else -1
    wanted = name.strip().lower()
    matched = [i for i, entry in enumerate(shelf)
               if wanted in str(entry.get("name", "")).lower()]
    if len(matched) != 1:
        matched = [i for i, entry in enumerate(shelf)
                   if wanted in os.path.basename(str(entry.get("path", ""))).lower()]
    return matched[0] if len(matched) == 1 else -1


def tokens(text: str) -> list:
    """The words of a piece of text, as indexing sees them.

    Args:
        text: Any text.

    Returns:
        Lower-cased words, with numbers and :data:`STOP_WORDS` left out.
    """
    return [word for word in _WORD.findall(text.lower())
            if word not in STOP_WORDS]


def query_tokens(text: str) -> list:
    """The words of a query, as searching sees them.

    Like :func:`tokens`, except that a query made of nothing but filler
    keeps its words rather than becoming no query at all.

    Args:
        text: What was asked for.

    Returns:
        The words to score against.
    """
    kept = tokens(text)
    if len(kept) >= _STOP_FLOOR:
        return kept
    return _WORD.findall(text.lower())


class Hit:
    """One page that answered a search."""

    def __init__(self, book: str, page: int, score: float, snippet: str,
                 printed: str = ""):
        """
        Args:
            book: The book's display name, as the shelf gives it.
            page: The zero-based PDF page index, which is what turns the
                Book panel to it.
            score: Its BM25 score. Comparable within one search, meaningless
                between two.
            snippet: Some of the page, around the match.
            printed: What that page prints as its own number, if anything.
        """
        self.book = book
        self.page = page
        self.score = score
        self.snippet = snippet
        self.printed = printed

    def where(self) -> str:
        """The page named the way a person would name it.

        Returns:
            Something like ``Coxeter 1987, printed page 34 (PDF page 45)``,
                falling back to the PDF page alone when the book prints no
                number this index could read.
        """
        if self.printed:
            return (f"{self.book}, printed page {self.printed} "
                    f"(PDF page {self.page})")
        return f"{self.book}, PDF page {self.page}"

    def __repr__(self) -> str:
        return f"<Hit {self.where()} score={self.score:.1f}>"


class BookIndex:
    """One book's pages, tokenised and scored. Plain data, no Qt."""

    def __init__(self, name: str, path: str, pages: list):
        """
        Args:
            name: The book's display name.
            path: Where the PDF is, for cache invalidation.
            pages: The text of every page, in order.
        """
        self.name = name
        self.path = path
        self.pages = pages
        #: Term counts per page, and each page's length in words. The
        #: *corpus* statistics — how rare a term is, how long a page is on
        #: average — deliberately do not live here: see
        #: :meth:`Library._corpus`.
        self.counted = [Counter(tokens(text)) for text in pages]
        self.lengths = [sum(counted.values()) for counted in self.counted]
        self._labels = self._read_printed_labels()

    # -- What the book prints as its own page numbers ----------------------

    def _read_printed_labels(self) -> dict:
        """Work out what each page prints as its number.

        Two forms, because the two books on the shelf use two: a
        chapter-relative label like ``IV/116``, read straight off the page,
        and a plain number, which is believed only as a **constant offset**
        agreed by a fifth of the book. One page's stray number means
        nothing; 139 pages agreeing that the offset is 11 is the book's
        pagination.

        Returns:
            ``{page index: printed label}``, holding only the pages a label
                could actually be read for.
        """
        labels = {}
        votes = Counter()
        for page, text in enumerate(self.pages):
            edges = text[:_EDGE_CHARS] + "\n" + text[-_EDGE_CHARS:]
            chapter = _CHAPTER_PAGE.search(edges)
            if chapter:
                labels[page] = f"{chapter.group(1)}/{chapter.group(2)}"
                continue
            for number in _PLAIN_PAGE.findall(edges):
                value = int(number)
                if 0 < value <= page:
                    votes[page - value] += 1
        if not votes:
            return labels
        offset, agreed = votes.most_common(1)[0]
        if agreed < len(self.pages) * _OFFSET_CONFIDENCE:
            return labels  # no settled pagination; say nothing rather than guess
        for page in range(offset + 1, len(self.pages)):
            labels.setdefault(page, str(page - offset))
        return labels

    def printed_label(self, page: int) -> str:
        """What a page prints as its number, or ``""``.

        Args:
            page: The zero-based PDF page index.

        Returns:
            The label, or ``""`` where none could be read.
        """
        return self._labels.get(page, "")

    def page_of_label(self, printed: str) -> int:
        """Which PDF page prints a given label.

        Args:
            printed: A printed page number, as text — ``"34"``, ``"IV/116"``.

        Returns:
            The zero-based PDF page index, or ``-1`` when nothing prints it.
        """
        wanted = printed.strip().lstrip("p").strip()
        for page, label in sorted(self._labels.items()):
            if label.lower() == wanted.lower():
                return page
        return -1

    # -- Searching ---------------------------------------------------------

    def snippet(self, page: int, wanted: list) -> str:
        """Some of a page, centred on where the query's words are densest.

        Args:
            page: The zero-based PDF page index.
            wanted: The query, already tokenised.

        Returns:
            A single line of at most :data:`SNIPPET_CHARS` characters.
        """
        text = " ".join(self.pages[page].split())
        if len(text) <= SNIPPET_CHARS:
            return text
        lowered = text.lower()
        best, at = -1, 0
        for start in range(0, len(text) - SNIPPET_CHARS + 1, 40):
            window = lowered[start:start + SNIPPET_CHARS]
            found = sum(window.count(term) for term in wanted)
            if found > best:
                best, at = found, start
        quoted = text[at:at + SNIPPET_CHARS]
        return ("…" if at else "") + quoted + ("…" if at + SNIPPET_CHARS < len(text) else "")

    # -- Caching -----------------------------------------------------------

    def as_data(self) -> dict:
        """The index as plain data, for the cache.

        Only the page text is stored; the counts are rebuilt on load, which
        is milliseconds and keeps the cache small and readable.

        Returns:
            What :meth:`from_data` takes.
        """
        return {
            "version": INDEX_VERSION,
            "name": self.name,
            "path": self.path,
            "stamp": _stamp(self.path),
            "pages": self.pages,
        }

    @classmethod
    def from_data(cls, data: dict) -> "BookIndex":
        """Rebuild an index from cached data.

        Args:
            data: What :meth:`as_data` produced.

        Returns:
            The index, or None when the data is of another version or the
                file it describes has changed since.
        """
        if data.get("version") != INDEX_VERSION:
            return None
        path = data.get("path", "")
        if data.get("stamp") != _stamp(path):
            return None
        return cls(data.get("name", ""), path, data.get("pages", []))


def _stamp(path: str) -> list:
    """A file's size and modification time, for noticing it has changed.

    Args:
        path: The file.

    Returns:
        ``[size, mtime]``, or ``[]`` when there is no such file.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return []
    return [stat.st_size, int(stat.st_mtime)]


def index_dir() -> str:
    """Where the page indexes are cached.

    ``PRISM_LIBRARY_CACHE`` overrides it, which is what the harnesses use.

    Returns:
        The directory, whether or not it exists yet.
    """
    override = os.environ.get("PRISM_LIBRARY_CACHE")
    if override:
        return override
    from PySide6.QtCore import QStandardPaths

    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if not base:
        base = os.path.expanduser("~/.prism")
    return os.path.join(base, "books")


class Library:
    """The shelf, searchable by content.

    Built lazily, a book at a time: reading a book takes under a second but
    there is no reason to spend it on a shelf nobody asks about. Indexes are
    cached under :func:`index_dir` against the file's size and modification
    time, so the second session pays nothing.
    """

    def __init__(self, shelf: list = None):
        """
        Args:
            shelf: The books, ``[{"name", "path", …}, …]`` as
                :func:`prism.settings.books` gives them. Read from the
                settings when not given.
        """
        if shelf is None:
            from prism import settings

            shelf = settings.books()
        self._shelf = [
            {"name": entry.get("name", ""), "path": entry.get("path", "")}
            for entry in shelf
            if entry.get("path")
        ]
        self._indexes = {}
        #: Corpus statistics, keyed by the set of books they cover.
        self._corpora = {}

    # -- The shelf ---------------------------------------------------------

    def titles(self) -> list:
        """Every book's display name, shelf order.

        Returns:
            The names.
        """
        return [entry["name"] for entry in self._shelf]

    def _entry_for(self, book: str) -> dict:
        """Find a book on the shelf by name.

        Matched loosely — on a case-insensitive substring — because the
        assistant will ask for "Coxeter" rather than for
        "Projective Geometry - Coxeter (1987)", and a reader would too.

        Args:
            book: A name, or part of one. Empty means the only book, if
                there is only one.

        Returns:
            The shelf entry, or None when nothing matches or several do.
        """
        found = match_book(self._shelf, book)
        return self._shelf[found] if found >= 0 else None

    # -- Loading -----------------------------------------------------------

    def _cache_path(self, path: str) -> str:
        """Where a book's cached index lives.

        Args:
            path: The book's own path.

        Returns:
            A path under :func:`index_dir`, named for a digest of the book's
                path so two books of the same name cannot collide.
        """
        digest = hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]
        return os.path.join(index_dir(), f"{digest}.json.gz")

    def load(self, book: str) -> BookIndex:
        """The index for a book, read from the cache or built.

        This is the only part of the module that goes near Qt, and so the
        only part that must run where a `QPdfDocument` is safe to make.
        Everything else works on the plain text it leaves behind.

        Args:
            book: A name, or part of one.

        Returns:
            The index, or None when there is no such book or it could not be
                read.
        """
        entry = self._entry_for(book)
        if entry is None:
            return None
        key = entry["path"]
        if key in self._indexes:
            return self._indexes[key]

        cached = self._read_cache(key)
        if cached is not None:
            cached.name = entry["name"] or cached.name
            self._indexes[key] = cached
            return cached

        pages = _extract_pages(key)
        if pages is None:
            return None
        index = BookIndex(entry["name"], key, pages)
        self._indexes[key] = index
        self._write_cache(index)
        return index

    def _read_cache(self, path: str) -> BookIndex:
        """Try the cache for a book.

        Args:
            path: The book's own path.

        Returns:
            The index, or None when there is nothing usable cached. A cache
                that cannot be read is simply not used — it is a saving, and
                never a reason to fail.
        """
        try:
            with gzip.open(self._cache_path(path), "rt", encoding="utf-8") as handle:
                return BookIndex.from_data(json.load(handle))
        except (OSError, ValueError, TypeError):
            return None

    def _write_cache(self, index: BookIndex) -> bool:
        """Keep an index for next time.

        Args:
            index: The index to store.

        Returns:
            Whether it was written. A failure is shrugged off for the same
                reason as a failed read.
        """
        try:
            os.makedirs(index_dir(), exist_ok=True)
            with gzip.open(self._cache_path(index.path), "wt",
                           encoding="utf-8") as handle:
                json.dump(index.as_data(), handle)
            return True
        except OSError:
            return False

    # -- Reading and searching ---------------------------------------------

    def pages(self, book: str) -> int:
        """How many pages a book has.

        Args:
            book: A name, or part of one.

        Returns:
            The count, or 0.
        """
        index = self.load(book)
        return len(index.pages) if index else 0

    def page_text(self, book: str, page: int) -> str:
        """One page's text.

        Args:
            book: A name, or part of one.
            page: The zero-based PDF page index.

        Returns:
            The text, or ``""`` when there is no such book or page.
        """
        index = self.load(book)
        if not index or not 0 <= page < len(index.pages):
            return ""
        return index.pages[page]

    def printed_label(self, book: str, page: int) -> str:
        """What a page prints as its own number.

        Args:
            book: A name, or part of one.
            page: The zero-based PDF page index.

        Returns:
            The label, or ``""``.
        """
        index = self.load(book)
        return index.printed_label(page) if index else ""

    def page_of_label(self, book: str, printed: str) -> int:
        """Which PDF page prints a given page number.

        What a reader quotes, and what a book's own index quotes, is the
        printed number; what turns the Book panel is the PDF index. This is
        the bridge.

        Args:
            book: A name, or part of one.
            printed: The printed page number, as text.

        Returns:
            The zero-based PDF page index, or ``-1``.
        """
        index = self.load(book)
        return index.page_of_label(printed) if index else -1

    def _corpus(self, titles: list) -> tuple:
        """The corpus statistics for a set of books.

        **BM25 wants one corpus, and the shelf is the corpus.** Scoring each
        book against its own statistics looked reasonable and ranked
        disastrously: Coxeter says "projective" on almost every page, so the
        term reads as uninformative *within Coxeter*, while Whicher's rarer
        usage scores high — and a shelf-wide search for "the fundamental
        theorem of projective geometry" returned five Whicher pages and no
        Coxeter, though Coxeter states the theorem verbatim. Measured, and
        the reason this is not a per-book calculation.

        Memoised against the set of books, since a search repeats it for
        every page.

        Args:
            titles: The books being searched.

        Returns:
            ``(document_frequency, average_length, total_pages)``.
        """
        key = tuple(sorted(titles))
        if key in self._corpora:
            return self._corpora[key]
        frequency = Counter()
        lengths = 0
        total = 0
        for title in titles:
            index = self.load(title)
            if not index:
                continue
            for counted in index.counted:
                frequency.update(counted.keys())
            lengths += sum(index.lengths)
            total += len(index.pages)
        average = lengths / max(1, total)
        self._corpora[key] = (frequency, average, total)
        return self._corpora[key]

    def _score(self, index: "BookIndex", wanted: list, corpus: tuple) -> list:
        """Score one book's pages against a query, within a corpus.

        Args:
            index: The book.
            wanted: The query, already tokenised.
            corpus: What :meth:`_corpus` returned.

        Returns:
            ``[(score, page), …]`` for pages that matched, unsorted.
        """
        frequency, average, total = corpus
        scored = []
        for page, counted in enumerate(index.counted):
            running = 0.0
            for term in wanted:
                found = counted.get(term, 0)
                if not found:
                    continue
                appears = frequency[term]
                weight = math.log(1 + (total - appears + 0.5) / (appears + 0.5))
                length = index.lengths[page] / average
                running += weight * (found * (K1 + 1)) / (
                    found + K1 * (1 - B + B * length))
            if running:
                scored.append((running, page))
        return scored

    def search(self, query: str, book: str = "", limit: int = SEARCH_LIMIT) -> list:
        """The pages that best answer a query.

        Args:
            query: What to look for, in words.
            book: A name, or part of one, to search only that book; empty
                searches the whole shelf.
            limit: How many hits to return at most.

        Returns:
            :class:`Hit` objects, best first. Empty when nothing matched,
                which for a query of nothing but common words is the honest
                answer. Scores are comparable across the books searched,
                because they are computed against one corpus — see
                :meth:`_corpus`.
        """
        wanted = query_tokens(query)
        if not wanted:
            return []
        if book:
            entry = self._entry_for(book)
            searching = [entry["name"]] if entry else []
        else:
            searching = self.titles()

        corpus = self._corpus(searching)
        found = []
        for title in searching:
            index = self.load(title)
            if not index:
                continue
            for score, page in self._score(index, wanted, corpus):
                found.append(Hit(index.name, page, score,
                                 index.snippet(page, wanted),
                                 index.printed_label(page)))
        found.sort(key=lambda hit: hit.score, reverse=True)
        return found[:limit]


def _extract_pages(path: str) -> list:
    """Read every page's text out of a PDF.

    The one Qt-touching function here. `QPdfDocument` loads asynchronously,
    so this pumps the event loop until the document is ready rather than
    sleeping a guessed interval.

    Args:
        path: The PDF.

    Returns:
        The text of every page, or None when the file could not be read.
    """
    from PySide6.QtCore import QCoreApplication, QElapsedTimer
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument()
    if document.load(path) != QPdfDocument.Error.None_:
        return None
    clock = QElapsedTimer()
    clock.start()
    while (document.status() != QPdfDocument.Status.Ready
           and clock.elapsed() < LOAD_CEILING_MS):
        QCoreApplication.processEvents()
    if document.status() != QPdfDocument.Status.Ready:
        return None
    return [document.getAllText(page).text()
            for page in range(document.pageCount())]


_shelf = None


def shelf(refresh: bool = False) -> Library:
    """The app's one :class:`Library`, over the shelf in the settings.

    Shared so that the indexes built for one question are still in memory
    for the next. The harnesses make their own :class:`Library` with an
    explicit shelf instead, which is why this is a convenience rather than
    the only way in.

    Args:
        refresh: Build a new one, for after a book is added or removed.

    Returns:
        The library.
    """
    global _shelf
    if _shelf is None or refresh:
        _shelf = Library()
    return _shelf
