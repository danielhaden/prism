"""Command interpreter for the canvas console.

Commands are S-expressions, so they compose: a form's value can be fed
straight into another form.

    (add horizon 1/3)
    (add-line 260 P1)
    (add-line 260 (point L1 2/3))

Atoms are passed to each form as raw text and interpreted by that form (an
angle, a fraction, an element name); nested forms are evaluated first and yield
real elements. Forms return the element they create, which is what allows the
nesting above.
"""

import os

import shiboken6

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from collections.abc import Callable

from prism import library, settings
from prism.items import LineItem, PointItem
from prism.sexpr import SexprError, parse

#: How much of a search hit's snippet the console prints. The library keeps
#: more than this; a console that prints it all buries the next hit.
_SNIPPET_IN_CONSOLE = 170


class CommandError(Exception):
    """A problem the user should see, phrased for them."""


class Lambda:
    """A function, made by ``(lambda (<params>) <body>)``.

    The body is kept **unevaluated** — the raw s-expressions the reader
    produced — and run afresh on each call, with the parameters bound to the
    arguments. ``scope`` is the stack of frames in force where the lambda was
    written, so a lambda made inside another call still sees that call's
    parameters when it runs later.
    """

    def __init__(self, params: list, body: list, scope: list, name: str = None):
        self.params = params
        self.body = body
        self.scope = scope
        #: Set by ``(define …)``, so messages can name the function.
        self.name = name

    def described(self) -> str:
        """How the function reads back, e.g. ``(lambda (q) …)``."""
        return f"(lambda ({' '.join(self.params)}) …)"

    def __repr__(self) -> str:
        return f"<Lambda {self.name or '?'}({', '.join(self.params)})>"


class Pair:
    """Two things held together, as one value.

    Lists in this language are **flat** — ``(list …)`` and ``(map …)`` both
    flatten, so that forms compose without anyone having to think about
    depth. That leaves no way to say "these two go together", which is
    exactly what a correspondence is: a point and the point it is carried
    to. A pair is therefore a value rather than a list of two, and a list of
    pairs stays as flat as every other list in the language.

    It reads as a two-element list wherever elements are wanted, so the
    forms that take points take pairs of them without knowing what a pair
    is: ``(map join (pairs phi r))`` draws the join of each point to its
    correspondent.
    """

    def __init__(self, first: object, second: object):
        """
        Args:
            first: The thing on the left of the pair — whatever a form can
                hand back, which for a correspondence is a point.
            second: The thing on the right.
        """
        self.first = first
        self.second = second

    def both(self) -> list:
        """The two, as a list — what a pair reads as where a list is wanted."""
        return [self.first, self.second]

    def described(self, name: Callable) -> str:
        """How it reads back, e.g. ``(P2 P5)``.

        Args:
            name: Gives an element's console name, e.g. ``P1``.

        Returns:
            The text.
        """
        return f"({name(self.first)} {name(self.second)})"

    def __repr__(self) -> str:
        return f"<Pair {self.first!r}, {self.second!r}>"


class Segment:
    """The part of a line between two of its points, as a value.

    Not a drawing. ``(segment …)`` cuts a line's drawing down to this part;
    this is the part itself, named so it can be measured along and handed
    about. The two **points** are kept rather than where they are, so a
    segment follows its ends as they move — the same way the drawn segment
    does.

    A projective line is a closed curve, so two points on it bound *two*
    parts rather than one. The part meant here is the one between them along
    the line's span across the reference frame, because that span is what
    :meth:`~prism.canvas.scene.CanvasScene.fraction_along_line` measures and
    so the only one the console can name positions in.
    """

    def __init__(
        self,
        line: LineItem,
        start: PointItem,
        end: PointItem,
        name: str = None,
    ):
        """
        Args:
            line: The line the segment lies on.
            start: The point it runs from.
            end: The point it runs to.
            name: Set by ``(define …)``, so messages can name it.
        """
        self.line = line
        self.start = start
        self.end = end
        #: Set by ``(define …)``, so messages can name it.
        self.name = name

    def ends(self) -> tuple:
        """The two bounding points, in the order they were named."""
        return (self.start, self.end)

    def described(self, name: Callable) -> str:
        """How it reads back, in the form it would be typed in.

        Args:
            name: Gives an element's console name, e.g. ``L1``.

        Returns:
            The text, as one form.
        """
        return (
            f"(segment-on {name(self.line)} {name(self.start)} "
            f"{name(self.end)})"
        )

    def __repr__(self) -> str:
        return f"<Segment {self.name or '?'} on {self.line!r}>"


class Perspectivity:
    """A range on one line carried from a point onto another line.

    Coxeter's perspectivity (§1.6, printed page 10): the join of the centre
    to each point of the source line meets the target line in the
    corresponding point.

    The centre lies on **neither** line. A centre on either one would carry
    the whole range to that single point, because every join from a point on
    a line is that line again — a correspondence in name only.
    """

    def __init__(self, centre: PointItem, source: LineItem, target: LineItem):
        """
        Args:
            centre: The point the range is projected from.
            source: The line the range starts on.
            target: The line it is carried to.
        """
        self.centre = centre
        self.source = source
        self.target = target

    def reversed(self) -> "Perspectivity":
        """The same correspondence, read from the other line.

        A perspectivity is a relation between two ranges, not a procedure
        run on one of them: the join that carries a point of the source to
        the target is the join that carries that point of the target back.
        So the inverse is the perspectivity from the **same centre**, with
        the lines swapped — nothing else changes, and nothing new is drawn.
        """
        return Perspectivity(self.centre, self.target, self.source)


class Projectivity:
    """A chain of perspectivities, applied in order — or in reverse.

    The chain is written in an order, but the correspondence it holds has no
    direction: a point on the line it ends on is carried back to the line it
    starts from by running the steps the other way (:meth:`reversed`).

    Every projectivity relating ranges on two distinct lines is the product of
    two perspectivities, and the line their intermediate range lies on is its
    **axis** — Coxeter's "intermediary line" (§1.6, printed page 11; the axis
    again at §4.3, printed page 37). A single perspectivity is already a
    projectivity, the simplest kind, so one class is both and a one-step chain
    is not a special case.

    What is kept is the **relation**, not a matrix: a step is applied by
    actually drawing the join and taking the crossing, so the image is a
    crossing on the canvas and the whole correspondence moves when the figure
    moves. The cost is that a step can fail for reasons a matrix would not
    have — a crossing off the frame has nowhere to be marked — and those are
    reported rather than approximated.
    """

    def __init__(self, steps: list, name: str = None):
        """
        Args:
            steps: The perspectivities, in the order they apply.
            name: Set by ``(define …)``, so messages can name it.
        """
        self.steps = list(steps)
        #: Set by ``(define …)``, so messages can name it.
        self.name = name

    def source(self) -> LineItem:
        """The line a point must start on."""
        return self.steps[0].source

    def target(self) -> LineItem:
        """The line the corresponding point lands on."""
        return self.steps[-1].target

    def axes(self) -> list:
        """The lines the intermediate ranges lie on, between the steps.

        For the two-perspectivity product this is the one axis.

        Returns:
            The intermediate lines, in order; empty for a perspectivity.
        """
        return [step.target for step in self.steps[:-1]]

    def reversed(self) -> "Projectivity":
        """The chain run the other way: each step reversed, in reverse order.

        The product of the inverses, in the opposite order, which is the
        inverse of the product. It keeps the name, so a message about a step
        still says which projectivity the caller asked for.
        """
        return Projectivity(
            [step.reversed() for step in reversed(self.steps)], self.name
        )

    def described(self, name: Callable) -> str:
        """How it reads back, in the form it would be typed in.

        Args:
            name: Gives an element's console name, e.g. ``L1``.

        Returns:
            The text, as one form.
        """
        steps = " ".join(
            f"(perspectivity {name(step.centre)} {name(step.source)} "
            f"{name(step.target)})"
            for step in self.steps
        )
        return steps if len(self.steps) == 1 else f"(projectivity {steps})"

    def __repr__(self) -> str:
        return f"<Projectivity {self.name or '?'} in {len(self.steps)} step(s)>"


def parse_fraction(text: str) -> float | None:
    """Read a 0-1 position written as a fraction or a decimal.

    Accepts forms like ``1/2``, ``2/3``, ``0.5`` or ``.25``.

    Returns:
        The value, or None if it can't be read.
    """
    text = str(text).strip()
    if "/" in text:
        parts = text.split("/")
        if len(parts) != 2:
            return None
        try:
            numerator, denominator = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if denominator == 0:
            return None
        return numerator / denominator
    try:
        return float(text)
    except ValueError:
        return None


