"""Projective geometry over floats, with no canvas anywhere in it.

A point is three numbers, a line is three numbers, and the join of two points
is the same arithmetic as the meet of two lines. That is nearly the whole
module: duality is not an analogy here but one function called twice.

Nothing in this file imports Qt, and nothing in it knows about zoom, pixels,
selection or colour. The rule that keeps it that way is **if zooming changes
it, it is not geometry**: a screen tolerance like ``SNAP_PX`` measures
something that moves when the view moves, so it stays in the canvas, while
the tolerances here measure distances and angles in the figure's own
coordinates, which do not.

Points at infinity are not a special case. An ideal point is one whose weight
is zero, it arrives as the meet of two parallels like any other point, and it
needs no separate machinery — which is why the canvas' ``InfinityAnchor``,
its frozen direction and ``settle_ideal_points()`` have no counterpart here.

Representatives, and why there is no ``==``
-------------------------------------------

``(1, 2, 1)`` and ``(2, 4, 2)`` are the same point written twice, so the
equality Python would hand over for free is wrong — and wrong in the direction
that never raises. It answers *False* for two spellings of one place, and it
would answer that inside ``if p in seen`` without anyone noticing. Both
:class:`Point` and :class:`Line` therefore refuse ``==`` and refuse to be
hashed. Ask :func:`same_point` or :func:`distance` and compare against a
tolerance you chose, or compare the figure nodes that own the coordinates:
identity lives on the node, never on the triple.

Scale, and which tolerances may be constants
--------------------------------------------

A derived triple is rescaled so its largest component is 1, because the
alternative overflows. Iterating a projectivity built from two
perspectivities grows the coordinates by about 5e4 a step and reaches ``inf``
by step 60; rescaled, the same 40-step chain tracks exact rational arithmetic
to 3e-14.

Rescaling also settles which tolerances may live here as constants. An angle
is the same angle wherever the figure sits, so :data:`PARALLEL_EPS` is a
constant. A distance in coordinate units is comparable with other distances
in coordinate units, so :data:`CONCURRENT_EPS` is a constant. But the obvious
single test for *are these the same line* — the sine between the two
coefficient triples — mixes the lines' directions with their offsets, and an
offset carries the figure's units: measured, it moves through six orders of
magnitude when one unchanged configuration is translated from the origin to a
megapixel out. A constant threshold on it would mean one thing near the origin
and another far from it, which is exactly the mistake that made crossings fuse
by zoom level. So there is no constant for it, and no single test either —
:func:`same_line` compares the angle as an angle and the offset as a distance.

Degeneracy needs no tolerance at all. Proportional float triples cancel to
exactly ``(0, 0, 0)``, by every route one node can be named twice, so
:func:`join` and :func:`meet` refuse on an exact zero and leave *nearly* the
same line to the caller — the only layer that knows the figure's scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = [
    "CONCURRENT_EPS",
    "IDEAL_LINE",
    "PARALLEL_EPS",
    "Degenerate",
    "Line",
    "Point",
    "collinear",
    "collinearity",
    "concurrence",
    "concurrent",
    "direction_of",
    "distance",
    "is_ideal",
    "join",
    "meet",
    "on_line",
    "parallel",
    "parallelism",
    "place",
    "rescaled",
    "same_line",
    "same_point",
    "separation",
]


#: How far apart two places may be and still be one place, in the figure's own
#: coordinate units. Concurrence computes to about 1e-12 here — measured across
#: cevians through a shared point, the diagonal triangle of a complete
#: quadrangle and a pencil of twelve — while the nearest genuinely distinct
#: crossings in those same figures were 25 apart. A millionth of a unit is a
#: million times the one and a twenty-five-millionth of the other.
#:
#: The canvas holds the same number as ``CanvasScene.CONCURRENT_EPS``, for the
#: same reason; the two become one when the model starts answering crossings.
CONCURRENT_EPS = 1e-6

#: How nearly two lines must run the same way to share a point at infinity, as
#: the sine of the angle between them — about two ten-thousandths of a degree.
#: A pure angle, so it means the same thing wherever the figure sits: measured,
#: it does not budge as one configuration is translated a megapixel. Lines that
#: merely *look* parallel do meet, somewhere far off, and saying otherwise
#: would hide a real crossing behind a convenience.
#:
#: The same number and the same reasoning as ``LineItem.PARALLEL_EPS``.
PARALLEL_EPS = 1e-6


class Degenerate(ValueError):
    """Raised when a join or a meet has no answer.

    The join of a point with itself, or the meet of a line with itself: one
    node named twice, which is a fault in the construction rather than a
    position that merely happens to be missing. Two *representatives* of one
    point count as the same point, so ``join(Point(3, 4), Point(6, 8, 2))``
    raises this too.
    """


class _Hom:
    """What a :class:`Point` and a :class:`Line` both refuse.

    Three numbers standing for one projective thing are a *representative*,
    not a value: scaling them all by anything but zero leaves the same point
    or line. So the comparisons Python would supply are withheld rather than
    given a meaning they cannot carry. See the module docstring.
    """

    __slots__ = ()

    #: Unhashable on purpose: a representative is not a key. Identity belongs
    #: to the figure node that owns the coordinates, not to the coordinates.
    __hash__ = None

    def __eq__(self, other: object) -> bool:
        """Always raises.

        Args:
            other: Unused.

        Raises:
            TypeError: Always, naming :func:`same_point` or :func:`same_line`.
        """
        kind = type(self).__name__
        same = "same_point" if kind == "Point" else "same_line"
        raise TypeError(
            f"{kind} has no ==: (1, 2, 1) and (2, 4, 2) are the same point "
            f"written twice, so == would answer False for one place. Ask "
            f"{same}(…) with a tolerance, or compare the nodes that own these "
            f"coordinates."
        )


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Point(_Hom):
    """A point of the projective plane, in homogeneous coordinates.

    ``w`` is the weight. An ordinary point is ``(x, y, 1)`` — or any multiple
    of it — and its place in the plane is ``(x / w, y / w)``. A point with
    ``w == 0`` is an **ideal** point: a direction, where a family of parallels
    meets. Nothing here treats it specially beyond that zero.
    """

    x: float
    y: float
    w: float = 1.0

    def _triple(self) -> tuple:
        """The three coordinates, for the arithmetic that is shared with lines."""
        return (self.x, self.y, self.w)

    def __repr__(self) -> str:
        """The coordinates, and where they put the point.

        Returns:
            str: ``Point(3, 4)`` for a point already at weight one,
                ``Point(1, 1, ideal)`` for a direction, and otherwise the
                representative followed by the place it stands for.
        """
        if self.w == 0.0:
            return f"Point({self.x:g}, {self.y:g}, ideal)"
        if self.w == 1.0:
            return f"Point({self.x:g}, {self.y:g})"
        return (
            f"Point({self.x:g}, {self.y:g}, {self.w:g}) at "
            f"({self.x / self.w:g}, {self.y / self.w:g})"
        )


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Line(_Hom):
    """A line of the projective plane, in homogeneous coefficients.

    The line is the points with ``a·x + b·y + c·w == 0``. ``(a, b)`` is its
    normal, so it runs in the direction ``(b, -a)``; ``c`` is its offset, and
    the only one of the three that carries the figure's units — which is why
    an angle between lines is scale-free and a comparison of whole triples is
    not. ``Line(0, 0, 1)`` is the ideal line, on which every ideal point lies.
    """

    a: float
    b: float
    c: float

    def _triple(self) -> tuple:
        """The three coefficients, for the arithmetic that is shared with points."""
        return (self.a, self.b, self.c)

    def __repr__(self) -> str:
        """The coefficients.

        Returns:
            str: ``Line(1, -1, 0)``, or ``Line(ideal)`` for the ideal line.
        """
        if self.a == 0.0 and self.b == 0.0:
            return "Line(ideal)"
        return f"Line({self.a:g}, {self.b:g}, {self.c:g})"


#: The line every ideal point lies on, and no ordinary point does. It is an
#: ordinary line of the projective plane; only the drawing singles it out.
IDEAL_LINE = Line(0.0, 0.0, 1.0)


def _cross(first: tuple, second: tuple) -> tuple | None:
    """The cross product of two triples, rescaled, or None if it vanishes.

    Args:
        first: Three numbers.
        second: Three numbers.

    Returns:
        tuple | None: The product with its largest component brought to 1, or
            None when the two triples are proportional and the product is
            exactly zero.
    """
    a1, a2, a3 = first
    b1, b2, b3 = second
    x = a2 * b3 - a3 * b2
    y = a3 * b1 - a1 * b3
    w = a1 * b2 - a2 * b1
    big = max(abs(x), abs(y), abs(w))
    if big == 0.0:
        return None
    return (x / big, y / big, w / big)


def join(p: Point, q: Point) -> Line:
    """The line through two points.

    Args:
        p: One point.
        q: The other.

    Returns:
        Line: The line through both, rescaled.

    Raises:
        Degenerate: If the two are one point, however written. Every line
            through a point passes through it, so there is no single answer.
    """
    triple = _cross(p._triple(), q._triple())
    if triple is None:
        raise Degenerate(
            f"{p!r} and {q!r} are the same point, so they name no one line: "
            f"every line through a point passes through it."
        )
    return Line(*triple)


def meet(first: Line, second: Line) -> Point:
    """The point where two lines cross.

    Parallels cross too, at an ideal point — there is no case to handle, and
    nothing here can fail to find a crossing.

    Args:
        first: One line.
        second: The other.

    Returns:
        Point: Their crossing, rescaled. Ideal when the lines are parallel.

    Raises:
        Degenerate: If the two are one line, however written. It crosses
            itself at every one of its points, so there is no single answer.
    """
    triple = _cross(first._triple(), second._triple())
    if triple is None:
        raise Degenerate(
            f"{first!r} and {second!r} are the same line, so they cross "
            f"nowhere in particular: they cross at every one of their points."
        )
    return Point(*triple)


def rescaled(value: Point | Line) -> Point | Line:
    """The same point or line with its largest coordinate brought to 1.

    :func:`join` and :func:`meet` already do this to everything they make.
    This is for triples written by hand or read in from a file, so a long
    chain starting from one does not drift the way the module docstring
    describes.

    Args:
        value: A point or a line.

    Returns:
        Point | Line: The same thing, rescaled. Returned unchanged if every
            coordinate is already zero, which is no point and no line.
    """
    triple = value._triple()
    big = max(abs(triple[0]), abs(triple[1]), abs(triple[2]))
    if big in (0.0, 1.0):
        return value
    return type(value)(triple[0] / big, triple[1] / big, triple[2] / big)


def is_ideal(p: Point) -> bool:
    """Whether a point is at infinity — a direction rather than a place.

    Args:
        p: The point.

    Returns:
        bool: Whether its weight is zero.
    """
    return p.w == 0.0


def place(p: Point) -> tuple | None:
    """Where an ordinary point is, as a plain pair.

    Args:
        p: The point.

    Returns:
        tuple | None: ``(x, y)`` in the figure's coordinates, or None if the
            point is ideal and so has no place in the finite plane.
    """
    if p.w == 0.0:
        return None
    return (p.x / p.w, p.y / p.w)


def direction_of(line: Line) -> Point:
    """The ideal point of a line — the direction it runs in.

    Args:
        line: The line.

    Returns:
        Point: Its point at infinity, which parallels share.

    Raises:
        Degenerate: If given the ideal line, which runs in every direction.
    """
    return meet(line, IDEAL_LINE)


def _direction_sine(ax: float, ay: float, bx: float, by: float) -> float:
    """The sine of the angle between two plane directions, ignoring length.

    Args:
        ax: First direction's first component.
        ay: First direction's second component.
        bx: Second direction's first component.
        by: Second direction's second component.

    Returns:
        float: The sine, in ``[0, 1]``; 0.0 if either direction is degenerate.
    """
    scale = math.hypot(ax, ay) * math.hypot(bx, by)
    if scale == 0.0:
        return 0.0
    return abs(ax * by - ay * bx) / scale


def distance(p: Point, line: Line) -> float:
    """How far a point is from a line, in the figure's coordinate units.

    Unsigned, and not by omission: the projective plane is not orientable, so
    *which side of the line* is not a question with an answer here.
    ``Point(1, 2)`` and ``Point(-1, -2, -1)`` are the same point and would
    fall on opposite sides of any line — the same fact arriving as arithmetic.

    An ideal point is infinitely far from an ordinary line, and an ordinary
    point infinitely far from the ideal line. Both come back as ``inf`` rather
    than as an error, because the answer wanted is a distance and that is the
    distance.

    A distance is only a distance between ordinary things. An ideal point is
    nowhere in the finite plane, so there is no distance from it to an
    ordinary line — not even when it *lies* on that line, which this answers
    as ``inf`` all the same. Whether an ideal point is on a line is a question
    about directions, so it is an angle, and :func:`on_line` owns it.

    Args:
        p: The point.
        line: The line.

    Returns:
        float: The distance in coordinate units, ``0.0`` when the point lies
            on the line, and ``inf`` whenever either of the two is ideal —
            except for an ideal point and the ideal line, which is ``0.0``.
    """
    ideal_line = line.a == 0.0 and line.b == 0.0
    if p.w == 0.0 or ideal_line:
        return 0.0 if (p.w == 0.0 and ideal_line) else math.inf
    return abs(p.x * line.a + p.y * line.b + p.w * line.c) / (
        abs(p.w) * math.hypot(line.a, line.b))


def on_line(
    p: Point,
    line: Line,
    within: float = CONCURRENT_EPS,
    angle: float = PARALLEL_EPS,
) -> bool:
    """Whether a point lies on a line.

    By distance for an ordinary point and an ordinary line. For an ideal
    point the question is whether its direction is the line's, which is an
    angle — and every ideal point is on the ideal line, which no ordinary
    point is.

    This is numeric incidence, which is **not** what the canvas means by
    ``lines_through``: there, a line is through a point only if the figure
    records a relation between them, and a line that merely happens to pass
    through is not. Keep the two apart. Asking this of every point and line
    would quietly redefine ``(points-on …)`` and every figure built on it.

    Args:
        p: The point.
        line: The line.
        within: How far off the line still counts as on it, in coordinate
            units. Defaults to :data:`CONCURRENT_EPS`.
        angle: How nearly an ideal point must match the line's direction, as
            a sine. Defaults to :data:`PARALLEL_EPS`.

    Returns:
        bool: Whether the point lies on the line to within those tolerances.
    """
    ideal_line = line.a == 0.0 and line.b == 0.0
    if p.w == 0.0:
        if ideal_line:
            return True
        # The line runs in the direction (b, -a); compare that with the
        # point's own. Rescaling leaves the two only nearly proportional, so
        # this cannot be an exact test.
        return _direction_sine(p.x, p.y, line.b, -line.a) <= angle
    if ideal_line:
        return False
    return distance(p, line) <= within


def separation(p: Point, q: Point) -> float:
    """How far apart two points are, in the figure's coordinate units.

    Args:
        p: One point.
        q: The other.

    Like :func:`distance`, a measurement between ordinary things only: an
    ideal point has no place to measure from, so any pair involving one comes
    back ``inf``, including two ideal points that are in fact the same.
    :func:`same_point` compares those by angle instead.

    Returns:
        float: The distance between their places, or ``inf`` if either is
            ideal.
    """
    if p.w == 0.0 or q.w == 0.0:
        return math.inf
    return math.hypot(p.x / p.w - q.x / q.w, p.y / p.w - q.y / q.w)


def same_point(
    p: Point,
    q: Point,
    within: float = CONCURRENT_EPS,
    angle: float = PARALLEL_EPS,
) -> bool:
    """Whether two triples name one point.

    Ordinary points are compared as places, by distance. Ideal points are
    compared as directions, by angle, since no distance between two
    directions is finite. An ideal point is never an ordinary one.

    Args:
        p: One point.
        q: The other.
        within: How near two places must be, in coordinate units. Defaults to
            :data:`CONCURRENT_EPS`.
        angle: How near two directions must be, as a sine. Defaults to
            :data:`PARALLEL_EPS`.

    Returns:
        bool: Whether they are the same point to within those tolerances.
    """
    if is_ideal(p) != is_ideal(q):
        return False
    if is_ideal(p):
        return _direction_sine(p.x, p.y, q.x, q.y) <= angle
    return separation(p, q) <= within


def parallelism(first: Line, second: Line) -> float:
    """The sine of the angle between two lines.

    Zero when they share a point at infinity. Scale-free, so the number means
    the same thing wherever in the plane the lines sit.

    The ideal line comes back as parallel to everything, which is true as this
    module means it: every line meets the ideal line at an ideal point, and
    that is what parallel lines do.

    Args:
        first: One line.
        second: The other.

    Returns:
        float: The sine, in ``[0, 1]``.
    """
    return _direction_sine(first.a, first.b, second.a, second.b)


def parallel(first: Line, second: Line, angle: float = PARALLEL_EPS) -> bool:
    """Whether two lines meet at infinity rather than in the plane.

    Args:
        first: One line.
        second: The other.
        angle: How nearly they must run the same way, as a sine. Defaults to
            :data:`PARALLEL_EPS`.

    Returns:
        bool: Whether the angle between them is within the tolerance.
    """
    return parallelism(first, second) <= angle


def same_line(
    first: Line,
    second: Line,
    within: float = CONCURRENT_EPS,
    angle: float = PARALLEL_EPS,
) -> bool:
    """Whether two triples name one line.

    Two tests rather than one, deliberately. Comparing the coefficient triples
    directly mixes direction with offset, and the offset carries the figure's
    units, so a single threshold would mean different things in different parts
    of the plane — measured, six orders of magnitude across a megapixel of
    translation. So the angle is compared as an angle and the offset as a
    distance, each against the tolerance that fits it.

    Args:
        first: One line.
        second: The other.
        within: How near their offsets must be, in coordinate units. Defaults
            to :data:`CONCURRENT_EPS`.
        angle: How near their directions must be, as a sine. Defaults to
            :data:`PARALLEL_EPS`.

    Returns:
        bool: Whether they are the same line to within those tolerances.
    """
    first_ideal = first.a == 0.0 and first.b == 0.0
    second_ideal = second.a == 0.0 and second.b == 0.0
    if first_ideal or second_ideal:
        return first_ideal and second_ideal
    if parallelism(first, second) > angle:
        return False
    # Parallel, so the remaining question is the offset, and that is a
    # distance: take the point of one nearest the origin and measure to the
    # other. The closed form is ideal only for the ideal line, ruled out above.
    foot = Point(-first.a * first.c, -first.b * first.c,
                 first.a * first.a + first.b * first.b)
    return distance(foot, second) <= within


def _most_distinct(triples: tuple) -> tuple:
    """Which two of three triples are furthest from proportional.

    The cross product of the chosen pair is the best conditioned of the three,
    which is what keeps :func:`concurrence` and :func:`collinearity` from
    answering out of rounding noise when two of their arguments nearly
    coincide. A comparison between pairs of one figure, never against a
    constant — the quantity it ranks by carries the figure's scale, so a
    threshold on it would not travel.

    Args:
        triples: Exactly three triples.

    Returns:
        tuple: The indices of the two to combine, then the index of the
            remaining one.
    """
    best, choice = -1.0, (0, 1, 2)
    for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        a, b = triples[i], triples[j]
        product = _cross(a, b)
        if product is None:
            continue
        scale = math.sqrt(sum(c * c for c in a)) * math.sqrt(sum(c * c for c in b))
        measure = math.sqrt(sum(c * c for c in product)) / scale if scale else 0.0
        if measure > best:
            best, choice = measure, (i, j, k)
    return choice


def _how_far_off(p: Point, line: Line) -> float:
    """How badly a point misses a line, where that can be put as a number.

    A distance between ordinary things. Where one of them is ideal there is no
    distance (see :func:`distance`), so the only honest answers are *on it* and
    *not on it*, and :func:`on_line` decides which.

    Args:
        p: The point.
        line: The line.

    Returns:
        float: The distance in coordinate units, or ``0.0``/``inf`` when
            either argument is ideal.
    """
    if p.w == 0.0 or (line.a == 0.0 and line.b == 0.0):
        return 0.0 if on_line(p, line) else math.inf
    return distance(p, line)


def concurrence(first: Line, second: Line, third: Line) -> float:
    """How far three lines are from meeting at one point, as a distance.

    A theorem's concurrence computes to about 1e-12 in coordinate units, which
    is what :data:`CONCURRENT_EPS` is set a million times above.

    Args:
        first: One line.
        second: Another.
        third: The third.

    Returns:
        float: The distance from the crossing of the best-conditioned pair to
            the remaining line, in coordinate units. ``0.0`` when all three
            are parallel, since they then concur at a shared ideal point.
            Two parallels among three ordinarily still give a distance: the
            conditioning choice meets a crossing pair instead and measures to
            the third. ``inf`` only when the pair chosen is itself parallel
            and the remaining line does not share its direction.

    Raises:
        Degenerate: If all three name one line.
    """
    lines = (first, second, third)
    i, j, k = _most_distinct(tuple(line._triple() for line in lines))
    return _how_far_off(meet(lines[i], lines[j]), lines[k])


def concurrent(
    first: Line,
    second: Line,
    third: Line,
    within: float = CONCURRENT_EPS,
) -> bool:
    """Whether three lines meet at one point.

    Args:
        first: One line.
        second: Another.
        third: The third.
        within: How far off concurrence still counts, in coordinate units.
            Defaults to :data:`CONCURRENT_EPS`.

    Returns:
        bool: Whether :func:`concurrence` is within the tolerance.

    Raises:
        Degenerate: If all three name one line.
    """
    return concurrence(first, second, third) <= within


def collinearity(p: Point, q: Point, r: Point) -> float:
    """How far three points are from lying on one line, as a distance.

    The dual of :func:`concurrence`, and the same arithmetic.

    Args:
        p: One point.
        q: Another.
        r: The third.

    Returns:
        float: The distance from the best-conditioned pair's join to the
            remaining point, or ``0.0``/``inf`` where an ideal point leaves no
            distance to measure — see :func:`concurrence`.

    Raises:
        Degenerate: If all three name one point.
    """
    points = (p, q, r)
    i, j, k = _most_distinct(tuple(point._triple() for point in points))
    return _how_far_off(points[k], join(points[i], points[j]))


def collinear(
    p: Point,
    q: Point,
    r: Point,
    within: float = CONCURRENT_EPS,
) -> bool:
    """Whether three points lie on one line.

    Args:
        p: One point.
        q: Another.
        r: The third.
        within: How far off collinearity still counts, in coordinate units.
            Defaults to :data:`CONCURRENT_EPS`.

    Returns:
        bool: Whether :func:`collinearity` is within the tolerance.

    Raises:
        Degenerate: If all three name one point.
    """
    return collinearity(p, q, r) <= within
