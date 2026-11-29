"""A plain-text editor with numbered lines, for the Scripts panel.

A script is read as much as it is written — to find the step that drew a
line, or the round a net went wrong in — and talking about "line 12" needs
line 12 to be visible. The numbers sit in a gutter to the left, deliberately
**small and grey**: they are there to be referred to, not read.

The parentheses are **coloured by depth**, and the pair the cursor is on is
drawn with a band behind it. A form is nested, often several deep, and the
question a reader keeps asking is which bracket closes which — a question
the shape of the text cannot answer on its own. Colour answers it at a
glance; the band answers it exactly.
"""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPaintEvent,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

#: Reported in place of a depth for a ``)`` that closes nothing. Not a depth
#: of -1: there is no such depth, which is the point.
STRAY = -1


def scan_parens(
    text: str, depth: int = 0, in_string: bool = False
) -> tuple[list, int, bool]:
    """Walk text, reporting every parenthesis and the depth it sits at.

    The reader's own rules, kept deliberately in step with
    :func:`prism.sexpr.tokenize`: a ``;`` begins a remark that runs to the
    end of the line, and a ``;`` or a parenthesis inside "quoted text" is
    ordinary text. A parenthesis the reader would not see is not reported
    here either, so nothing is coloured that does not nest.

    Args:
        text: What to walk. One line of a script, or the whole of one.
        depth: The depth the text starts at, for a line that continues a
            form begun on an earlier one.
        in_string: Whether a quote is still open from an earlier line.
            Quoted text may span lines — the reader looks for the closing
            quote without caring where it is — so this has to be carried.

    Returns:
        An ``(events, depth, in_string)`` tuple. Each event is
            ``(index, char, depth)``: the index into *text*, the character,
            and the depth of the **form** it belongs to, so an opener and
            the closer that answers it carry the same number; a ``)`` that
            closes nothing carries :data:`STRAY`. The other two are the
            state the text leaves behind, to be passed to the next line.
    """
    events = []
    index = 0
    while index < len(text):
        char = text[index]
        if in_string:
            if char == '"':
                in_string = False
            index += 1
        elif char == '"':
            in_string = True
            index += 1
        elif char == ";":
            newline = text.find("\n", index)
            if newline == -1:
                break  # the remark runs to the end of what we were given
            index = newline + 1
        elif char == "(":
            events.append((index, char, depth))
            depth += 1
            index += 1
        elif char == ")":
            if depth == 0:
                events.append((index, char, STRAY))
            else:
                depth -= 1
                events.append((index, char, depth))
            index += 1
        else:
            index += 1
    return events, depth, in_string


def paren_at(events: list, position: int) -> int | None:
    """Which parenthesis a cursor at *position* is at, or None.

    The one **before** the cursor first, then the one under it: after typing
    a ``)`` the cursor sits just past it, and that is the moment the answer
    is wanted.

    Args:
        events: The events from :func:`scan_parens`.
        position: Where the cursor is, as an index into the same text.

    Returns:
        The index of that parenthesis, or None. Only the ones in *events*
            count, so a parenthesis inside a remark or inside quoted text
            is passed over rather than paired with something in the code.
    """
    places = {index for index, _char, _depth in events}
    for candidate in (position - 1, position):
        if candidate in places:
            return candidate
    return None


def paren_pairs(events: list) -> dict:
    """Which parenthesis answers which, by index.

    Args:
        events: The events from :func:`scan_parens`.

    Returns:
        Each parenthesis's index mapped to its partner's, **both ways
            round**, so a lookup works from either end of a form. A
            parenthesis with no partner — a stray ``)``, or a ``(`` the
            script never closes — is simply absent, which is what tells the
            editor to mark it rather than pair it.
    """
    pairs = {}
    waiting = []
    for index, char, _depth in events:
        if char == "(":
            waiting.append(index)
        elif waiting:
            opener = waiting.pop()
            pairs[opener] = index
            pairs[index] = opener
    return pairs


def _packed(depth: int, in_string: bool) -> int:
    """Depth and an open quote as the one integer Qt keeps per block."""
    return (depth << 1) | int(in_string)


def _unpacked(state: int) -> tuple:
    """The other way. A state Qt has never set reads back as -1."""
    if state < 0:
        return 0, False
    return state >> 1, bool(state & 1)