class CommandInterpreter:
    def __init__(self, scene):
        self.scene = scene
        #: Names bound with ``(define …)``. A name shadows a label of the
        #: same text, since you chose it deliberately.
        self._variables: dict = {}
        #: Parameter frames, innermost last, while a lambda is running.
        self._scope: list = []
        #: How many calls are running. Counted apart from the scope stack,
        #: which a closure *replaces* rather than extends, so it would never
        #: grow for a function that calls itself.
        self._depth = 0
        #: What turns the Book panel, set by ``MainWindow``. None when there
        #: is no panel to turn — headless, or the console used on its own —
        #: and then ``(book …)`` says so rather than failing oddly.
        self._book_handler = None
        self._forms = {
            "add": self._form_add,
            "clear": self._form_clear,
            "add-line": self._form_add_line,
            "point": self._form_point,
            "move-snapped-point": self._form_move_snapped_point,
            "add-pencil": self._form_add_pencil,
            "style": self._form_style,
            "canvas": self._form_canvas,
            "canvas-auto-intersect": self._form_canvas_moved,
            "rm": self._form_rm,
            "hide": self._form_hide,
            "show": self._form_show,
            "segment": self._form_segment,
            "segment-on": self._form_segment_on,
            "add-range": self._form_add_range,
            "label": self._form_label,
            "format": self._form_format,
            "list": self._form_list,
            "ls": self._form_ls,
            "define": self._form_define,
            "lambda": self._form_lambda,
            "map": self._form_map,
            "pairs": self._form_pairs,
            "draw-triangle": self._form_draw_triangle,
            "draw-cevians": self._form_draw_cevians,
            "points": self._form_points,
            "lines": self._form_lines,
            "meets": self._form_meets,
            "lines-through": self._form_lines_through,
            "points-on": self._form_points_on,
            "points-off": self._form_points_off,
            "points-between": self._form_points_between,
            "join": self._form_join,
            "diff": self._form_diff,
            "intersect": self._form_intersect,
            "without": self._form_without_moved,
            "take": self._form_take,
            "last": self._form_last,
            "repeat": self._form_repeat,
            "range": self._form_range,
            "help": self._form_help,
            "find": self._form_find,
            "book": self._form_book,
            "perspectivity": self._form_perspectivity,
            "projectivity": self._form_projectivity,
        }

    # -- Entry point -------------------------------------------------------

    #: Forms that only inspect; they aren't worth recording into a script.
    NON_RECORDING = {
        "ls", "help", "points", "lines", "meets", "lines-through", "points-on",
        "points-off", "points-between", "diff", "without", "intersect",
        "take", "last", "lambda",
        "range", "find", "book", "perspectivity", "projectivity",
        "segment-on",
    }

    def execute(self, text: str) -> str:
        """Run one or more forms and return the output text."""
        return self.run(text)[0]

    def run(self, text: str) -> tuple:
        """Run one or more forms.

        Returns:
            An ``(output, ok)`` pair, where ok is False if anything failed.
        """
        text = text.strip()
        if not text:
            return "", False
        try:
            expressions = parse(text)
        except SexprError as exc:
            return f"Syntax error: {exc}", False

        outputs = []
        for expression in expressions:
            try:
                value = self._eval(expression)
            except CommandError as exc:
                return str(exc), False
            except Exception as exc:  # keep the console alive on any error
                return f"Error: {exc}", False
            rendered = self._render(value)
            if rendered:
                outputs.append(rendered)
        return "\n".join(outputs), True

    def is_recordable(self, text: str) -> bool:
        """Whether a command is worth saving into a script (i.e. it builds)."""
        try:
            expressions = parse(text)
        except SexprError:
            return False
        for expression in expressions:
            if (
                isinstance(expression, list)
                and expression
                and isinstance(expression[0], str)
                and expression[0].lower() not in self.NON_RECORDING
            ):
                return True
        return False

    def variables(self) -> dict:
        """The names bound with ``(define …)``, as ``{name: value}``."""
        return dict(self._variables)

    def command_names(self):
        return sorted(self._forms)

    # -- Evaluation --------------------------------------------------------

    def _eval(self, expression):
        if not isinstance(expression, list):
            raise CommandError(
                f"Commands are wrapped in parentheses - try ({expression} ...). "
                "Type (help)."
            )
        if not expression:
            raise CommandError("Empty form ().")
        head = expression[0]
        if isinstance(head, list):
            # ((lambda (q) …) P1) — written out and called on the spot.
            return self._apply(self._eval(head), expression[1:], "that function")
        if not isinstance(head, str):
            raise CommandError("A form must start with a command name.")
        form = self._forms.get(head.lower())
        if form is not None:
            return form(expression[1:])
        # A built-in form wins over a name, so the language can't be shadowed.
        bound = self._lookup(head)
        if isinstance(bound, (Lambda, Projectivity)):
            return self._apply(bound, expression[1:], head)
        if bound is not None:
            raise CommandError(
                f"{head!r} names {self._describe(bound)}, which isn't a "
                "function, so it can't be called. Type (help)."
            )
        raise CommandError(f"Unknown command: {head!r}. Type (help).")

    def _value(self, argument):
        """Evaluate an argument.

        Nested forms run; a bare word that names a variable gives its value;
        anything else passes through as text for the form to interpret.
        """
        if isinstance(argument, list):
            return self._eval(argument)
        if isinstance(argument, str):
            bound = self._lookup(argument)
            if bound is not None:
                return bound
        return argument

    def _lookup(self, name: str):
        """A name's value, from the innermost scope that has it, or None.

        A lambda's parameters shadow a ``(define …)`` name, which in turn
        shadows a label — innermost wins, as in any lisp.
        """
        for frame in reversed(self._scope):
            if name in frame:
                return frame[name]
        if name in self._variables:
            return self._surviving(name)
        return None

    def _surviving(self, name: str):
        """A name's value, minus anything no longer on the canvas.

        A name outlives the elements it was bound to — clearing the canvas,
        or removing a point, leaves it holding something that is gone. Those
        are dropped on use, so a stale name shrinks rather than blowing up
        with an error from deep inside Qt.
        """
        value = self._variables[name]
        if isinstance(value, (Lambda, Projectivity, Segment)):
            # Like a lambda, this is checked when it runs, not when it is
            # looked up: (perspectivity …) and (segment-on …) hold elements,
            # and saying so at the point of use names which one went.
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value  # a number has nothing on the canvas to outlive
        if isinstance(value, list):
            kept = [item for item in value if self._still_held(item)]
            if len(kept) != len(value):
                self._variables[name] = kept
            if not kept:
                raise CommandError(
                    f"Nothing named {name!r} is on the canvas any more."
                )
            return kept
        if not _on_canvas(value):
            del self._variables[name]
            raise CommandError(f"{name!r} is no longer on the canvas.")
        return value

    @staticmethod
    def _still_held(item) -> bool:
        """Whether a named list should keep this item.

        Numbers are not on the canvas and never were, so they are not what
        this prunes. A **pair** goes when either of its two does: half a
        correspondence is not one, and the list is a list of pairs.

        Args:
            item: One item of a named list.

        Returns:
            Whether to keep it.
        """
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            return True
        if isinstance(item, Pair):
            return all(_on_canvas(part) for part in item.both())
        return _on_canvas(item)

    # -- Argument coercion -------------------------------------------------

    def _as_float(self, argument, what: str) -> float:
        value = self._value(argument)
        try:
            return float(value)
        except (TypeError, ValueError):
            raise CommandError(f"Couldn't read {value!r} as {what}.")

    def _as_number(self, argument, what: str) -> float:
        """A number written as a fraction or a decimal, over any range.

        :meth:`_as_float` reads what Python reads, so ``1/10`` is not a
        number to it; everywhere the console takes a quantity, a fraction
        is how it tends to be written.

        Args:
            argument: A fraction, a decimal, or a form yielding one.
            what: What the number is, for the message if it cannot be read.

        Returns:
            The value.
        """
        value = self._value(argument)
        number = parse_fraction(value)
        if number is None:
            raise CommandError(
                f"Couldn't read {value!r} as {what}. Use a fraction like "
                "1/10 or a decimal like 0.1."
            )
        return number

    def _as_fraction(self, argument) -> float:
        value = self._value(argument)
        fraction = parse_fraction(value)
        if fraction is None:
            raise CommandError(
                f"Couldn't read {value!r} as a position. Use a fraction like "
                "1/3 or a decimal like 0.5."
            )
        if not 0.0 <= fraction <= 1.0:
            raise CommandError(
                f"Position must be between 0 and 1 (got {fraction:g})."
            )
        return fraction

    def _as_canvas_fraction(self, argument) -> float:
        """A position down the canvas, allowed to fall outside the frame.

        The scene is much larger than the reference frame, so a figure can be
        built above or below it. ``0`` is still the top of the frame and ``1``
        the bottom; ``-0.5`` and ``1.5`` are half a frame beyond each.

        Args:
            argument: A fraction or decimal, or a form yielding one.

        Returns:
            The value, unclamped.
        """
        value = self._value(argument)
        fraction = parse_fraction(value)
        if fraction is None:
            raise CommandError(
                f"Couldn't read {value!r} as a position. Use a fraction like "
                "1/3 or a decimal like 0.5."
            )
        return fraction

    def _one(self, value, noun: str):
        """One thing from a value that may be a list of one.

        The filters give back lists, so ``(points-off L2 tri)`` yielding a
        single point should compose where a point is wanted. Several is
        ambiguous and says so; none is said plainly too.
        """
        if not isinstance(value, list):
            return value
        if len(value) == 1:
            return value[0]
        if not value:
            raise CommandError(f"That gave no {noun} at all.")
        raise CommandError(
            f"That gave {len(value)} of them — {self._render(value)} — but "
            f"one {noun} is wanted here. Narrow it, e.g. with (take 1 …)."
        )

    def _describe(self, value) -> str:
        """A value as the user would recognise it, never a raw Python repr."""
        if isinstance(value, Lambda):
            return value.name or value.described()
        if isinstance(value, Projectivity):
            return value.name or value.described(self._element_name)
        if isinstance(value, Segment):
            return value.name or value.described(self._element_name)
        if isinstance(value, Pair):
            return value.described(self._element_name)
        if isinstance(value, (PointItem, LineItem)):
            return self._element_name(value)
        if isinstance(value, list):
            return self._render(value)
        if isinstance(value, float):
            return _number_text(value)
        return repr(value)

    def _as_point(self, argument) -> PointItem:
        value = self._one(self._value(argument), "point")
        if isinstance(value, PointItem):
            return value
        if isinstance(value, str):
            return self.resolve_point(value)
        raise CommandError(f"Expected a point, got {self._describe(value)}.")

    def _as_line(self, argument) -> LineItem:
        value = self._one(self._value(argument), "line")
        if isinstance(value, LineItem):
            return value
        if isinstance(value, str):
            return self.resolve_line(value)
        raise CommandError(f"Expected a line, got {self._describe(value)}.")

    def _as_element(self, argument):
        """Resolve an argument to a point or a line, whichever it names."""
        value = self._one(self._value(argument), "element")
        if isinstance(value, (PointItem, LineItem)):
            return value
        if isinstance(value, str):
            return self.resolve_element(value)
        raise CommandError(
            f"Expected a point or a line, got {self._describe(value)}."
        )

    # -- Element access ----------------------------------------------------

    def _points(self):
        return sorted(
            (it for it in self.scene.items() if isinstance(it, PointItem)),
            key=lambda p: getattr(p, "_seq", 0),
        )

    def _lines(self):
        return sorted(self.scene._lines(), key=lambda ln: getattr(ln, "_seq", 0))

    def resolve_point(self, name: str) -> PointItem:
        """Find a point by label (``A``) or by its ``list`` id (``P1``).

        Crossings count as points here: geometry can be built on them.
        """
        points = self._points()  # same order/numbering as the (ls) command
        match = _match_by_label(points, name) or _match_by_id(points, name, "p")
        if match is None:
            raise CommandError(
                f"No point named {name!r}. Use a label (e.g. A) or an id from "
                "(ls) (e.g. P1)."
            )
        return match

    def resolve_element(self, name: str):
        """Find a point *or* a line by label (``A``, ``a``) or id (``P1``, ``L1``).

        Unlike :meth:`resolve_point`, intersection points resolve here — they
        are real items on the canvas, and it's up to the caller to decide what
        may be done with one.
        """
        points = self._points()
        match = _match_by_label(points, name) or _match_by_id(points, name, "p")
        if match is not None:
            return match
        lines = self._lines()
        match = _match_by_label(lines, name) or _match_by_id(lines, name, "l")
        if match is None:
            raise CommandError(
                f"No element named {name!r}. Use a label (A, a) or an id from "
                "(ls) (P1, L1)."
            )
        return match

    def resolve_line(self, name: str) -> LineItem:
        """Find a line by label (``a``) or by its ``list`` id (``L1``)."""
        lines = self._lines()
        match = _match_by_label(lines, name) or _match_by_id(lines, name, "l")
        if match is None:
            raise CommandError(
                f"No line named {name!r}. Use a label (e.g. a) or an id from "
                "(ls) (e.g. L1)."
            )
        return match

    # -- Forms -------------------------------------------------------------

    # -- The books ---------------------------------------------------------

    def set_book_handler(self, handler: Callable | None) -> None:
        """Say what turns the Book panel.

        The same bargain as :meth:`prism.canvas.scene.CanvasScene.set_command_runner`:
        the interpreter asks for something to happen and is told whether it
        did, so it stays usable with no window around it.

        Args:
            handler: Called as ``handler(book, page)`` with a book name and a
                zero-based PDF page, or ``-1`` to switch books without
                moving; returns whether it found the book.
        """
        self._book_handler = handler

    def _form_find(self, args) -> str:
        """Search the books on the shelf for a phrase.

        ``(find <words…>)`` searches the whole shelf; ``(find -in <book>
        <words…>)`` searches one. Inspection, so it records nothing into a
        script.

        The first search of a book builds its page index, which is about
        0.6s; after that it is milliseconds, and cached between sessions.

        Args:
            args: The words to look for, optionally after ``-in <book>``.

        Returns:
            The pages that answered, best first, each with a snippet.
        """
        book = ""
        words = []
        position = 0
        while position < len(args):
            token = str(args[position])
            if token.lower() in ("-in", "-book"):
                position += 1
                if position >= len(args):
                    raise CommandError(
                        "(find -in <book> <words…>) needs a book after -in")
                book = str(args[position])
            else:
                words.append(token)
            position += 1
        query = " ".join(words).strip()
        if not query:
            raise CommandError("(find <words…>) needs something to look for")

        shelf = library.shelf()
        if not shelf.titles():
            return "There are no books on the shelf — Settings → Add Book…."
        if book and settings.find_book(book) < 0:
            return self._no_such_book(book)

        hits = shelf.search(query, book=book)
        if not hits:
            where = f" in {book}" if book else ""
            return f"Nothing{where} for “{query}”."
        lines = [f"{len(hits)} page{'s' if len(hits) > 1 else ''} for “{query}”:"]
        for hit in hits:
            lines.append(f"  {hit.where()}")
            lines.append(f"    {hit.snippet[:_SNIPPET_IN_CONSOLE]}")
        return "\n".join(lines)

    def _form_book(self, args) -> str:
        """Report on the open book, or turn to one.

        ``(book)`` says what is open and where. ``(book <name>)`` turns to a
        book, keeping its own page. ``(book <name> <printed>)`` turns to a
        page by the number **the book prints**, which is what a reader and
        the book's own index both quote; ``(book <name> -pdf <n>)`` turns to
        a PDF page index instead, for the front matter and anywhere the
        printed numbering cannot be read.

        Args:
            args: A book name, optionally a page, optionally ``-pdf``.

        Returns:
            Where the panel ended up, or why it could not go there.
        """
        if not args:
            return self._describe_book()
        tokens = [str(arg) for arg in args]
        by_index = any(token.lower() in ("-pdf", "-index") for token in tokens)
        tokens = [token for token in tokens
                  if token.lower() not in ("-pdf", "-index")]
        name = tokens[0] if tokens else ""
        wanted = tokens[1] if len(tokens) > 1 else ""

        if settings.find_book(name) < 0:
            return self._no_such_book(name)
        shelf = library.shelf()

        page = -1
        if wanted:
            if by_index:
                try:
                    page = int(wanted)
                except ValueError:
                    raise CommandError(f"“{wanted}” is not a page number")
            else:
                page = shelf.page_of_label(name, wanted)
                if page < 0:
                    return (f"{name} prints no page {wanted}. "
                            f"(book {name} -pdf <n>) turns to a PDF page.")

        if self._book_handler is None:
            return "There is no Book panel open to turn."
        if not self._book_handler(name, page):
            return self._no_such_book(name)
        if page < 0:
            return self._describe_book()
        return self._describe_book()

    def _describe_book(self) -> str:
        """What is open, and where in it.

        Returns:
            One line, or an invitation when the shelf is empty.
        """
        shelf_entries = settings.books()
        if not shelf_entries:
            return "There are no books on the shelf — Settings → Add Book…."
        current = settings.current_book()
        if not 0 <= current < len(shelf_entries):
            return "No book is open."
        name = shelf_entries[current]["name"]
        page = settings.book_page()
        label = library.shelf().printed_label(name, page)
        where = f"printed page {label} (PDF page {page})" if label else f"PDF page {page}"
        others = [entry["name"] for entry in shelf_entries if entry["name"] != name]
        trailing = f"\nAlso on the shelf: {', '.join(others)}." if others else ""
        return f"{name}, {where}.{trailing}"

    def _no_such_book(self, name: str) -> str:
        """Say that a book was not found, and what is there instead.

        Args:
            name: What was asked for.

        Returns:
            The message. A name matching several books is as much a miss as
                one matching none, so this covers both.
        """
        titles = [entry["name"] for entry in settings.books()]
        if not titles:
            return "There are no books on the shelf — Settings → Add Book…."
        return (f"No single book matches “{name}”. On the shelf: "
                f"{', '.join(titles)}.")

    def _form_help(self, args) -> str:
        return (
            "Commands are S-expressions, e.g. (add horizon 1/3).\n"
            "Forms return the element they make, so they nest:\n"
            "  (add-line 260 (point L1 2/3))\n"
            "\n"
            "  (add point <across> <down>) a point placed on the canvas;\n"
            "                              0 0 = top-left, 1 1 = bottom-right\n"
            "  (add horizon <fraction>)    horizontal, orientation-locked line;\n"
            "                              0 = top of canvas, 1 = bottom;\n"
            "                              outside that is beyond the frame\n"
            "  (add vertical <fraction>)   the same line a quarter turn round;\n"
            "                              0 = left of canvas, 1 = right\n"
            "  (add-line <pts> <pts>)      a line from each of the first points\n"
            "                              to each of the second, bound to both;\n"
            "                              one of each is the plain case, as in\n"
            "                              (add-line (list P1) (list P2))\n"
            "  (add-line <angle> <pts>)    a line through each point, at an\n"
            "                              angle in degrees clockwise from\n"
            "                              horizontal; pinned to the point\n"
            "  (point <line> <fraction>)   a point along a line, 0 = its left\n"
            "                              end, 1 = its right; outside that is\n"
            "                              past an end; anchored to it\n"
            "  (point <line> <line>)       the point where two lines meet\n"
            "  (point <line> infinity)     the point at infinity it runs to;\n"
            "                              parallel lines all share one\n"
            "  (find <words…>)             pages of the books on the shelf\n"
            "                              that answer a phrase;\n"
            "                              (find -in <book> …) one book\n"
            "  (book)                      which book is open, and where\n"
            "  (book <book> [<printed>])   turn to a book, and to the page\n"
            "                              it prints as that number;\n"
            "                              (book <book> -pdf <n>) turns to\n"
            "                              a PDF page index\n"
            "  (canvas <property> <value>) a property of the canvas itself;\n"
            "                              (canvas) lists them. So far:\n"
            "                              auto-intersect true/false\n"
            "                              fuse-crossings true/false\n"
            "  (style \"<script>\")         take the canvas's default look\n"
            "                              from a script of (format …);\n"
            "                              (style -none) to stop\n"
            "  (add-pencil <point> <count>)\n"
            "                              count lines through the point,\n"
            "                              evenly spaced and pinned to it\n"
            "  (move-snapped-point <point> <fraction>)\n"
            "                              slide a point along the line it is\n"
            "                              snapped to; what dragging it does\n"
            "  (rm <element>)              remove a point or line; lines left\n"
            "                              behind simply come free\n"
            "  (clear)                     empty the canvas; defined names and\n"
            "                              functions are kept\n"
            "  (label <element> <text>)    name a point or line; quote text\n"
            "                              with spaces, \"\" removes the label\n"
            "  (format <elem> <size> …)    thickness (a line) or radius (a\n"
            "                              point), colour, then a dash style or\n"
            "                              a glow; a list works\n"
            "  (label -auto)               label everything: points A, B, C…\n"
            "                              and lines a, b, c…\n"
            "  (label -clear)              remove every label\n"
            "  (hide <element>)            stop drawing it; nothing is lost\n"
            "  (show <element> | -all)     draw it again\n"
            "  (segment <line> <p> <p>)    draw only the part of the line\n"
            "                              between two points on it, and\n"
            "                              follow them as they move\n"
            "  (segment <line> -full)      draw the whole line again\n"
            "  (segment-on <line> <p> <p>) that same part as a **value**,\n"
            "                              drawing nothing: name it and\n"
            "                              measure along it. (segment <seg>)\n"
            "                              then draws it\n"
            "  (add-range <segment> <n>)   n points evenly spaced between\n"
            "                              the segment's ends, anchored to\n"
            "                              its line; the ends are already\n"
            "                              points, so they are not repeated\n"
            "  (draw-triangle <p> <p> <p>) the three sides joining three\n"
            "                              points (or a list of three)\n"
            "  (draw-cevians <tri> <line>) from each crossing on the line,\n"
            "                              an edge to the vertex lacking one\n"
            "  (perspectivity <c> <l> <m>) the range on l projected from c\n"
            "                              onto m; a value — call it on a\n"
            "                              point of either line, either way\n"
            "  (projectivity <persp> …)    their product; steps chain\n"
            "                              through the line they share,\n"
            "                              and that line is the axis\n"
            "  (points) / (lines)          everything on the canvas\n"
            "  (meets <lines>)             where those lines cross\n"
            "  (lines-through <point>)     the lines it lies on\n"
            "  (points-on <line> [<pts>])  those that lie on it\n"
            "  (points-off <line> [<pts>]) those that do not\n"
            "  (points-between <line>      those between two of its points —\n"
            "   <p> <p>)                   the range on that segment, read off\n"
            "  (join <points>)             a line between every pair\n"
            "  (diff <list> <list>)        what is in the first but not the\n"
            "                              second\n"
            "  (intersect <list> <list>)   what is in both\n"
            "  (take <n> <list>)           the first n of a list\n"
            "  (last <n> <list>)           the last n — what was just made\n"
            "  (repeat <n> <form>)         run a form n times\n"
            "  (range <from> <to> <step>)  the numbers from one to the other,\n"
            "                              both ends included; map over it to\n"
            "                              run a form at each in turn\n"
            "  (list <item> …)             gather elements or numbers into\n"
            "                              a list\n"
            "  (define <name> <value>)     give a value a name\n"
            "  (lambda (<name> …) <body>)  a function, as a value; the names\n"
            "                              are its parameters\n"
            "  (define (<name> <p> …) …)   name a function, the short way;\n"
            "                              then (<name> P1) calls it\n"
            "  (map <function> <list>)     call it on each element in turn\n"
            "  (pairs <function> <list>)   the same calls, but each element\n"
            "                              kept beside its answer: ((P2 P5)\n"
            "                              (P3 P6)). A projectivity over a\n"
            "                              range reads as the correspondence\n"
            "  (ls [-points | -lines])     list canvas elements\n"
            "  (help)                      show this help\n"
            "\n"
            "Elements are named by label (A, a) or by id from (ls) (P1, L1)."
        )

    def _form_add(self, args):
        if not args:
            raise CommandError(
                "Usage: (add point <across> <down>), (add horizon "
                "<fraction>)\n"
                "   or: (add vertical <fraction>); a line is (add-line …)"
            )
        what = args[0]
        if not isinstance(what, str):
            raise CommandError(
                "Usage: (add point ...), (add horizon ...) or (add vertical "
                "...); a line is (add-line ...)"
            )
        what = what.lower()
        if what == "horizon":
            return self._add_horizon(args[1:])
        if what == "vertical":
            return self._add_vertical(args[1:])
        if what == "point":
            return self._add_point(args[1:])
        if what == "line":
            raise CommandError(
                "(add line …) is now (add-line …), and it takes lists:\n"
                "  (add-line (list P1) (list P2))   the line P1-P2\n"
                "  (add-line 30 (list P1))          at 30 degrees through P1"
            )
        if what == "auto-intersect":
            raise CommandError(
                "That is a property of the canvas, not something to add:\n"
                "  (canvas auto-intersect false)   mark only the crossings "
                "you ask for"
            )
        if what == "pencil":
            raise CommandError(
                "A pencil is (add-pencil …) — hyphenated, like (add-line …), "
                "because it takes an element where add's own subforms take "
                "numbers:\n"
                "  (add-pencil P1 10)   ten lines through P1, evenly spaced"
            )
        raise CommandError(
            f"Don't know how to add {args[0]!r}. Try (add point <across> "
            "<down>), (add horizon <fraction>) or (add vertical <fraction>);\n"
            "a line is (add-line …)."
        )

    def _add_point(self, args) -> PointItem:
        if len(args) != 2:
            raise CommandError(
                "Usage: (add point <across> <down>)\n"
                "  across: 0 = left edge of canvas, 1 = right edge\n"
                "  down:   0 = top of canvas, 1 = bottom\n"
                "  e.g. (add point 1/3 1/3)"
            )
        across = self._as_canvas_fraction(args[0])
        down = self._as_canvas_fraction(args[1])
        return self.scene.add_point_at(across, down)

    def _add_horizon(self, args) -> LineItem:
        if not args:
            raise CommandError(
                "Usage: (add horizon <fraction>)\n"
                "  0 = top of canvas, 1 = bottom; outside that is above or\n"
                "  below the frame. e.g. (add horizon 1/3)"
            )
        return self.scene.add_horizon(self._as_canvas_fraction(args[0]))

    def _add_vertical(self, args) -> LineItem:
        if not args:
            raise CommandError(
                "Usage: (add vertical <fraction>)\n"
                "  0 = left of canvas, 1 = right; outside that is left or\n"
                "  right of the frame. e.g. (add vertical 1/3)"
            )
        return self.scene.add_vertical(self._as_canvas_fraction(args[0]))

    #: How the form describes itself when it is called wrongly.
    _ADD_LINE_USAGE = (
        "Usage: (add-line <points> <points>)  - each of the first joined\n"
        "                                       to each of the second\n"
        "   or: (add-line <angle> <points>)   - through each point\n"
        "  angle:  degrees clockwise from horizontal (e.g. 30, -45)\n"
        "  points: a label (A), an id (P1), a form like (point L1 2/3), or a\n"
        "          list of them, like (list P1 P2) — one of each draws one line"
    )

    def _form_add_line(self, args):
        """``(add-line (list P1) (list P2 P3))`` — join each of these to each of those.

        Takes lists throughout. One-element lists are the plain case, so
        ``(add-line (list P1) (list P2))`` is the single line P1–P2; given
        longer lists, a line is drawn from every point of the first to every
        point of the second, which is how a net grows a round at a time. A
        pair already joined is reused rather than drawn over.

        The angle form takes a list too: ``(add-line 30 (list P1 P2))`` pins a
        line at 30° through each of those points.

        Returns:
            The line, if one came of it; otherwise the lines, as a list.
        """
        if len(args) != 2:
            raise CommandError(self._ADD_LINE_USAGE)
        angle = self._angle_or_none(args[0])
        if angle is not None:
            # (add-line <angle> <points>)
            points = self._flatten(args[1:], PointItem, "point")
            if not points:
                raise CommandError("No points to draw a line through.")
            ideal = [point for point in points if point.is_at_infinity()]
            if ideal:
                raise CommandError(
                    f"{self._point_name(ideal[0])} is a point at infinity: "
                    "every line through it runs the same way, so an angle "
                    "means nothing there. Join it to a point instead — "
                    "(add-line (list <point>) (list "
                    f"{self._point_name(ideal[0])})) — for the parallel "
                    "through that point."
                )
            return self._only(
                [self.scene.add_line_through(point, angle) for point in points]
            )
        # (add-line <points> <points>)
        starts = self._flatten([args[0]], PointItem, "point")
        ends = self._flatten([args[1]], PointItem, "point")
        if not starts or not ends:
            raise CommandError("No points to join: one of those lists is empty.")
        pairs = len(starts) * len(ends)
        if pairs > self.JOIN_LIMIT:
            raise CommandError(
                f"That would draw up to {pairs} lines, from {len(starts)} "
                f"points to {len(ends)} (the limit is {self.JOIN_LIMIT}). "
                "Narrow the lists — (take …) or (diff …) — and draw a part "
                "of them."
            )
        drawn = []
        for a in starts:
            for b in ends:
                if a is b or a.center() == b.center():
                    continue
                line = self._join(a, b)
                if not any(other is line for other in drawn):
                    drawn.append(line)
        if not drawn:
            raise CommandError(
                "Can't draw a line: those are the same point, or two points in "
                "the same place."
            )
        return self._only(drawn)

    def _angle_or_none(self, argument) -> float | None:
        """The argument as an angle, if an angle is what it is.

        Which of the two ``add-line`` forms was meant is read off the first
        argument: a number means the angle form. A bare *name* holding a
        number counts too, which is how a pencil falls out of a range::

            (map (lambda (a) (add-line a (list P1))) (range 0 150 30))

        Deliberately **nothing is evaluated** here. The argument is looked up
        where a name is looked up and left alone otherwise, because the points
        branch evaluates it again — and a first argument like
        ``(add point 1/2 1/2)`` evaluated twice would quietly place two
        points. A nested form yielding a number is therefore still not an
        angle; write the number, or give it a name.

        A name shadows a label, as everywhere else in the language, so
        ``(define a 30)`` makes ``a`` an angle even if a line is labelled a.

        Args:
            argument: The first argument, raw and unevaluated.

        Returns:
            The angle in degrees, or None if that argument means points.
        """
        if not isinstance(argument, str):
            return None
        if _is_number(argument):
            return float(argument)
        bound = self._lookup(argument)
        if isinstance(bound, bool) or not isinstance(bound, (int, float)):
            return None
        return float(bound)

    @staticmethod
    def _only(lines: list):
        """One line on its own, so a single join reads as it always did."""
        return lines[0] if len(lines) == 1 else lines

    def _form_clear(self, args) -> str:
        """``(clear)`` — empty the canvas.

        The names you have defined are **left alone**: a list prunes itself
        to what is still there when it is next used, and a function doesn't
        depend on the canvas at all. So a script can clear and rebuild
        without losing what it defined — which is the usual way to start one,
        since a script otherwise draws on top of whatever is already there.

        Undo brings the canvas back.

        Returns:
            What was cleared.
        """
        if args:
            raise CommandError(
                "(clear) takes nothing — it empties the whole canvas.\n"
                "  To remove one element, use (rm <element>)."
            )
        points, lines = len(self._points()), len(self._lines())
        if not points and not lines:
            return "The canvas is already empty."
        self.scene.clear_all()
        return f"Cleared {_count(points, 'point')} and {_count(lines, 'line')}."

    def _form_point(self, args) -> PointItem:
        if len(args) != 2:
            raise CommandError(
                "Usage: (point <line> <fraction>)  a point along a line\n"
                "   or: (point <line> <line>)      where two lines meet\n"
                "   or: (point <line> infinity)    the point it runs to\n"
                "  0 = the line's left-hand end, 1 = its right-hand end;\n"
                "  outside that is past an end, off the frame"
            )
        line = self._as_line(args[0])
        second = self._value(args[1])
        if isinstance(second, str) and second.lower() in ("infinity", "inf"):
            return self._point_at_infinity(line)
        if isinstance(second, LineItem) or (
            isinstance(second, str) and parse_fraction(second) is None
        ):
            return self._meet_of(line, self._as_line(args[1]))
        fraction = self._as_canvas_fraction(args[1])
        point = self.scene.add_point_on_line(line, fraction)
        if point is None:
            raise CommandError("That line doesn't cross the canvas.")
        return point

    def _form_add_pencil(self, args) -> list:
        """``(add-pencil <point> <count>)`` — a fan of lines through a point.

        The lines are evenly spaced and pinned to the point, so the whole
        pencil turns about it.

        Args:
            args: The point, and how many lines to draw.

        Returns:
            The lines, so they compose — ``(format (add-pencil P1 12) 1
                grey)``.
        """
        if len(args) != 2:
            raise CommandError(
                "Usage: (add-pencil <point> <count>)\n"
                "  count lines through the point, evenly spaced and pinned\n"
                "  e.g. (add-pencil P1 10)"
            )
        point = self._as_point(args[0])
        if point.is_at_infinity():
            raise CommandError(
                f"{self._point_name(point)} is a point at infinity: every "
                "line through it runs the same way, so there are no angles "
                "to space out. Join it to a point instead — (add-line (list "
                f"<point>) (list {self._point_name(point)})) — for the "
                "parallel through that point."
            )
        count = self._as_count(args[1])
        lines = self.scene.add_pencil(point, count)
        if not lines:
            raise CommandError(
                f"Couldn't draw a pencil through {self._point_name(point)}."
            )
        return lines

    def _as_count(
        self, argument, noun: str = "lines", limit: int = None
    ) -> int:
        """A whole number of things to make, within a limit.

        Args:
            argument: The count, or a form yielding one.
            noun: What is being counted, for the messages.
            limit: The most that may be asked for; :data:`PENCIL_LIMIT` by
                default, which is what a pencil wants.

        Returns:
            The count.
        """
        cap = self.PENCIL_LIMIT if limit is None else limit
        value = self._value(argument)
        number = parse_fraction(value)
        if number is None:
            raise CommandError(
                f"Couldn't read {value!r} as a number of {noun}."
            )
        if number != int(number):
            raise CommandError(
                f"That takes a whole number of {noun} (got {number:g})."
            )
        count = int(number)
        if count < 1 or count > cap:
            raise CommandError(
                f"Ask for between 1 and {cap} {noun} (got {count})."
            )
        return count

    def _form_move_snapped_point(self, args) -> PointItem:
        """``(move-snapped-point <point> <fraction>)`` — slide it along its line.

        What dragging a snapped point does, said as an instruction, so a
        figure arrived at by noodling can be replayed. The point keeps its
        anchor: this moves it *along* the line, never off it.

        Args:
            args: The point, and how far along its line to put it.

        Returns:
            The point, so it composes like the other forms.
        """
        if len(args) != 2:
            raise CommandError(
                "Usage: (move-snapped-point <point> <fraction>)\n"
                "  slides a point along the line it is snapped to\n"
                "  0 = the line's left-hand end, 1 = its right-hand end;\n"
                "  outside that is past an end, off the frame"
            )
        point = self._as_point(args[0])
        line = point.slides_on_line()
        if line is None:
            raise CommandError(
                f"{self._point_name(point)} isn't snapped to a line, so "
                "there is nothing to slide it along. Snap Point to Line "
                "puts an existing point on one; (point <line> <fraction>) "
                "makes a new one already on it."
            )
        if point.anchor().locked:
            raise CommandError(
                f"{self._point_name(point)} is locked to "
                f"{self._line_name(line)}, so it is held where it is. "
                "Unlock From Line on its menu lets it slide again."
            )
        fraction = self._as_canvas_fraction(args[1])
        if not self.scene.slide_point_to(point, fraction):
            raise CommandError(
                f"{self._line_name(line)} doesn't cross the canvas, so there "
                "is no span to measure a fraction along."
            )
        return point

    def _point_at_infinity(self, line: LineItem) -> PointItem:
        """``(point L1 infinity)`` — the ideal point a line runs to.

        Parallel lines share one, so asking a second line in the same
        direction gives back the same point, now carrying both. Shown again if
        it had been hidden.

        Args:
            line: The line to read the direction from.

        Returns:
            The point at infinity.
        """
        if line.ideal_direction() is None:
            raise CommandError(
                f"{self._line_name(line)} has no direction to run in."
            )
        point = self.scene.add_point_at_infinity(line)
        if point is None:
            raise CommandError(
                f"{self._line_name(line)} doesn't cross the canvas, so there "
                "is no edge to draw its point at infinity on."
            )
        return point

    def _meet_of(self, a: LineItem, b: LineItem) -> PointItem:
        """The point where two lines meet, shown if it was hidden.

        Nothing is created: a point is already kept wherever lines cross. If
        it was hidden, asking for it is a good enough reason to draw it again.
        """
        if a is b:
            raise CommandError("A line meets itself everywhere.")
        point = self.scene.meet_of(a, b)
        if point is None:
            if a.is_parallel_to(b):
                raise CommandError(
                    f"{self._line_name(a)} and {self._line_name(b)} are "
                    "parallel: they meet at infinity. Try "
                    f"(point {self._line_name(a)} infinity)."
                )
            raise CommandError(
                f"{self._line_name(a)} and {self._line_name(b)} don't meet on "
                "the canvas — they cross off it."
            )
        if point.set_shown(True):
            self.scene.commit_undo()
        return point

    def _each(self, argument, what):
        """Apply ``what`` to one element or to every element in a list.

        Args:
            argument: An element, or a list of them.
            what: Callable taking one element and returning a line of output.

        Returns:
            The outputs, newline-joined.
        """
        value = self._value(argument)
        if isinstance(value, list):
            if not value:
                raise CommandError("That list is empty.")
            return "\n".join(what(item) for item in value)
        return what(self._as_element(argument))

    def _form_draw_triangle(self, args) -> list:
        """``(draw-triangle P1 P2 P3)`` — the three sides joining three points.

        Takes three points, or a list of three: ``(draw-triangle tri)`` works
        just as well. A side that is already drawn is reused rather than drawn
        again, so triangles sharing an edge don't stack lines on top of each
        other.

        Returns:
            The three sides, as a list.
        """
        points = []
        for argument in args:
            value = self._value(argument)
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, str):
                    item = self.resolve_point(item)
                if not isinstance(item, PointItem):
                    raise CommandError(f"Expected a point, got {item!r}.")
                points.append(item)
        if len(points) != 3:
            raise CommandError(
                "Usage: (draw-triangle <point> <point> <point>)\n"
                "   or: (draw-triangle <list of three points>)\n"
                f"  got {len(points)} point(s)."
            )
        for index, point in enumerate(points):
            if any(other is point for other in points[index + 1:]):
                raise CommandError(
                    "A triangle needs three distinct points; that is the same "
                    "point twice."
                )
        if self._collinear(*points):
            raise CommandError(
                "Those three points are collinear, so they bound no triangle "
                "— all three sides would be the same line."
            )
        sides = [
            self._join(points[first], points[second])
            for first, second in ((0, 1), (1, 2), (2, 0))
        ]
        return sides

    def _form_draw_cevians(self, args) -> list:
        """``(draw-cevians tri L1)`` — a cevian for each crossing on a line.

        Each side of the triangle meets the given line somewhere, and that
        meeting point is already joined to the two vertices of its own side.
        The third vertex is the one with no edge to it; this draws that edge,
        for each of the three crossings.

        Returns:
            The three cevians, as a list.
        """
        if len(args) < 2:
            raise CommandError(
                "Usage: (draw-cevians <point> <point> <point> <line>)\n"
                "   or: (draw-cevians <triangle> <line>)"
            )
        across = self._as_line(args[-1])
        corners = self._flatten(args[:-1], PointItem, "point")
        if len(corners) != 3:
            raise CommandError(
                f"A triangle is three points; got {len(corners)}."
            )
        drawn = []
        for index in range(3):
            first, second = corners[index], corners[(index + 1) % 3]
            apex = corners[(index + 2) % 3]
            side = self._existing_side(first, second)
            if side is None:
                raise CommandError(
                    f"{self._point_name(first)} and {self._point_name(second)} "
                    "aren't joined — draw the triangle first."
                )
            crossing = self.scene.meet_of(side, across)
            if crossing is None:
                raise CommandError(
                    f"{self._line_name(side)} doesn't meet "
                    f"{self._line_name(across)} on the canvas, so there is no "
                    "point there to draw to."
                )
            drawn.append(self._join(apex, crossing))
        return drawn

    @staticmethod
    def _collinear(a: PointItem, b: PointItem, c: PointItem) -> bool:
        """Whether three points lie on one line."""
        first, second, third = a.center(), b.center(), c.center()
        cross = (second.x() - first.x()) * (third.y() - first.y()) - (
            second.y() - first.y()
        ) * (third.x() - first.x())
        return abs(cross) < 1e-6

    def _existing_side(self, a: PointItem, b: PointItem):
        """The line the figure already has through both points, if any.

        Two distinct points determine one line, so if the figure already says
        both of these lie on a line, that line *is* their join and there is
        nothing to draw. The test is the dual of
        :meth:`_form_lines_through`, and asks the same recorded-relation
        question: a crossing on a side is on that side, so joining it to
        either end of that side asks for the side itself.

        A line bound to both points is preferred, so a side drawn as a side
        comes back ahead of one the two merely happen to share.
        """
        through = self.scene.lines_through
        shared = [
            line
            for line in through(a)
            if any(other is line for other in through(b))
        ]
        pair = {id(a), id(b)}
        for line in shared:
            ends = {
                id(line.bound_point(end))
                for end in (1, 2)
                if line.bound_point(end) is not None
            }
            if ends == pair:
                return line
        return shared[0] if shared else None

    def _join(self, a: PointItem, b: PointItem) -> LineItem:
        """The line joining two points, drawn only if it isn't there already."""
        existing = self._existing_side(a, b)
        if existing is not None:
            return existing
        line = self.scene.add_line_between(a, b)
        if line is None:
            if a.is_at_infinity() and b.is_at_infinity():
                raise CommandError(
                    "Those are both points at infinity. They do lie on one "
                    "line together — the line at infinity — but it is not a "
                    "line that can be drawn."
                )
            raise CommandError(
                "Can't draw a side: two of those points are in the same place."
            )
        return line

    # -- Projectivities ----------------------------------------------------

    def _form_perspectivity(self, args) -> Projectivity:
        """``(perspectivity C L1 L2)`` — the range on L1 projected from C onto L2.

        Coxeter's perspectivity, §1.6 (printed page 10). It is a **value**,
        not a drawing: nothing is constructed until it is called on a point::

            (define p (perspectivity C L1 L2))
            (p A)      ; A on L1, the answer on L2
            (p B)      ; B on L2, the answer on L1

        Either line will do. The correspondence is between the two ranges,
        and the same join reads it in both directions, so the point decides
        which way it is read — "from" and "to" name the lines, not a
        restriction on the caller.

        The centre must lie on neither line, and that is the check worth
        having. Every join from a point *on* a line is the line itself, so a
        centre on the source line carries the whole range to one point. It is
        also the easy mistake to make in the two-perspectivity product, where
        each centre belongs to the line the *other* step touches, and getting
        it the wrong way round gives a figure that quietly means nothing.

        Returns:
            The perspectivity, as a one-step :class:`Projectivity`.
        """
        if len(args) != 3:
            raise CommandError(
                "Usage: (perspectivity <centre> <from-line> <to-line>)\n"
                "  e.g. (perspectivity C L1 L2)\n"
                "  The centre lies on neither line. It is a value — call\n"
                "  it on a point of either line to get the corresponding\n"
                "  point on the other."
            )
        centre = self._as_point(args[0])
        source = self._as_line(args[1])
        target = self._as_line(args[2])
        if source is target:
            raise CommandError(
                "A perspectivity relates ranges on two distinct lines, and "
                f"those are both {self._line_name(source)}."
            )
        on = self.scene.lines_through(centre)
        for line, role in ((source, "projected from"), (target, "projected onto")):
            if any(other is line for other in on):
                raise CommandError(
                    f"{self._point_name(centre)} lies on "
                    f"{self._line_name(line)}, the line being {role}, so it "
                    "is no centre of perspectivity for it: every join from a "
                    "point on a line is that line again, and the whole range "
                    "would go to the one point.\n"
                    "  In the two-perspectivity product each centre lies on "
                    "the line the other step touches, so to carry l to n by "
                    "way of the axis m, project from the centre on n first."
                )
        return Projectivity([Perspectivity(centre, source, target)])

    def _form_projectivity(self, args) -> Projectivity:
        """``(projectivity <perspectivity> …)`` — their product.

        Two perspectivities suffice to relate ranges on any two distinct
        lines, and that product is the projectivity; the line the intermediate
        range lies on is its **axis**, Coxeter's "intermediary line" (§1.6,
        printed page 11). Given centres A on l and C on n, and the axis m::

            (define phi (projectivity (perspectivity C l m)
                                      (perspectivity A m n)))
            (phi X)

        carries a point X of the range on l to its corresponding point on n —
        and A itself to C, which is the pair the two centres are. Mapping it
        over a range gives the corresponding points all at once::

            (map phi (points-on l))

        Consecutive steps chain through the line they **share**, and that
        shared line is the axis. Which way round each step was written does
        not matter: a perspectivity is a correspondence between two ranges,
        not a procedure run on one of them, so a step is turned to meet the
        one before it rather than refused::

            (projectivity (perspectivity P1 L2 L4)
                          (perspectivity P2 L3 L2))

        shares L2, so it is the chain L4 to L2 to L3, and reads back written
        that way. A step written the way the chain already runs is left
        alone, so the order it is written in still decides the direction
        where there is a choice. A step sharing no line with the one before
        it is refused: there is no range to carry across.

        Returns:
            The projectivity.
        """
        if not args:
            raise CommandError(
                "Usage: (projectivity <perspectivity> …)\n"
                "  e.g. (projectivity (perspectivity C L1 L3)\n"
                "                     (perspectivity A L3 L2))\n"
                "  Steps chain through the line they share — L3 there, which\n"
                "  is the axis. Call the result on a point."
            )
        pieces = []
        for argument in args:
            value = self._one(self._value(argument), "perspectivity")
            if not isinstance(value, Projectivity):
                raise CommandError(
                    "A projectivity is a product of perspectivities, but that "
                    f"is {self._describe(value)}. Write each step as "
                    "(perspectivity <centre> <from-line> <to-line>)."
                )
            pieces.append(value)
        return Projectivity(self._chained(pieces))

    def _chained(self, pieces: list) -> list:
        """The steps of several perspectivities, as one chain.

        Each piece is turned, if it needs to be, so that it starts on the
        line the one before it ends on. Turning one costs nothing and means
        nothing: :meth:`Perspectivity.reversed` is the same centre with the
        lines swapped, the same joins, the same correspondence read from the
        other side.

        A piece written the way the chain already runs is left alone, so
        where both ways would join up — two steps relating the same pair of
        lines — the order it was written in is the one that is taken. The
        first piece is turned only when the second asks it to, and only when
        leaving it alone would not have joined up at all.

        Args:
            pieces: The perspectivities, in the order they were written.

        Returns:
            The steps, in one order.

        Raises:
            CommandError: If two consecutive pieces share no line.
        """
        first = pieces[0]
        if len(pieces) > 1 and not self._shares(first.target(), pieces[1]):
            if self._shares(first.source(), pieces[1]):
                first = first.reversed()
        steps = list(first.steps)
        for piece in pieces[1:]:
            end = steps[-1].target
            if piece.target() is end and piece.source() is not end:
                piece = piece.reversed()
            elif piece.source() is not end:
                raise CommandError(
                    f"That step relates {self._line_name(piece.source())} "
                    f"and {self._line_name(piece.target())}, and the one "
                    f"before it ends on {self._line_name(end)}, which is "
                    "neither. Two perspectivities chain through the line "
                    "they share, and that line is the axis — so each step "
                    "must have a line in common with the one before it."
                )
            steps.extend(piece.steps)
        return steps

    @staticmethod
    def _shares(line: LineItem, piece: Projectivity) -> bool:
        """Whether a chain of perspectivities starts or ends on this line."""
        return piece.source() is line or piece.target() is line

    def _carry(self, projectivity: Projectivity, argument) -> PointItem:
        """Carry a point through a projectivity, constructing as it goes.

        Each step joins the centre to the point and takes where that join
        crosses the step's target line. Both are real: the join is a line
        bound to its ends and the image is a crossing, so the correspondence
        holds when the figure is dragged. A join the figure already has is
        reused rather than drawn over, which is what lets a projectivity be
        mapped across a whole range without stacking lines on it.

        A point on **either** of the two lines has a corresponding point:
        the chain is run forwards for a point on the line it starts from,
        and backwards for one on the line it ends on. See :meth:`_facing`.

        Args:
            projectivity: The chain to carry it through.
            argument: The point to start from, which must lie on one of the
                two lines the chain relates.

        Returns:
            The corresponding point, on the other line.
        """
        point = self._as_point(argument)
        named = projectivity.name or "that projectivity"
        for step in self._facing(projectivity, point, named):
            self._step_still_there(step, named)
            if step.centre.center() == point.center():
                raise CommandError(
                    f"{self._point_name(point)} is exactly where the centre "
                    f"{self._point_name(step.centre)} is, so there is no join "
                    "to project along."
                )
            join = self._join(step.centre, point)
            image = self.scene.meet_of(join, step.target)
            if image is None:
                raise CommandError(
                    f"{self._line_name(join)} and "
                    f"{self._line_name(step.target)} do not cross anywhere on "
                    "the canvas, so the corresponding point has nowhere to be "
                    "marked. Either they are parallel, in which case they "
                    "meet at a point at infinity — (point "
                    f"{self._line_name(step.target)} infinity) surfaces it — "
                    "or they cross outside the frame."
                )
            drift = _distance_to_line(image, step.target)
            if drift > self.MEET_DRIFT:
                raise CommandError(
                    f"The crossing of {self._line_name(join)} and "
                    f"{self._line_name(step.target)} has been fused with a "
                    f"neighbouring one, {drift:.1f}px away: the canvas is "
                    "treating crossings closer together than "
                    f"{self.scene.crossing_tolerance():g}px as the one point, "
                    "which is what makes three lines dragged to concur meet "
                    "once rather than three times. Here it would answer with "
                    f"a point that is not on {self._line_name(step.target)} "
                    "at all, so it answers with nothing instead.\n"
                    "  (canvas fuse-crossings false)   each crossing its own "
                    "point unless the lines concur"
                )
            point = image
        return point

    def _facing(
        self, projectivity: Projectivity, point: PointItem, named: str
    ) -> list:
        """Which way to run a projectivity for this point, as its steps.

        A perspectivity is a correspondence, not a procedure: the join that
        carries a point of one line to the other carries a point of the
        other back. So a point on either end line has a corresponding point,
        and the direction is read off the point rather than asked for.

        Which way the chain was written decides only one case — a point on
        **both** end lines, which is where they cross. For a single
        perspectivity there is nothing to decide: the crossing corresponds
        to itself either way. For a longer chain the two readings differ,
        and the order the product was written in wins; the other reading is
        had by writing the product the other way round.

        Args:
            projectivity: The chain about to be run.
            point: The point to carry.
            named: What to call the projectivity in a message.

        Returns:
            Its steps, in the order to apply them.
        """
        on = self.scene.lines_through(point)
        if any(line is projectivity.source() for line in on):
            return projectivity.steps
        if any(line is projectivity.target() for line in on):
            return projectivity.reversed().steps
        raise CommandError(
            f"{self._point_name(point)} is on neither "
            f"{self._line_name(projectivity.source())} nor "
            f"{self._line_name(projectivity.target())}, the two lines "
            f"{named} relates, so it has no corresponding point under it. "
            "The figure has to say the point is on one of them — a crossing "
            "on it, or a point made with (point "
            f"{self._line_name(projectivity.source())} <fraction>) — rather "
            "than merely looking as though it is."
        )

    def _step_still_there(self, step: Perspectivity, named: str) -> None:
        """Refuse a step whose centre or lines have left the canvas.

        A name outlives what it was built from, so a projectivity can be held
        after its axis is deleted. Saying which part went beats an error from
        inside Qt.

        Args:
            step: The perspectivity about to be applied.
            named: What to call the projectivity in the message.
        """
        for item, role in (
            (step.centre, "a centre"),
            (step.source, "a line it projects from"),
            (step.target, "a line it projects onto"),
        ):
            if not _on_canvas(item):
                raise CommandError(
                    f"{named} can't be used: {role} is no longer on the "
                    "canvas."
                )

    # -- Enumerators -------------------------------------------------------

    #: Most sides one (join …) will draw before refusing. Joining n points
    #: pairwise is n(n-1)/2 lines, which runs away fast: 20 points is 190.
    JOIN_LIMIT = 300

    #: Most lines one pencil may have. Past this the point is solid ink.
    PENCIL_LIMIT = 360

    #: Most times (repeat …) will run a form.
    REPEAT_LIMIT = 100

    #: How far off its line a constructed point may sit before a step is
    #: refused, in scene pixels. A crossing taken from the figure is exact,
    #: so anything measurable here means the canvas has fused this crossing
    #: with a neighbouring one — see :meth:`_carry`. Half a pixel is far
    #: below anything visible and far above floating-point noise.
    MEET_DRIFT = 0.5

    def _form_points(self, args) -> list:
        """``(points)`` — every point on the canvas, as a list."""
        if args:
            raise CommandError("(points) takes nothing.")
        return list(self._points())

    def _form_lines(self, args) -> list:
        """``(lines)`` — every line on the canvas, as a list."""
        if args:
            raise CommandError("(lines) takes nothing.")
        return list(self._lines())

    def _form_meets(self, args) -> list:
        """``(meets <lines>)`` — the points where those lines cross."""
        lines = self._flatten(args, LineItem, "line")
        wanted = {id(line) for line in lines}
        return [
            point
            for point in self._points()
            if point.is_meet()
            and sum(1 for ln in point.meeting_lines() if id(ln) in wanted) >= 2
        ]

    def _form_lines_through(self, args) -> list:
        """``(lines-through P1)`` — the lines that point lies on.

        A list of points may be given, in which case the lines through any of
        them come back, each once.
        """
        points = self._flatten(args, PointItem, "point")
        if not points:
            raise CommandError("Usage: (lines-through <point>)")
        found = []
        for point in points:
            for line in self.scene.lines_through(point):
                if not any(other is line for other in found):
                    found.append(line)
        return found

    def _form_points_on(self, args) -> list:
        """``(points-on L1 <points>)`` — those of them that lie on the line.

        With no list, every point on the line. The dual of
        :meth:`_form_lines_through`, and it asks the same question: the figure
        has to *say* the point is on the line — it is the line's crossing, or
        bound, pinned or anchored to it.
        """
        return self._by_incidence(args, "points-on", on=True)

    def _form_points_off(self, args) -> list:
        """``(points-off L1 <points>)`` — those of them that do not."""
        return self._by_incidence(args, "points-off", on=False)

    def _by_incidence(self, args, form: str, on: bool) -> list:
        if not args:
            raise CommandError(f"Usage: ({form} <line> [<points>])")
        line = self._as_line(args[0])
        candidates = (
            self._flatten(args[1:], PointItem, "point")
            if len(args) > 1
            else list(self._points())
        )
        return [
            point
            for point in candidates
            if self._lies_on(point, line) == on
        ]

    def _lies_on(self, point: PointItem, line: LineItem) -> bool:
        """Whether the figure records this point as lying on this line.

        The one test behind ``(points-on …)``, ``(points-off …)`` and
        ``(points-between …)``, so a point counts as on a line in the same
        sense wherever the question is asked. It is a question about the
        figure's relations, not about where things happen to sit — see
        :meth:`~prism.canvas.scene.CanvasScene.lines_through`.

        Args:
            point: The point.
            line: The line.

        Returns:
            Whether the point lies on it.
        """
        return any(other is line for other in self.scene.lines_through(point))

    def _form_points_between(self, args) -> list:
        """``(points-between L1 P1 P2)`` — the points of L1 between those two.

        The range on a segment, read off it. What
        :meth:`_form_add_range` puts there comes back from here, in the same
        order, and a segment already named is asked the same question the
        short way::

            (define s (segment-on L1 P1 P2))
            (add-range s 10)        places ten
            (points-between s)      gives those ten back

        The ends are **not** in the list, which is what *between* says, and
        is the rule ``(add-range …)`` places by. For every point on the line,
        ends included, that is ``(points-on L1)``.

        A point has to lie on the line in the figure's sense — the test
        :meth:`_form_points_on` applies, by way of :meth:`_lies_on` — and to
        be strictly between the ends along it. One beyond an end is on the
        line and not between them, so what comes back is the segment's own
        range and nothing else.

        Args:
            args: A segment, or a line and two of its points.

        Returns:
            The points, in order from the end named first, so they compose:
                ``(join (points-between s))``, ``(pairs phi (points-between
                s))``.
        """
        segment = self._segment_named_by(args, _POINTS_BETWEEN_USAGE)
        line = segment.line
        at = [
            self.scene.fraction_along_line(line, end.center())
            for end in segment.ends()
        ]
        if any(fraction is None for fraction in at):
            raise CommandError(
                f"{self._line_name(line)} doesn't cross the canvas, so there "
                "is no span along it to measure places in."
            )
        start, stop = at
        low, high = min(start, stop), max(start, stop)
        # The ends need no excluding by name: their own fractions are the
        # bounds, and anything stacked on one shares them, so a strict
        # comparison leaves out the ends and their doubles alike.
        found = [
            (self.scene.fraction_along_line(line, point.center()), point)
            for point in self._points()
            if self._lies_on(point, line)
        ]
        found = [pair for pair in found if low < pair[0] < high]
        # Stable, so two points in the same place stay in the order the
        # canvas made them; from the end named first, as (add-range …) steps.
        found.sort(key=lambda pair: pair[0], reverse=start > stop)
        return [point for _, point in found]

    def _form_join(self, args) -> list:
        """``(join <points>)`` — a line between every pair of them.

        The sides a net is made of. A pair the figure already has a line
        through is left alone rather than drawn over, so joining overlapping
        sets doesn't stack lines, and each line comes back once however many
        pairs it answered for.
        """
        points = self._flatten(args, PointItem, "point")
        if len(points) < 2:
            raise CommandError("(join …) needs at least two points.")
        pairs = len(points) * (len(points) - 1) // 2
        if pairs > self.JOIN_LIMIT:
            raise CommandError(
                f"That would draw {pairs} lines from {len(points)} points "
                f"(the limit is {self.JOIN_LIMIT}). Narrow the list — (take …) "
                "or (diff …) — and join a part of it."
            )
        drawn = []
        for first in range(len(points)):
            for second in range(first + 1, len(points)):
                a, b = points[first], points[second]
                if a is b or a.center() == b.center():
                    continue
                line = self._join(a, b)
                if not any(other is line for other in drawn):
                    drawn.append(line)
        return drawn

    def _form_diff(self, args) -> list:
        """``(diff <list> <list>)`` — what is in the first but not the second.

        Set difference, and the exact counterpart of
        :meth:`_form_intersect`: this drops the elements the second list has,
        where that one keeps them. Between them they divide the first list in
        two, in its own order.

        Elements are matched by **identity**, not by looking alike — two
        points in the same place are two points.

        Returns:
            What is left, in the order the first list had it.
        """
        if len(args) != 2:
            raise CommandError(
                "Usage: (diff <list> <list>)\n"
                "  e.g. (diff (points) (points-on L1))"
            )
        keep = self._as_list(args[0])
        drop = {id(item) for item in self._as_list(args[1])}
        return [item for item in keep if id(item) not in drop]

    def _form_without_moved(self, args):
        """``(without …)`` was renamed, to sit with the other set forms."""
        raise CommandError(
            "(without …) is now (diff …), to go with (intersect …):\n"
            "  (diff a b)   what is in a but not in b"
        )

    def _form_intersect(self, args) -> list:
        """``(intersect <list> <list>)`` — what is in both.

        The exact counterpart of :meth:`_form_diff`: it keeps the elements
        of the first list that appear in the second, where that one drops
        them. Between them they divide the first list in two, in its own
        order, so ``(list (intersect a b) (diff a b))`` is ``a`` again.

        Elements are matched by **identity**, not by looking alike — two
        points in the same place are two points.

        Returns:
            The shared elements, in the order the first list had them.
        """
        if len(args) != 2:
            raise CommandError(
                "Usage: (intersect <list> <list>)\n"
                "  e.g. (intersect (points-on L1) (points-on L2))"
            )
        keep = self._as_list(args[0])
        shared = {id(item) for item in self._as_list(args[1])}
        return [item for item in keep if id(item) in shared]

    def _form_take(self, args) -> list:
        """``(take <n> <list>)`` — the first n of a list."""
        if len(args) != 2:
            raise CommandError("Usage: (take <count> <list>)")
        count = int(self._as_float(args[0], "a count"))
        return self._as_list(args[1])[:max(0, count)]

    def _form_last(self, args) -> list:
        """``(last <n> <list>)`` — the last n of a list.

        Points come in creation order, so the last of them are the ones the
        step before just made. That is how a net reaches forward instead of
        re-joining the seed it started from.
        """
        if len(args) != 2:
            raise CommandError("Usage: (last <count> <list>)")
        count = int(self._as_float(args[0], "a count"))
        items = self._as_list(args[1])
        return items[-count:] if count > 0 else []

    def _form_repeat(self, args):
        """``(repeat <n> <form>)`` — run a form n times.

        The form is re-evaluated each round, so anything reading the canvas —
        ``(points)``, ``(lines)`` — sees what the round before it made. That
        is how a net grows without naming each generation.
        """
        if len(args) != 2:
            raise CommandError("Usage: (repeat <count> <form>)")
        count = int(self._as_float(args[0], "a count"))
        if count < 0 or count > self.REPEAT_LIMIT:
            raise CommandError(
                f"Repeat between 0 and {self.REPEAT_LIMIT} times."
            )
        result = None
        for _ in range(count):
            result = self._value(args[1])
        return result

    #: Most numbers one ``(range …)`` may give.
    RANGE_LIMIT = 200

    def _form_range(self, args) -> list:
        """``(range 2/10 9/10 1/10)`` — the numbers from one to another.

        The numeric list the rest of the language had no way to write.
        :meth:`_form_list` gathers *elements*, so when the thing that
        varies is a position rather than a point there was nothing for
        :meth:`_form_map` to walk::

            (map (lambda (d) (add point 3/10 d)) (range 2/10 9/10 1/10))

        **Both ends are included** when the step divides the span, which
        is what "2/10 to 9/10 by tenths" means read aloud. The walk runs
        from the first number toward the second whichever way round they
        are, so the step is taken as a distance and its sign ignored.

        Numbers, not positions: angles work as readily as fractions, as in
        ``(range 0 150 30)`` for a pencil.

        Args:
            args: From, to, and the step between.

        Returns:
            The numbers.
        """
        if len(args) != 3:
            raise CommandError(
                "Usage: (range <from> <to> <step>)\n"
                "  e.g. (range 2/10 9/10 1/10) - 2/10, 3/10, … 9/10\n"
                "  Both ends are included; fractions and decimals both\n"
                "  work, and so do plain numbers like angles."
            )
        start = self._as_number(args[0], "a number")
        stop = self._as_number(args[1], "a number")
        step = abs(self._as_number(args[2], "a step"))
        if step == 0:
            raise CommandError(
                "A step of 0 never arrives. Give the distance between one\n"
                "number and the next, e.g. (range 2/10 9/10 1/10)."
            )
        # The tolerance is what makes the far end land: 9/10 reached by
        # tenths from 2/10 is 0.8999999999999999 in binary, which would
        # otherwise stop one number short.
        count = int(abs(stop - start) / step + 1e-9) + 1
        if count > self.RANGE_LIMIT:
            raise CommandError(
                f"That is {count} numbers, and (range …) gives at most "
                f"{self.RANGE_LIMIT}.\nUse a larger step."
            )
        way = 1.0 if stop >= start else -1.0
        return [start + way * step * index for index in range(count)]

    def _as_list(self, argument) -> list:
        """An argument as a list, whether it is one or a single element."""
        value = self._value(argument)
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            value = self._as_element(argument)
        return [value]

    def _flatten(self, args, kind, noun: str) -> list:
        """Every element across the arguments, checked to be of one kind.

        A pair opens into its two, so a list of them — what ``(pairs …)``
        gives — feeds every form that takes elements without that form
        having to know what a pair is. This is the **only** place that
        opens one: no form can be handed a bare pair, since the only thing
        that makes pairs makes a list of them, so :meth:`_as_list` knowing
        about pairs as well would be a second mechanism for one rule.
        """
        found = []
        for argument in args:
            for item in self._opened(self._as_list(argument)):
                if not isinstance(item, kind):
                    raise CommandError(
                        f"Expected a {noun}, got {self._element_name(item)}."
                    )
                if not any(other is item for other in found):
                    found.append(item)
        return found

    @staticmethod
    def _opened(items: list) -> list:
        """The items, with any pair replaced by the two things in it.

        Args:
            items: Values, some of which may be pairs.

        Returns:
            The items, one level flatter.
        """
        opened = []
        for item in items:
            opened.extend(item.both() if isinstance(item, Pair) else [item])
        return opened

    def _form_rm(self, args) -> str:
        if len(args) != 1:
            raise CommandError(
                "Usage: (rm <element>)\n"
                "  element: a label (A, a) or an id from (ls) (P1, L1)\n"
                "  e.g. (rm P1)"
            )
        value = self._value(args[0])
        if isinstance(value, list):
            if not value:
                raise CommandError("That list is empty.")
            # Names are positional, so read them all before removing any:
            # otherwise every line of the output says P1.
            described = [self._render(item) for item in value]
            return "\n".join(
                self._remove_one(item, text)
                for item, text in zip(value, described)
            )
        return self._remove_one(self._as_element(args[0]))

    def _remove_one(self, element, described: str | None = None) -> str:
        if described is None:
            described = self._render(element)
        if isinstance(element, PointItem) and element.is_meet():
            # The lines still meet there, so the point can't be removed — but
            # it can be put out of the way, which is what was meant.
            element.set_shown(False)
            self.scene.commit_undo()
            return (
                f"Hid {described}\n"
                "  (the lines still cross there; (show -all) brings it back)"
            )
        self.scene.remove_element(element)
        return f"Removed {described}"

    def _form_label(self, args):
        if not args:
            raise CommandError(_LABEL_USAGE)
        first = args[0]
        if isinstance(first, str) and first.startswith("-"):
            if len(args) != 1:
                raise CommandError(f"{first} takes nothing else.")
            key = first.lstrip("-").lower()
            if key == "auto":
                points, lines = self.scene.auto_label()
                return (
                    f"Labelled {_count(points, 'point')} "
                    f"and {_count(lines, 'line')}."
                )
            if key == "clear":
                return f"Cleared {_count(self.scene.clear_labels(), 'label')}."
            raise CommandError(
                f"Unknown qualifier: {first!r}. Use -auto or -clear."
            )
        if len(args) != 2:
            raise CommandError(_LABEL_USAGE)
        text = str(self._value(args[1]))
        value = self._value(args[0])
        if isinstance(value, list):
            # One name would be ambiguous across several elements, so each
            # gets the text with its position appended: A1, A2, A3.
            for index, element in enumerate(value, 1):
                self.scene.label_element(element, f"{text}{index}")
            return self._render(value)
        element = self._as_element(args[0])
        self.scene.label_element(element, text)
        return element

    #: Dash styles a line can be given, as ``(format …)`` names them.
    LINE_STYLES = {
        "solid": Qt.SolidLine,
        "dashed": Qt.DashLine,
        "dotted": Qt.DotLine,
        "dash-dot": Qt.DashDotLine,
        "dash-dot-dot": Qt.DashDotDotLine,
    }

    def _form_format(self, args) -> str:
        """``(format L1 0.5 #d3d3d3 "dashed")`` — how an element is drawn.

        Size, then colour, then whatever is left: a **dash style** for lines,
        a **glow radius** for points. Any may be left off, and a list stands
        in for one element, so ``(format (lines) 2 red)`` restyles the canvas
        in a breath.

        Size means a line's thickness or a point's radius — the one measure
        each kind has, both in screen pixels, so neither changes with zoom.

        The last argument is read as a number if it is one and as a style
        name otherwise, which is how the two kinds share the slot. A style
        given where nothing is a line, or a glow where nothing is a point,
        says so rather than passing silently.

        Returns:
            What was formatted.
        """
        if len(args) == 2 and str(self._value(args[1])).lower() in (
            "-default", "-reset"
        ):
            return self._format_default(args[0])
        if not 2 <= len(args) <= 4:
            raise CommandError(_FORMAT_USAGE)
        size = self._as_number(args[1], "a thickness or radius")
        if size < 0:
            raise CommandError("A size below 0 draws nothing. Give 0 or more.")
        color = self._as_color(args[2]) if len(args) > 2 else None
        style = glow = None
        if len(args) > 3:
            glow = parse_fraction(self._value(args[3]))
            if glow is None:
                style = self._as_line_style(args[3])
            elif glow < 0:
                raise CommandError("A glow below 0 draws nothing. Give 0 or more.")

        elements = self._flatten(
            [args[0]], (PointItem, LineItem), "point or line"
        )
        if not elements:
            raise CommandError("(format …) needs a point or a line to work on.")
        lines = [item for item in elements if isinstance(item, LineItem)]
        points = [item for item in elements if isinstance(item, PointItem)]
        if style is not None and not lines:
            raise CommandError(
                "A dash style belongs to a line, and none of those are lines.\n"
                "A point takes (format <point> <radius> [<colour>] [<glow>])."
            )
        if glow is not None and not points:
            raise CommandError(
                "A glow is a point's surround, and none of those are points.\n"
                'A line takes a dash style there, e.g. "dashed".'
            )
        for line in lines:
            line.set_style(color=color, width=size, style=style)
        for point in points:
            point.set_display(radius=size, color=color, glow_radius=glow)
        self.scene.commit_undo()
        described = ", ".join(self._element_name(item) for item in elements)
        return f"Formatted {described}"

    def _format_default(self, argument) -> str:
        """``(format <element> -default)`` — give an element back to the style.

        Formatting something directly makes it **yours**, and the canvas's
        style stops dressing it. This hands it back: the built-in look
        returns, and the next style pass may dress it again.

        Args:
            argument: An element, or a list of them.

        Returns:
            What was reset.
        """
        elements = self._flatten(
            [argument], (PointItem, LineItem), "point or line"
        )
        if not elements:
            raise CommandError("(format … -default) needs a point or a line.")
        for item in elements:
            if isinstance(item, LineItem):
                item.reset_style()
            else:
                item.reset_display()
        self.scene.apply_style()
        self.scene.commit_undo()
        described = ", ".join(self._element_name(item) for item in elements)
        return f"Reset {described} to the default look"

    #: Canvas properties ``(canvas …)`` can read, and which of them it can
    #: set. The style is listed but not set here: it has its own form, and
    #: one setting with two spellings is a question of which is stale.
    CANVAS_PROPERTIES = ("auto-intersect", "fuse-crossings", "style")

    def _form_canvas(self, args) -> str:
        """``(canvas auto-intersect false)`` — a property of the canvas itself.

        With no arguments it lists them; with one it reports that one; with
        two it sets it.

        Args:
            args: A property name, and a value to set it to.

        Returns:
            What the property is, or has become.
        """
        if not args:
            return "\n".join(
                f"  {name:<16} {self._canvas_property(name)}"
                for name in self.CANVAS_PROPERTIES
            )
        name = str(self._value(args[0])).lower()
        if name not in self.CANVAS_PROPERTIES:
            known = ", ".join(self.CANVAS_PROPERTIES)
            raise CommandError(
                f"The canvas has no property {name!r}. It has: {known}."
            )
        if len(args) == 1:
            return f"{name} {self._canvas_property(name)}"
        if len(args) != 2:
            raise CommandError(_CANVAS_USAGE)
        if name == "style":
            raise CommandError(
                'The style is set with (style "<script>"), which reads the '
                "script and applies it. (canvas) reports it."
            )
        wanted = self._as_flag(args[1])
        if name == "fuse-crossings":
            return self._set_fuse_crossings(wanted)
        if not self.scene.set_auto_intersect(wanted):
            return f"auto-intersect was already {self._flag_text(wanted)}."
        self.scene.commit_undo()
        if wanted:
            return (
                "auto-intersect true — a point is kept wherever lines cross."
            )
        return (
            "auto-intersect false — only the crossings you ask for are "
            "marked. (point <line> <line>) marks one; the rest were cleared, "
            "except any you had labelled, hidden, built on or asked for."
        )

    def _set_fuse_crossings(self, wanted: bool) -> str:
        """Set ``fuse-crossings``, and say what it has become.

        Args:
            wanted: Whether crossings near each other are the one point.

        Returns:
            What changed, in words.
        """
        if not self.scene.set_fuse_crossings(wanted):
            return f"fuse-crossings was already {self._flag_text(wanted)}."
        self.scene.commit_undo()
        if wanted:
            return (
                f"fuse-crossings true — crossings within "
                f"{self.scene.snap_radius():g}px of each other are the one "
                "point again."
            )
        return (
            "fuse-crossings false — lines meet at one point only where they "
            "actually concur. Crossings that merely come close are now "
            "separate points, which is what a range carried through a "
            "projectivity needs: its images bunch up, and that bunching is "
            "the thing being shown."
        )

    def _form_canvas_moved(self, args) -> str:
        """Say where ``(canvas-auto-intersect …)`` went.

        One form for every canvas property keeps the next one from costing a
        new command name, as ``(add line …)`` became ``(add-line …)``.

        Args:
            args: Ignored.

        Raises:
            CommandError: Always; this form points at the other.
        """
        raise CommandError(
            "Canvas properties share one form:\n"
            "  (canvas auto-intersect false)   set it\n"
            "  (canvas auto-intersect)         report it\n"
            "  (canvas)                        list them all"
        )

    def _canvas_property(self, name: str) -> str:
        """A canvas property as the user would read it.

        Args:
            name: One of :data:`CANVAS_PROPERTIES`.

        Returns:
            Its value, as text.
        """
        if name == "auto-intersect":
            return self._flag_text(self.scene.auto_intersect())
        if name == "fuse-crossings":
            return self._flag_text(self.scene.fuse_crossings())
        path = self.scene.style_path()
        return path if path else "(none)"

    #: What counts as yes and no in a canvas property.
    TRUE_WORDS = ("true", "yes", "on", "1")
    FALSE_WORDS = ("false", "no", "off", "0")

    def _as_flag(self, argument) -> bool:
        """Read a yes-or-no value.

        Args:
            argument: ``true``/``false``, or ``yes``/``no``, ``on``/``off``,
                ``1``/``0``.

        Returns:
            What it means.
        """
        value = str(self._value(argument)).strip().lower()
        if value in self.TRUE_WORDS:
            return True
        if value in self.FALSE_WORDS:
            return False
        raise CommandError(
            f"Couldn't read {value!r} as true or false. Use true or false "
            "(yes/no and on/off work too)."
        )

    @staticmethod
    def _flag_text(value: bool) -> str:
        """A yes-or-no value as the commands spell it."""
        return "true" if value else "false"

    def _form_style(self, args) -> str:
        """``(style "<script>")`` — take the canvas's default look from a script.

        The script is an ordinary one holding ``(format …)`` commands. Its
        **path** is kept, not its contents, so editing it reaches every
        drawing that points at it. It is re-read and re-asserted whenever
        anything is drawn, which is what makes it a default rather than a
        one-off.

        Args:
            args: The script, or a flag — ``-none`` to detach, ``-reapply``
                to run it again now.

        Returns:
            What happened.
        """
        if not args:
            path = self.scene.style_path()
            if path is None:
                return (
                    "No style attached. (style \"<script>\") takes the "
                    "canvas's look from a script of (format …) commands."
                )
            count = len(self.scene.style_commands())
            return f"Style: {path} ({count} command(s))"
        flag = str(self._value(args[0])).lower()
        if flag in ("-none", "-detach", "-off"):
            if not self.scene.detach_style():
                return "No style was attached."
            self.scene.commit_undo()
            return (
                "Style detached. What is drawn keeps the look it has; only "
                "what comes next is left plain."
            )
        if flag == "-reapply":
            if not self.scene.apply_style():
                raise CommandError("No style attached to re-apply.")
            self.scene.commit_undo()
            return "Style re-applied."
        if len(args) != 1:
            raise CommandError(_STYLE_USAGE)
        path = self._as_style_path(args[0])
        try:
            count = self.scene.attach_style(path)
        except OSError as exc:
            raise CommandError(f"Couldn't read that style: {exc}") from exc
        self.scene.commit_undo()
        skipped = self.scene.style_refusals()
        note = ""
        if skipped:
            note = "\n" + "\n".join(f"  skipped {line}" for line in skipped)
        if not count:
            return (
                f"Style {path} attached, but nothing in it says how "
                f"something is drawn.{note}"
            )
        return f"Style {path} attached ({count} command(s)).{note}"

    def _as_style_path(self, argument) -> str:
        """Find a style script: a path as given, or a name in the scripts folder.

        Args:
            argument: What the user wrote.

        Returns:
            An existing file's path.
        """
        from prism.settings import SCRIPT_SUFFIX, scripts_dir

        raw = str(self._value(argument)).strip()
        if not raw:
            raise CommandError(_STYLE_USAGE)
        candidates = [os.path.expanduser(raw)]
        if not raw.endswith(SCRIPT_SUFFIX):
            candidates.append(os.path.expanduser(raw) + SCRIPT_SUFFIX)
        folder = scripts_dir()
        candidates.append(os.path.join(folder, raw))
        if not raw.endswith(SCRIPT_SUFFIX):
            candidates.append(os.path.join(folder, raw + SCRIPT_SUFFIX))
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate
        raise CommandError(
            f"No style script called {raw!r}. Give a path, or the name of "
            f"one in your scripts folder ({folder})."
        )

    def _as_color(self, argument) -> QColor:
        """Read a colour: ``#rrggbb``, or a name Qt knows."""
        value = str(self._value(argument))
        color = QColor(value)
        if not color.isValid():
            raise CommandError(
                f"Couldn't read {value!r} as a colour. Use a hex code like "
                "#d3d3d3, or a name like grey."
            )
        return color

    def _as_line_style(self, argument):
        """Read a dash style by name."""
        value = str(self._value(argument)).strip().lower()
        style = self.LINE_STYLES.get(value)
        if style is None:
            raise CommandError(
                f"Unknown line style {value!r}. Use one of: "
                + ", ".join(sorted(self.LINE_STYLES))
            )
        return style

    def _form_hide(self, args) -> str:
        if len(args) != 1:
            raise CommandError("Usage: (hide <element>)  e.g. (hide P3)")
        return self._each(args[0], self._hide_one)

    def _hide_one(self, element) -> str:
        described = self._render(element)
        if not element.set_shown(False):
            return f"{described} was already hidden."
        self.scene.commit_undo()
        return f"Hid {described}"

    def _form_show(self, args) -> str:
        if len(args) != 1:
            raise CommandError(
                "Usage: (show <element>) or (show -all)  e.g. (show P3)"
            )
        first = args[0]
        if isinstance(first, str) and first.lstrip("-").lower() == "all":
            return f"Showed {_count(self.scene.show_all_points(), 'point')}."
        return self._each(first, self._show_one)

    def _show_one(self, element) -> str:
        if not element.set_shown(True):
            return f"{self._render(element)} was already showing."
        self.scene.commit_undo()
        return f"Showing {self._render(element)}"  # described as it now is

    def _form_segment(self, args) -> LineItem:
        """``(segment L1 P2 P3)`` — draw only the part between two points.

        The line itself is unchanged: it still lies where it lay, still meets
        what it meets along the drawn part, and the two points still slide
        along the whole of it. Only the drawing stops at them — and follows
        them, so moving either end moves where the segment stops.

        ``(segment L1 -full)`` puts the whole line back, which is the one
        thing the ``-full`` flag is for.

        A segment named with :meth:`_form_segment_on` can be handed over
        whole — ``(segment s)`` — which is the same cut said the short way.
        """
        if not args:
            raise CommandError(_SEGMENT_USAGE)
        if len(args) == 1:
            # The one-argument form is a segment or nothing: a bare line has
            # no part named yet. Coerced from the value already in hand, so
            # a creating form passed here runs once rather than twice.
            segment = self._value(args[0])
            if not isinstance(segment, Segment):
                raise CommandError(_SEGMENT_USAGE)
            self._segment_still_there(segment)
            self.scene.segment_between(
                segment.line, segment.start, segment.end
            )
            return segment.line
        line = self._as_line(args[0])
        if len(args) == 2:
            flag = self._value(args[1])
            if isinstance(flag, str) and flag.lstrip("-").lower() == "full":
                if not line.has_visible_range():
                    return line  # already whole; nothing to say about it
                self.scene.show_full_line(line)
                return line
        points = self._flatten(args[1:], PointItem, "point")
        if len(points) != 2:
            raise CommandError(
                f"A segment runs between two points, and that gave "
                f"{_count(len(points), 'point')}.\n" + _SEGMENT_USAGE
            )
        for point in points:
            if not line.passes_through(point):
                raise CommandError(
                    f"{self._point_name(point)} isn't on "
                    f"{self._line_name(line)}, so there is no part of the "
                    "line it could bound. Put it on the line first — "
                    f"(point {self._line_name(line)} <fraction>) places one "
                    "there, and a crossing is already on both its lines."
                )
        self.scene.segment_between(line, points[0], points[1])
        return line

    def _form_segment_on(self, args) -> "Segment":
        """``(segment-on L1 P1 P2)`` — the part of L1 between two of its points.

        A **value**, where :meth:`_form_segment` is a drawing: the canvas is
        not touched, and what comes back can be named, measured along, and
        handed to the forms that take a segment::

            (define s (segment-on L1 P1 P2))
            (add-range s 10)    ten points evenly spaced along it
            (segment s)         now draw only that part of L1

        The same words in the same order as ``(segment L1 P1 P2)``, because
        it names the same part of the same line; the ``-on`` is what says it
        is the part rather than the drawing of it.

        Both ends must be on the line, which is the check worth having: a
        point merely near it bounds nothing, and the fraction measured to it
        would be measured to its shadow on the line instead.

        A segment handed over whole — ``(segment-on s)`` — is that segment,
        as ``(segment s)`` is that cut: the forms taking a segment all read
        their arguments the same way, by :meth:`_segment_named_by`.

        Returns:
            The segment.
        """
        return self._segment_named_by(args, _SEGMENT_ON_USAGE)

    def _segment_of(self, line, start, end) -> "Segment":
        """A segment of a line, with both ends checked to be on it.

        One point named as both ends needs no check: :meth:`_flatten` keeps
        each element once, so ``(segment-on L1 P1 P1)`` arrives as a single
        point and is turned away for being one rather than two. Two
        *distinct* points in the same place do make a segment — a legitimate
        thing to name — and it is ranging along it that is impossible, which
        :meth:`_form_add_range` says at the point it matters.

        Args:
            line: The line it lies on.
            start: The point it runs from.
            end: The point it runs to.

        Returns:
            The segment.
        """
        for point in (start, end):
            if not line.passes_through(point):
                raise CommandError(
                    f"{self._point_name(point)} isn't on "
                    f"{self._line_name(line)}, so there is no part of the "
                    "line it could bound. Put it on the line first — "
                    f"(point {self._line_name(line)} <fraction>) places one "
                    "there, and a crossing is already on both its lines."
                )
        return Segment(line, start, end)

    def _segment_named_by(self, args, usage: str) -> "Segment":
        """The segment an argument list names.

        One argument is a segment already — or a line drawn as one, which is
        the same thing said by the canvas. Two or more name a line and the
        two points that bound the part. Shared, so that every form taking a
        segment takes it in both of those ways, each with its own usage line
        when the arguments will not read.

        Args:
            args: The arguments, unevaluated.
            usage: What to say when they cannot be read.

        Returns:
            The segment.
        """
        if not args:
            raise CommandError(usage)
        if len(args) == 1:
            return self._as_segment(args[0])
        line = self._as_line(args[0])
        points = self._flatten(args[1:], PointItem, "point")
        if len(points) != 2:
            raise CommandError(
                f"A segment runs between two points, and that gave "
                f"{_count(len(points), 'point')}.\n" + usage
            )
        return self._segment_of(line, points[0], points[1])

    #: Most points one (add-range …) will place. Past this a range is a
    #: stripe rather than points you could name one of.
    ADD_RANGE_LIMIT = 200

    def _form_add_range(self, args) -> list:
        """``(add-range <segment> 10)`` — points evenly spaced along a segment.

        A range of points, in Coxeter's sense, written down::

            (add-range (segment-on L1 P1 P2) 10)
            (add-range s 10)                      a segment already named

        The points go **between** the ends, not on them: the ends are already
        points, and a second point on top of one would be a duplicate nothing
        points at. So *n* points cut the segment into *n+1* equal steps, and
        the whole range — the two ends and the *n* between them — comes out
        evenly spaced.

        "Evenly" is along the line, which is as far as it goes: equal spacing
        is not a projective property, and nothing here claims it is. What the
        form gives is the even division ``(point <line> <fraction>)`` already
        measures in, done in one command instead of ten.

        Each point is anchored to the line, exactly as ``(point <line>
        <fraction>)`` leaves it, so it slides along the line and the figure
        knows it is on it. They are placed in one action: one undo step, and
        one sweep for crossings at the end rather than one per point.

        Args:
            args: The segment, and how many points to place along it.

        Returns:
            The new points, in order from the end the segment was named
                from, so they compose — ``(join (add-range s 3))``.
        """
        if len(args) != 2:
            raise CommandError(_ADD_RANGE_USAGE)
        segment = self._as_segment(args[0])
        count = self._as_count(args[1], "points", self.ADD_RANGE_LIMIT)
        line = segment.line
        at = [
            self.scene.fraction_along_line(line, end.center())
            for end in segment.ends()
        ]
        if any(fraction is None for fraction in at):
            raise CommandError(
                f"{self._line_name(line)} doesn't cross the canvas, so there "
                "is no span along it to space points out in."
            )
        start, stop = at
        if start == stop:
            raise CommandError(
                f"{self._point_name(segment.start)} and "
                f"{self._point_name(segment.end)} are in the same place on "
                f"{self._line_name(line)}, so there is nothing between them "
                "to space points out in."
            )
        step = (stop - start) / (count + 1)
        # The fractions are already known to mean places, having just been
        # measured, so add_points_along cannot come back short of them.
        return self.scene.add_points_along(
            line, [start + index * step for index in range(1, count + 1)]
        )

    def _as_segment(self, argument) -> "Segment":
        """An argument as a segment: one already named, or a line drawn as one.

        A line whose drawing has been cut down by :meth:`_form_segment`
        remembers its two ends, so it *is* a segment and reads as one here.
        A line drawn whole is not, and says so rather than picking a part of
        it to mean.

        Args:
            argument: A segment, or a line drawn as a segment.

        Returns:
            The segment.
        """
        value = self._one(self._value(argument), "segment")
        if isinstance(value, str):
            # Resolved from the value in hand rather than by evaluating the
            # argument again, so nothing nested here runs twice.
            value = self.resolve_element(value)
        if isinstance(value, Segment):
            self._segment_still_there(value)
            return value
        if isinstance(value, LineItem):
            ends = value.segment_ends()
            if ends is None:
                raise CommandError(
                    f"{self._line_name(value)} is drawn whole, so no one "
                    "part of it is the segment. Name the two ends — "
                    f"(segment-on {self._line_name(value)} <point> <point>) "
                    "— or cut the drawing down to them first with (segment "
                    f"{self._line_name(value)} <point> <point>)."
                )
            return self._segment_of(value, ends[0], ends[1])
        raise CommandError(
            f"Expected a segment, got {self._describe(value)}.\n"
            + _SEGMENT_ON_USAGE
        )

    def _segment_still_there(self, segment: "Segment") -> None:
        """Refuse a segment whose line or ends have left the canvas.

        A name outlives what it was built from, so a segment can be held
        after an end is deleted. Saying which part went beats an error from
        inside Qt.

        Args:
            segment: The segment about to be used.
        """
        named = segment.name or "that segment"
        for item, role in (
            (segment.line, "the line it lies on"),
            (segment.start, "the point it runs from"),
            (segment.end, "the point it runs to"),
        ):
            if not _on_canvas(item):
                raise CommandError(
                    f"{named} can't be used: {role} is no longer on the "
                    "canvas."
                )

    def _form_list(self, args) -> list:
        """``(list P1 P2 L1)`` — gather elements, or numbers, into a list."""
        if not args:
            raise CommandError(
                "(list …) gathers elements or numbers, e.g. (list P1 P2 P3)\n"
                "or (list 2/10 5/10).\n"
                "  To see what's on the canvas, use (ls)."
            )
        gathered = []
        for argument in args:
            value = self._value(argument)
            if isinstance(value, str) and value.lstrip("-").lower() in (
                "points", "point", "p", "lines", "line", "l"
            ):
                raise CommandError(
                    f"(list …) gathers elements now; use (ls {value}) to see "
                    "what's on the canvas."
                )
            if isinstance(value, list):
                gathered.extend(value)  # lists flatten, so they compose
            elif parse_fraction(value) is not None:
                # Numbers are values too: a list of positions is what
                # (map …) walks when the thing varying is a place rather
                # than a point.
                gathered.append(parse_fraction(value))
            else:
                gathered.append(self._as_element(argument))
        return gathered

    def _form_define(self, args) -> str:
        """``(define tri (list P1 P2 P3))`` — give a value a name.

        An element, a list, a number (``(define tilt 30)``) or a function.

        A function may be written the short way, with the name and its
        parameters together::

            (define (cevian q) (add-line (list q) (points-off L1 tri)))

        which is the same as naming a :meth:`_form_lambda`.
        """
        if args and isinstance(args[0], list):
            return self._define_function(args)
        if len(args) != 2:
            raise CommandError(
                "Usage: (define <name> <value>)\n"
                "   or: (define (<name> <param> …) <body>)   a function\n"
                "  e.g. (define tri (list P1 P2 P3))"
            )
        name = args[0]
        if not isinstance(name, str):
            raise CommandError("A name must be a bare word, e.g. (define tri …).")
        if parse_fraction(name) is not None:
            raise CommandError(f"{name!r} is a number, not a name.")
        value = self._value(args[1])
        if isinstance(value, (Lambda, Projectivity, Segment)):
            value.name = name
        elif isinstance(value, str):
            # A number is a value like any other now that (list …) and
            # (range …) carry them, so (define tilt 30) names an angle.
            number = parse_fraction(value)
            value = number if number is not None else self._as_element(args[1])
        self._variables[name] = value
        return f"{name} = {self._render(value)}"

    def _define_function(self, args) -> str:
        """``(define (cevian q) <body>)`` — a named function, the short way."""
        if not args[0]:
            raise CommandError(
                "That gives the function no name, e.g. (define (cevian q) …)."
            )
        name, params = args[0][0], args[0][1:]
        if not isinstance(name, str):
            raise CommandError(
                "A name must be a bare word, e.g. (define (cevian q) …)."
            )
        if parse_fraction(name) is not None:
            raise CommandError(f"{name!r} is a number, not a name.")
        function = self._form_lambda([list(params)] + list(args[1:]))
        function.name = name
        self._variables[name] = function
        return f"{name} = {self._render(function)}"

    #: How deep calls may nest, so a function that calls itself for ever
    #: says so rather than dying inside Python.
    CALL_LIMIT = 50

    def _form_lambda(self, args) -> Lambda:
        """``(lambda (q) <body>)`` — a function, as a value.

        The parameters are bare words in a list; the body is one or more
        forms, run in order with the parameters bound, and the last one's
        value is the function's value. Nothing is evaluated until it is
        called.

        Give it a name with :meth:`_form_define` and it reads as a command of
        its own::

            (define cevian (lambda (q) (add-line (list q) (points-off L1 tri))))
            (cevian P4)

        Returns:
            The function.
        """
        if len(args) < 2:
            raise CommandError(
                "Usage: (lambda (<name> …) <body>)\n"
                "  e.g. (lambda (q) (add-line (list q) (points-off L1 tri)))\n"
                "  The names are the parameters; the body runs when the\n"
                "  function is called."
            )
        params = args[0]
        if not isinstance(params, list):
            raise CommandError(
                "A lambda's parameters go in their own parentheses, e.g. "
                "(lambda (q) …) — one name per argument."
            )
        for param in params:
            if not isinstance(param, str):
                raise CommandError(
                    "A parameter must be a bare word, e.g. (lambda (q) …)."
                )
            if parse_fraction(param) is not None:
                raise CommandError(f"{param!r} is a number, not a name.")
            if params.count(param) > 1:
                raise CommandError(f"{param!r} is named twice in one lambda.")
        return Lambda(list(params), list(args[1:]), list(self._scope))

    def _apply(self, callee, args, named: str):
        """Call a function (or a one-argument form) on arguments already read.

        Args:
            callee: A :class:`Lambda`, or the name of a built-in form.
            args: The arguments, which may be values or raw s-expressions.
            named: What to call the callee in a message.

        Returns:
            The body's last value.
        """
        if isinstance(callee, str) and callee.lower() in self._forms:
            # (map hide …) — any one-argument form can be mapped too.
            return self._forms[callee.lower()](list(args))
        if isinstance(callee, Projectivity):
            if len(args) != 1:
                raise CommandError(
                    f"{callee.name or named} takes one point — one on "
                    f"{self._line_name(callee.source())} or on "
                    f"{self._line_name(callee.target())}, to carry across to "
                    "the other."
                )
            return self._carry(callee, args[0])
        if not isinstance(callee, Lambda):
            raise CommandError(
                f"{named} isn't a function, so it can't be called — it is "
                f"{self._describe(callee)}."
            )
        if len(args) != len(callee.params):
            wanted = " ".join(callee.params) or "nothing"
            raise CommandError(
                f"{callee.name or named} takes {len(callee.params)} "
                f"argument(s) ({wanted}), but got {len(args)}."
            )
        if self._depth >= self.CALL_LIMIT:
            raise CommandError(
                f"Calls are nested more than {self.CALL_LIMIT} deep — a "
                "function is probably calling itself without end."
            )
        frame = {
            param: self._value(argument)
            for param, argument in zip(callee.params, args)
        }
        saved = self._scope
        # The scope it was written in, not the one calling it.
        self._scope = list(callee.scope) + [frame]
        self._depth += 1
        try:
            value = None
            for form in callee.body:
                value = self._value(form)
            return value
        finally:
            self._depth -= 1
            self._scope = saved

    def _form_map(self, args) -> list:
        """``(map <function> <list>)`` — call it on each element in turn.

        The lispy way to do a thing once per element, where the thing depends
        on the element. The function may be a lambda, the name of one, or the
        name of a form taking a single argument::

            (map (lambda (q) (add-line (list q) (points-off L1 tri)))
                 (points-on L1))
            (map hide (points-on L1))

        Results are gathered into one **flat** list, as lists are everywhere
        else in the language, so a function drawing several lines per element
        still gives back a list of lines.

        Returns:
            What the calls gave, flattened.
        """
        if len(args) != 2:
            raise CommandError(
                "Usage: (map <function> <list>)\n"
                "  e.g. (map (lambda (q) (add-line (list q) tri)) (points-on L1))\n"
                "  The function takes one argument: each element in turn."
            )
        callee = self._value(args[0])
        items = self._as_list(args[1])
        if not items:
            raise CommandError("That list is empty, so there is nothing to map.")
        gathered = []
        for item in items:
            value = self._apply(callee, [item], self._describe(callee))
            for result in value if isinstance(value, list) else [value]:
                if result is not None:
                    gathered.append(result)
        if gathered and all(isinstance(item, str) for item in gathered):
            # A form like (hide …) answers with a message, not an element.
            return "\n".join(gathered)
        return gathered

    def _form_pairs(self, args) -> list:
        """``(pairs phi <points>)`` — each one beside what the function gives it.

        :meth:`_form_map` keeps the answers and drops the questions, which is
        what you want when the answers are the drawing. A correspondence is
        the other case: the whole content of a projectivity is *which* point
        goes to which, and reading that off two separate lists is work the
        console should be doing::

            (define r (points-on L1))
            (pairs phi r)
            ((P2 P5) (P3 P6) (P4 P7))

        Pairs are values, not lists of two, so the result is as flat as every
        other list here (see :class:`Pair`). Each pair reads as its two
        elements where elements are wanted, which is what lets the joins be
        drawn without a form that knows about pairs::

            (map join (pairs phi r))   the join of each point to its image

        The function is called once per element, left to right, so anything
        it draws is drawn in that order and the pairs come back in it too.

        Args:
            args: The function, and the list to call it on.

        Returns:
            One :class:`Pair` per element.
        """
        if len(args) != 2:
            raise CommandError(_PAIRS_USAGE)
        callee = self._value(args[0])
        if isinstance(callee, list):
            raise CommandError(
                "(pairs …) takes a function, not a list — it is (map …) "
                "keeping each question beside its answer.\n" + _PAIRS_USAGE
            )
        items = self._as_list(args[1])
        if not items:
            raise CommandError(
                "That list is empty, so there is nothing to pair."
            )
        named = self._describe(callee)
        gathered = []
        for item in items:
            answer = self._apply(callee, [item], named)
            if isinstance(answer, list):
                raise CommandError(
                    f"{named} gave {_count(len(answer), 'thing')} for "
                    f"{self._describe(item)}, and a pair holds one. Use "
                    "(map …) where a call answers with several."
                )
            if answer is None:
                raise CommandError(
                    f"{named} gave nothing for {self._describe(item)}, so "
                    "there is no pair to make."
                )
            gathered.append(Pair(item, answer))
        return gathered

    def _form_ls(self, args) -> str:
        show_points = show_lines = True
        if args:
            show_points = show_lines = False
            for arg in args:
                key = str(arg).lower().lstrip("-")
                if key in ("points", "point", "p"):
                    show_points = True
                elif key in ("lines", "line", "l"):
                    show_lines = True
                else:
                    raise CommandError(
                        f"Unknown qualifier: {arg!r}. Use -points or -lines."
                    )
        blocks = []
        if show_points:
            blocks.append(self._list_points())
        if show_lines:
            blocks.append(self._list_lines())
        return "\n".join(blocks)

    # -- Rendering ---------------------------------------------------------

    def _render(self, value) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            inner = " ".join(self._element_name(item) for item in value)
            return f"({inner})"
        if isinstance(value, str):
            return value
        if isinstance(value, Lambda):
            return value.described()
        if isinstance(value, Projectivity):
            return value.described(self._element_name)
        if isinstance(value, Segment):
            return value.described(self._element_name)
        if isinstance(value, Pair):
            return value.described(self._element_name)
        if isinstance(value, float):
            return _number_text(value)
        if isinstance(value, PointItem):
            return f"{self._point_name(value)}  {self._describe_point(value)}"
        if isinstance(value, LineItem):
            return f"{self._line_name(value)}  {self._describe_line(value)}"
        return str(value)

    def _element_name(self, item) -> str:
        """``P1``/``L1`` for an element, or the rendering of anything else."""
        if isinstance(item, PointItem):
            return self._point_name(item)
        if isinstance(item, float):
            return _number_text(item)
        if isinstance(item, LineItem):
            return self._line_name(item)
        if isinstance(item, Lambda):
            return item.name or item.described()
        if isinstance(item, Projectivity):
            return item.name or item.described(self._element_name)
        if isinstance(item, Segment):
            return item.name or item.described(self._element_name)
        if isinstance(item, Pair):
            return item.described(self._element_name)
        return str(item)

    def _point_name(self, point) -> str:
        points = self._points()
        return f"P{points.index(point) + 1}" if point in points else "P?"

    def _line_name(self, line) -> str:
        lines = self._lines()
        return f"L{lines.index(line) + 1}" if line in lines else "L?"

    def _describe_point(self, point) -> str:
        c = point.center()
        label = f'  "{point.label_text()}"' if point.label_text() else ""
        if point.is_meet():
            names = ", ".join(
                sorted(self._line_name(ln) for ln in point.meeting_lines())
            )
            tag = f"  [meet of {names}]"
        elif point.is_at_infinity():
            names = ", ".join(
                sorted(self._line_name(ln) for ln in point.infinity_lines())
            )
            tag = f"  [at infinity of {names}]"
        elif point.has_anchor():
            tag = "  [on-line]"
        else:
            tag = ""
        if not point.is_shown():
            tag += "  [hidden]"
        return f"({c.x():.1f}, {c.y():.1f}){label}{tag}"

    def _list_points(self) -> str:
        points = self._points()
        rows = [f"Points ({len(points)}):"]
        for i, point in enumerate(points, 1):
            rows.append(f"  P{i}  {self._describe_point(point)}")
        if not points:
            rows.append("  (none)")
        return "\n".join(rows)

    def _list_lines(self) -> str:
        items = self._lines()
        rows = [f"Lines ({len(items)}):"]
        for i, line in enumerate(items, 1):
            rows.append(f"  L{i}  {self._describe_line(line)}")
        if not items:
            rows.append("  (none)")
        return "\n".join(rows)

    def _describe_line(self, ln: LineItem) -> str:
        seg = ln.scene_line()
        p1, p2 = seg.p1(), seg.p2()
        base = f"({p1.x():.1f}, {p1.y():.1f})->({p2.x():.1f}, {p2.y():.1f})"
        ends = ln.segment_ends()
        if ends is not None:
            between = " to ".join(self._point_name(end) for end in ends)
            extent = f"segment[{between}]"
        elif ln.has_visible_range():
            extent = f"range[-{ln._range_neg:.0f}, +{ln._range_pos:.0f}]"
        else:
            extent = "infinite"
        parts = [base, extent]
        if ln.is_orientation_locked():
            parts.append("locked")
        if ln.has_pivot():
            parts.append("pivot")
        if ln.label_text():
            parts.append(f'"{ln.label_text()}"')
        return "  ".join(parts)


