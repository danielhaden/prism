"""A tiny S-expression reader for the console.

Commands are written as parenthesised forms, e.g.::

    (add horizon 1/3)
    (add-line 260 (point L1 2/3))

Parsing yields nested lists of string atoms; the interpreter gives them
meaning. Several forms may appear in one line, which is what makes scripting
possible.

``;`` begins a remark that runs to the end of the line, as in lisp — inside a
form as well as around one. A ``;`` inside "quoted text" is ordinary text.
"""


class SexprError(Exception):
    """Raised when the text isn't well-formed."""


#: Reported in place of a depth for a ``)`` that closes nothing. Not a depth
#: of -1: there is no such depth, which is the point.
STRAY = -1


def tokenize(text: str) -> list:
    """Split text into parens, bare atoms, and "quoted atoms"."""
    tokens = []
    i = 0
    while i < len(text):
        char = text[i]
        if char in "()":
            tokens.append(char)
            i += 1
        elif char.isspace():
            i += 1
        elif char == ";":  # a remark, to the end of the line
            newline = text.find("\n", i)
            i = len(text) if newline == -1 else newline + 1
        elif char == '"':
            end = text.find('"', i + 1)
            if end == -1:
                raise SexprError("unterminated quoted text")
            tokens.append(text[i + 1 : end])
            i = end + 1
        else:
            start = i
            # ";" ends an atom as well as starting a remark, as in lisp, so
            # (rm P1;why) reads as (rm P1) rather than an atom "P1;why".
            while (
                i < len(text)
                and not text[i].isspace()
                and text[i] not in "();"
            ):
                i += 1
            tokens.append(text[start:i])
    return tokens


def scan_parens(
    text: str, depth: int = 0, in_string: bool = False
) -> tuple[list, int, bool]:
    """Walk text, reporting every parenthesis and the depth it sits at.

    :func:`tokenize`'s rules, read without building tokens: a ``;`` begins a
    remark that runs to the end of the line, and a ``;`` or a parenthesis
    inside "quoted text" is ordinary text. A parenthesis the reader would
    not see is not reported here either.

    It lives beside the reader rather than in the editor that colours
    brackets, because the console needs it too — a form is finished when the
    parentheses balance, and a script's lines have to be gathered into forms
    before they can be run.

    Args:
        text: What to walk. One line, or a whole script.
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


def split_commands(text: str) -> list:
    """Gather a script's lines into the commands they make up.

    A line is a command, as a script's lines have always been — except that
    a form still open at the end of a line takes in the lines that finish
    it. Forms nest and a nested one can be long, so a script is written
    across lines::

        (define phi (projectivity (perspectivity C l m)
                                  (perspectivity A m n)))

    which is one command, not two halves of nothing.

    Blank lines and whole-line remarks between commands are dropped; inside
    an unfinished form they are kept, since they are part of its text.

    Args:
        text: The script.

    Returns:
        The commands, in order, each stripped of surrounding blank space.
            A form left unclosed at the end of the script is returned as it
            stands, for the reader to complain about — the complaint names
            what is wrong, and silence would not.
    """
    commands = []
    pending = []
    depth = 0
    in_string = False
    for raw in text.splitlines():
        if not pending:
            bare = raw.strip()
            if not bare or bare.startswith(";"):
                continue
        pending.append(raw)
        _events, depth, in_string = scan_parens(raw, depth, in_string)
        if depth <= 0 and not in_string:
            command = "\n".join(pending).strip()
            if command:
                commands.append(command)
            pending = []
            # A stray ``)`` leaves the count below zero; it is this line's
            # mistake, not the next line's, so the count starts again.
            depth = 0
    if pending:
        commands.append("\n".join(pending).strip())
    return commands


def parse(text: str) -> list:
    """Parse text into a list of top-level expressions."""
    tokens = tokenize(text)
    expressions = []
    position = 0
    while position < len(tokens):
        expression, position = _parse_one(tokens, position)
        expressions.append(expression)
    return expressions


def _parse_one(tokens: list, position: int):
    token = tokens[position]
    if token == ")":
        raise SexprError("unexpected ')'")
    if token != "(":
        return token, position + 1

    position += 1
    items = []
    while True:
        if position >= len(tokens):
            raise SexprError("missing ')'")
        if tokens[position] == ")":
            return items, position + 1
        item, position = _parse_one(tokens, position)
        items.append(item)