class _LineNumbers(QWidget):
    """The gutter. The editor owns the drawing; this is where it happens.

    A plain child widget rather than part of the editor's viewport, so it
    doesn't scroll horizontally with the text.
    """

    def __init__(self, editor):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.paint_line_numbers(self, event)


class RainbowParens(QSyntaxHighlighter):
    """Colours each parenthesis by how deeply it is nested.

    Depth is carried from line to line in the block **state**, which is also
    what makes the colours keep up as you type: Qt rehighlights the
    following blocks whenever a block's state changes, and opening a form
    changes it.

    The colours cycle, so depth 5 looks like depth 0 again. A form nested
    that deep is rare in a script, and the pair under the cursor is marked
    exactly in any case — colour is for the glance, not for the proof.
    """

    #: Five hues, dark enough to read on the editor's white and ordered so
    #: that no two neighbouring depths are near-neighbours in hue. No red:
    #: red means a parenthesis that closes nothing.
    DEPTH_COLORS = (
        "#1b6ac9",  # blue
        "#a85b00",  # amber
        "#7b3fb5",  # violet
        "#0f7b6c",  # teal
        "#9b2f6f",  # plum
    )
    #: A ``)`` that closes nothing. The script will not run, and the editor
    #: is the place to find that out — so it is marked where it stands
    #: rather than waiting for the console to complain.
    STRAY_COLOR = "#c0392b"
    STRAY_BACKGROUND = "#fbe3e3"

    def __init__(self, document):
        super().__init__(document)
        self._depths = []
        for color in self.DEPTH_COLORS:
            depth = QTextCharFormat()
            depth.setForeground(QColor(color))
            self._depths.append(depth)
        self._stray = QTextCharFormat()
        self._stray.setForeground(QColor(self.STRAY_COLOR))
        self._stray.setBackground(QColor(self.STRAY_BACKGROUND))

    def format_for(self, depth: int) -> QTextCharFormat:
        """The face a parenthesis at this depth is drawn in."""
        if depth == STRAY:
            return self._stray
        return self._depths[depth % len(self._depths)]

    def highlightBlock(self, text: str) -> None:
        depth, in_string = _unpacked(self.previousBlockState())
        events, depth, in_string = scan_parens(text, depth, in_string)
        for index, _char, at in events:
            self.setFormat(index, 1, self.format_for(at))
        self.setCurrentBlockState(_packed(depth, in_string))