#: Shown whenever (segment ...) is called with arguments it can't read.
_SEGMENT_USAGE = (
    "Usage: (segment <line> <point> <point>)  draw only the part between\n"
    "   or: (segment <line> -full)            draw the whole line again\n"
    "  e.g. (segment L1 P2 P3), or (segment L1 (meets L1 (list L2 L3)))"
)

#: Shown whenever (pairs ...) can't read its arguments.
_PAIRS_USAGE = (
    "Usage: (pairs <function> <list>)  each element beside what the\n"
    "                                  function gives for it\n"
    "  e.g. (pairs phi (points-on L1)) - the correspondence, read off"
)

#: Shown whenever (segment-on ...) can't read its arguments. It names the
#: drawing form too, since the two differ by that one word.
_SEGMENT_ON_USAGE = (
    "Usage: (segment-on <line> <point> <point>)  the part between them,\n"
    "                                            as a value\n"
    "  e.g. (define s (segment-on L1 P1 P2)), then (add-range s 10)\n"
    "  To draw only that part, (segment <line> <point> <point>)."
)

#: Shown whenever (points-between ...) can't read its arguments.
_POINTS_BETWEEN_USAGE = (
    "Usage: (points-between <line> <point> <point>)  the points of the\n"
    "                                                line between those two\n"
    "   or: (points-between <segment>)               a segment already named\n"
    "  e.g. (points-between L1 P1 P2) - the range on it, read off\n"
    "  For every point on the line, ends included, (points-on <line>)."
)