class ScriptEditor(QPlainTextEdit):
    """A QPlainTextEdit with a line-number gutter and coloured parentheses."""

    #: How much smaller than the text the numbers are drawn.
    NUMBER_SCALE = 0.75
    #: Never shrink past this, or they stop being legible at all.
    NUMBER_MIN_PT = 7.0
    NUMBER_COLOR = "#a0a0a0"
    #: The line the cursor is on, which is also drawn bold. Bold alone is
    #: too quiet a signal at this size.
    CURRENT_NUMBER_COLOR = "#555555"
    GUTTER_COLOR = "#f4f4f4"
    #: Space either side of the digits.
    GUTTER_PAD_PX = 6

    #: Behind the parenthesis at the cursor and the one that answers it. A
    #: **background**, so the depth colour still shows through — and only a
    #: background: changing the weight would be the one thing that could
    #: shift the text under the caret as it moves.
    MATCH_BACKGROUND = "#cbd5e1"
    #: Behind a parenthesis at the cursor with nothing to answer it.
    LONE_BACKGROUND = "#f6c7c7"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._numbers = _LineNumbers(self)
        self._parens = RainbowParens(self.document())
        self.blockCountChanged.connect(self._fit_gutter)
        self.updateRequest.connect(self._gutter_follows)
        # The line that stops being current needs repainting as much as the
        # one that becomes it, so repaint the lot — it is a narrow strip.
        self.cursorPositionChanged.connect(self._numbers.update)
        self.cursorPositionChanged.connect(self.mark_matching_paren)
        # Typing moves the cursor, so the signal above covers most edits —
        # but not a script arriving whole, or an undo that puts the cursor
        # back where it already was, and a stale band is worse than none.
        self.textChanged.connect(self.mark_matching_paren)
        #: What the band was last drawn for: the document's revision and the
        #: cursor's place. Both signals above fire for one keystroke, and
        #: the second has nothing to add.
        self._banded_for = None
        self._fit_gutter()

    # -- Geometry ----------------------------------------------------------

    def number_font(self) -> QFont:
        """The text's font, shrunk — small enough to recede, still readable."""
        font = QFont(self.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(
                max(self.NUMBER_MIN_PT, font.pointSizeF() * self.NUMBER_SCALE)
            )
        else:
            font.setPixelSize(
                max(8, int(font.pixelSize() * self.NUMBER_SCALE))
            )
        return font

    def current_number_font(self) -> QFont:
        """The font for the line the cursor is on: the same, in bold."""
        font = self.number_font()
        font.setBold(True)
        return font

    def line_number_width(self) -> int:
        """How wide the gutter must be for the longest number in the script.

        Measured with the **bold** font, since that is the wider of the two:
        the gutter must not jostle as the cursor moves from line to line.
        """
        digits = max(2, len(str(max(1, self.blockCount()))))
        advance = QFontMetrics(self.current_number_font()).horizontalAdvance("9")
        return advance * digits + 2 * self.GUTTER_PAD_PX

    def _fit_gutter(self, *_) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _gutter_follows(self, rect, dy: int) -> None:
        """Keep the gutter in step with the text as it scrolls or changes."""
        if dy:
            self._numbers.scroll(0, dy)
        else:
            self._numbers.update(
                0, rect.y(), self._numbers.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self._fit_gutter()

    def setFont(self, font) -> None:
        super().setFont(font)
        # The panel sets the font after construction, and the gutter is
        # measured from it.
        if getattr(self, "_numbers", None) is not None:
            self._fit_gutter()
            self._numbers.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        area = self.contentsRect()
        self._numbers.setGeometry(
            QRect(area.left(), area.top(), self.line_number_width(), area.height())
        )

    # -- The pair at the cursor --------------------------------------------

    def paren_at_cursor(self) -> int | None:
        """Where the parenthesis the cursor is at stands, or None."""
        events, _, _ = scan_parens(self.toPlainText())
        return paren_at(events, self.textCursor().position())

    def mark_matching_paren(self) -> None:
        """Band the parenthesis at the cursor and the one that answers it.

        One whole-document scan each time the cursor moves or the text
        changes, which a script's few hundred lines will not notice — and
        the alternative, an index of the pairs kept as the text changes,
        would have to be right about every edit to be worth anything.
        """
        position = self.textCursor().position()
        asked = (self.document().revision(), position)
        if asked == self._banded_for:
            return
        self._banded_for = asked
        events, _, _ = scan_parens(self.toPlainText())
        here = paren_at(events, position)
        if here is None:
            self.setExtraSelections([])
            return
        partner = paren_pairs(events).get(here)
        if partner is None:
            self._band([here], self.LONE_BACKGROUND)
        else:
            self._band([here, partner], self.MATCH_BACKGROUND)

    def _band(self, places, color: str) -> None:
        """Draw one character wide at each place, in the given background."""
        shade = QTextCharFormat()
        shade.setBackground(QColor(color))
        selections = []
        for place in places:
            cursor = QTextCursor(self.document())
            cursor.setPosition(place)
            cursor.setPosition(place + 1, QTextCursor.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = shade
            selections.append(selection)
        self.setExtraSelections(selections)

    # -- Drawing -----------------------------------------------------------

    def paint_line_numbers(self, gutter: QWidget, event: QPaintEvent) -> None:
        """Draw the numbers of the blocks currently in view.

        Args:
            gutter: The widget being painted.
            event: Its paint event, whose rect bounds the work.
        """
        painter = QPainter(gutter)
        painter.fillRect(event.rect(), QColor(self.GUTTER_COLOR))
        plain = self.number_font()
        emphasised = self.current_number_font()
        quiet = QColor(self.NUMBER_COLOR)
        loud = QColor(self.CURRENT_NUMBER_COLOR)
        current = self.textCursor().blockNumber()

        block = self.firstVisibleBlock()
        number = block.blockNumber()
        offset = self.contentOffset()
        top = self.blockBoundingGeometry(block).translated(offset).top()
        width = gutter.width() - self.GUTTER_PAD_PX
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                here = number == current
                painter.setFont(emphasised if here else plain)
                painter.setPen(loud if here else quiet)
                painter.drawText(
                    0,
                    int(top),
                    width,
                    int(height),
                    Qt.AlignRight | Qt.AlignVCenter,
                    str(number + 1),
                )
            block = block.next()
            top += height
            number += 1