#: Shown whenever (add-range ...) can't read its arguments.
_ADD_RANGE_USAGE = (
    "Usage: (add-range <segment> <count>)  count points evenly spaced\n"
    "                                      between the segment's ends\n"
    "  e.g. (add-range (segment-on L1 P1 P2) 10)\n"
    "  A line already drawn as a segment counts as one: (add-range L1 10)."
)

#: Shown whenever (label ...) is called with arguments it can't read.
_LABEL_USAGE = (
    "Usage: (label <element> <text>)   name a point or line\n"
    "   or: (label -auto)              label points A, B, C… and lines a, b, c…\n"
    "   or: (label -clear)             remove every label\n"
    '  e.g. (label P1 A) or (label L1 "the horizon")'
)


def _count(n: int, noun: str) -> str:
    """``3 points`` / ``1 point`` / ``no points``."""
    if n == 0:
        return f"no {noun}s"
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


#: Shown when (format …) can't read its arguments.
_FORMAT_USAGE = (
    "Usage: (format <element> <size> [<colour>] [<style or glow>])\n"
    '  e.g. (format L14 0.5 #d3d3d3 "dashed")   one line\n'
    "   or: (format (points) 3 red 9)            every point\n"
    "  size:   a line's thickness or a point's radius, in screen pixels\n"
    "  colour: a hex code like #d3d3d3, or a name like grey\n"
    "  last:   a dash style for lines - solid, dashed, dotted, dash-dot,\n"
    "          dash-dot-dot - or a glow radius for points\n"
    "  A list works wherever one element does.\n"
    "   or: (format <element> -default)          back to the plain look,\n"
    "                                            and back under the style"
)

_CANVAS_USAGE = (
    "Usage: (canvas <property> <value>)   set a property of the canvas\n"
    "   or: (canvas <property>)           report one\n"
    "   or: (canvas)                      list them all\n"
    "  auto-intersect  true/false — whether a point is kept wherever\n"
    "                  lines cross; false marks only the ones you ask for\n"
    "  fuse-crossings  true/false — whether crossings near each other are\n"
    "                  the one point; false keeps them apart unless the\n"
    "                  lines actually concur"
)

_STYLE_USAGE = (
    'Usage: (style "<script>")   take the canvas\'s look from a script of\n'
    "                            (format …) commands; a path, or the name\n"
    "                            of one in your scripts folder\n"
    "   or: (style)              say which style is attached\n"
    "   or: (style -reapply)     run it again now\n"
    "   or: (style -none)        stop taking a default look from it"
)


def _distance_to_line(point: PointItem, line: LineItem) -> float:
    """How far a point sits from a line, in scene pixels.

    Measured against the line's whole extent, not the drawn part: the
    question is whether the point is *on* the line, which does not depend on
    how much of it is shown.

    Args:
        point: The point to measure.
        line: The line to measure to.

    Returns:
        The perpendicular distance, or 0.0 for a line too short to have a
        direction — which has no distance to speak of.
    """
    extent = line.unbounded_line()
    dx = extent.x2() - extent.x1()
    dy = extent.y2() - extent.y1()
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        return 0.0
    here = point.center()
    across = dx * (extent.y1() - here.y()) - (extent.x1() - here.x()) * dy
    return abs(across) / length


def _on_canvas(item) -> bool:
    """Whether an element is still a live item in a scene.

    ``isValid`` first: once Qt has destroyed the C++ object, touching the
    wrapper at all is an error (or worse).
    """
    return (
        item is not None
        and shiboken6.isValid(item)
        and item.scene() is not None
    )


def _match_by_label(items, name: str):
    for item in items:
        if item.label_text() == name:
            return item
    lowered = name.lower()
    for item in items:
        if item.label_text().lower() == lowered:
            return item
    return None


def _number_text(value: float) -> str:
    """A number as it was written, not as a binary float reads.

    ``2/10`` stepped by tenths lands on 0.30000000000000004; the console
    should say 0.3, which is the number that was meant.

    Args:
        value: The number.

    Returns:
        Its text.
    """
    return f"{value:g}"


def _is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def _match_by_id(items, name: str, prefix: str):
    if name[:1].lower() != prefix or not name[1:].isdigit():
        return None
    index = int(name[1:])
    return items[index - 1] if 1 <= index <= len(items) else None
