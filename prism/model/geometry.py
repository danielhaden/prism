"""Projective geometry over floats, with no canvas anywhere in it.

Nothing in this file imports Qt, and nothing in it knows about zoom, pixels,
selection or colour. The rule that keeps it that way is **if zooming changes
it, it is not geometry**: a screen tolerance like ``SNAP_PX`` measures
something that moves when the view moves, so it stays in the canvas, while
the tolerances here measure distances and angles in the figure's own
coordinates, which do not.

The plane, and its centre
-------------------------

One infinite plane, with a centre at ``(0, 0)``, and every ordinary point
given as its distance along and up from there. The centre is **bookkeeping,
not geometry**: it is a chart this module writes coordinates in, and nothing
in the console language names it or can. Projectively there is no centre to
the plane — any point can be carried to any other by a projectivity — so a
construction that wants an origin should add a point and use that, which is
what *a metric imposed projectively using the app's own elements* means.

A point, and the angle it carries
---------------------------------

A point is ``(x, y, angle)``:

* An **ordinary** point has numbers for ``x`` and ``y``, measuring from the
  centre, and its ``angle`` is its bearing — counter-clockwise from the
  horizon, in radians, in ``[0, 2π)``. The bearing is *derived*: the
  constructor computes it from ``x`` and ``y`` and overwrites whatever was
  passed, so it can never contradict them. Read it; do not set it.
* An **ideal** point — a point at infinity — has ``None`` for both ``x`` and
  ``y``, because it has no place in the plane to measure, and its ``angle``
  is the direction it stands for, in ``[0, π)``. There the angle is the whole
  of the point: it is the only thing stored and the only thing compared.

The two ranges differ, and deliberately. An ordinary point's bearing has a
side — ``(3, 4)`` and ``(-3, -4)`` are different points — so it runs to 2π.
An ideal point is a *direction*, and a direction has no side: the place where
a family of parallels meets is one point, not two, so it folds at π.

``x`` and ``y`` are either both numbers or both ``None``. A point with one of
each is refused at construction.

Lines, and what duality costs here
----------------------------------

A line is ``(a, b, c)``: the points with ``a·x + b·y + c == 0``. ``(a, b)``
is its normal, so it runs in the direction ``(b, -a)``; ``c`` is its offset,
and the only one of the three carrying the figure's units.

Points and lines therefore have different shapes, so :func:`join` and
:func:`meet` are two implementations rather than one cross product read two
ways, and each carries the cases that ``None`` brings with it — a join needs
to know whether either end is ideal, and a meet whether the lines are
parallel. Duality is a fact about this geometry that the code states twice
instead of embodying once. That is the price of reading a direction straight
off a point, and it is paid in this module alone: everything above it sees
only :func:`join`, :func:`meet` and the predicates.

Why there is still no ``==``
----------------------------

This representation is canonical — one triple per point, nothing to rescale —
so ``==`` would no longer *lie* about projective identity the way it would
over homogeneous coordinates. It stays refused for the plainer reason that
these are floats: two points computed by different routes to the same place
differ in the last bits, and ``==`` would answer *False* while ``if p in
seen`` quietly went wrong. Ask :func:`same_point` or :func:`same_line` with a
tolerance, or compare the figure nodes that own the coordinates. Identity
lives on the node, never on the triple.

Scale, and which tolerances may be constants
--------------------------------------------

An angle is the same angle wherever the figure sits, so :data:`PARALLEL_EPS`
is a constant. A distance in coordinate units is comparable with other
distances in coordinate units, so :data:`CONCURRENT_EPS` is a constant. But
the obvious single test for *are these the same line* — the sine between the
two coefficient triples — mixes the lines' directions with their offsets, and
an offset carries the figure's units: measured, it moves through six orders of
magnitude when one unchanged configuration is translated from the origin to a
megapixel out. A constant threshold on it would mean one thing near the centre
and another far from it, which is exactly the mistake that made crossings fuse
by zoom level. So there is no constant for it, and no single test either —
:func:`same_line` compares the angle as an angle and the offset as a distance.

Degeneracy needs no tolerance, except in one place. A point joined to itself
and a line met with itself both fall out as an exact zero, so :func:`join` and
:func:`meet` refuse on those and leave *nearly* the same line to the caller —
the only layer that knows the figure's scale. **Two ideal points are the
exception**: folding an angle into ``[0, π)`` rounds, so two routes to one
direction are never bit-identical, and joining them has to compare against
:data:`PARALLEL_EPS`. Over homogeneous coordinates that case was exact too —
proportional triples cancel to exactly zero — so this is a tolerance the
representation introduces rather than one the geometry demands. It is at least
an angle, which travels.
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
    "direction_angle",
    "direction_of",
    "distance",
    "ideal_point",
    "ideal_point_degrees",
    "is_ideal",
    "join",
    "meet",
    "on_line",
    "parallel",
    "parallelism",
    "place",
    "point_at",
    "rescaled",
    "same_line",
    "same_point",
    "separation",
]

#: A full turn, for folding a bearing into ``[0, 2π)``.
TURN = 2.0 * math.pi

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
    position that merely happens to be missing. Two ideal points of the same
    direction are one point, so joining those raises it too — to within
    :data:`PARALLEL_EPS`, which is the one tolerance degeneracy needs here.
    """


class _Hom:
    """What a :class:`Point` and a :class:`Line` both refuse.

    See the module docstring: these are floats, and ``==`` over floats would
    answer *False* for two routes to one place while never raising.
    """

    __slots__ = ()

    #: Unhashable on purpose: identity belongs to the figure node that owns
    #: these coordinates, not to the coordinates.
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
            f"{kind} has no ==: these are floats, so two routes to one place "
            f"differ in the last bits and == would answer False. Ask "
            f"{same}(…) with a tolerance, or compare the nodes that own these "
            f"coordinates."
        )


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Point(_Hom):
    """A point of the projective plane, placed and angled.

    ``x`` and ``y`` measure from the plane's centre, or are both ``None`` for
    an ideal point, which has no place to measure. ``angle`` is a bearing in
    ``[0, 2π)`` for an ordinary point and a direction in ``[0, π)`` for an
    ideal one; see the module docstring for why the two ranges differ.

    For an ordinary point the angle is derived and overwritten at
    construction, so it cannot disagree with ``x`` and ``y``. Whatever is
    passed for it is ignored, and :meth:`at` says that in the call.

    Prefer :func:`point_at`, :func:`ideal_point` and
    :func:`ideal_point_degrees` to building one directly: they are the same
    thing under names that say which they make and which unit they want, and
    they match the rest of this module, which is functions throughout.
    :meth:`at` and :meth:`ideal` remain for when the class is what you have.
    """

    x: float | None
    y: float | None
    angle: float = 0.0

    def __post_init__(self) -> None:
        """Fold the angle into range, deriving it when there is a place to derive it from.

        Raises:
            ValueError: If one of ``x`` and ``y`` is None and the other is not
                — a point is either somewhere or nowhere, never half of each.
        """
        if (self.x is None) != (self.y is None):
            raise ValueError(
                f"A point is either placed or ideal: x={self.x!r} and "
                f"y={self.y!r} is half of each. Pass numbers for both, or "
                f"None for both with the direction as the angle."
            )
        if self.x is None:
            angle = float(self.angle)
            if not math.isfinite(angle):
                raise ValueError(
                    f"A direction has to be a number, and {self.angle!r} is "
                    f"not one."
                )
            object.__setattr__(self, "angle", angle % math.pi)
        else:
            x, y = float(self.x), float(self.y)
            if not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError(
                    f"A placed point needs a place, and ({self.x!r}, "
                    f"{self.y!r}) is not one. A point at infinity is not a "
                    f"point with an infinite coordinate — it has no place at "
                    f"all. Use ideal_point(…) with the direction instead."
                )
            # Adding zero turns -0.0 into 0.0 and leaves every other value
            # untouched. Without it a crossing landing on (-0.0, -0.0) gets
            # atan2(-0.0, -0.0) == -pi and reads as a bearing of 180°, while
            # the same place written (0.0, 0.0) reads as 0° — one place with
            # two bearings, for no geometric reason.
            x, y = x + 0.0, y + 0.0
            object.__setattr__(self, "x", x)
            object.__setattr__(self, "y", y)
            object.__setattr__(self, "angle", math.atan2(y, x) % TURN)

    @classmethod
    def at(cls, x: float, y: float) -> Point:
        """An ordinary point, at a place. Its bearing follows from the place.

        Args:
            x: Distance along from the centre.
            y: Distance up from the centre.

        Returns:
            Point: The point there.
        """
        return cls(x, y)

    @classmethod
    def ideal(cls, angle: float) -> Point:
        """The point at infinity in a direction.

        Args:
            angle: The direction, counter-clockwise from the horizon, in
                radians. Folded into ``[0, π)``, since a direction has no side.

        Returns:
            Point: The ideal point of every line running that way.
        """
        return cls(None, None, angle)

    def __repr__(self) -> str:
        """The place and the bearing, or the direction alone.

        Returns:
            str: ``Point(3, 4 at 53.13°)``, or ``Point(ideal at 45°)``.
        """
        turn = math.degrees(self.angle)
        if self.x is None:
            return f"Point(ideal at {turn:g}°)"
        return f"Point({self.x:g}, {self.y:g} at {turn:g}°)"


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Line(_Hom):
    """A line of the projective plane, in homogeneous coefficients.

    The line is the points with ``a·x + b·y + c == 0``. ``(a, b)`` is its
    normal, so it runs in the direction ``(b, -a)``; ``c`` is its offset, and
    the only one of the three that carries the figure's units — which is why
    an angle between lines is scale-free and a comparison of whole triples is
    not. ``Line(0, 0, 1)`` is the ideal line, on which every ideal point lies.

    Unlike a point, a line is still given up to scale: ``Line(1, -1, 0)`` and
    ``Line(-2, 2, 0)`` are one line. :func:`join` and :func:`meet` hand back
    lines with the largest coefficient brought to 1, and :func:`rescaled` does
    it to one written by hand.
    """

    a: float
    b: float
    c: float

    def _triple(self) -> tuple:
        """The three coefficients."""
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


def point_at(x: float, y: float) -> Point:
    """A point at a place, given in the plane's own coordinates.

    The coordinates are absolute — measured from the chart's centre, not as a
    fraction of anything on screen, which is what the console's
    ``(add point <across> <down>)`` takes. See the module docstring on what
    that centre is and is not.

    Args:
        x: Distance along from the centre.
        y: Distance up from the centre.

    Returns:
        Point: The point there, with its bearing worked out from the place.

    Raises:
        ValueError: If either coordinate is infinite or not a number. A point
            at infinity is not a point with an infinite coordinate — use
            :func:`ideal_point`.
    """
    return Point.at(x, y)


def ideal_point(radians: float) -> Point:
    """A point at infinity, given as a direction in radians.

    The place where every line running that way meets. It has no ``x`` or
    ``y`` — :func:`place` answers None for it — and the direction is the whole
    of the point.

    Args:
        radians: The direction, counter-clockwise from the horizon. Folded
            into ``[0, π)``, since a direction has no side: π and 0 name the
            same point, as do 3π/4 and −π/4.

    Returns:
        Point: The ideal point of that direction.

    Raises:
        ValueError: If the angle is infinite or not a number.
    """
    return Point.ideal(radians)


def ideal_point_degrees(degrees: float) -> Point:
    """A point at infinity, given as a direction in degrees.

    The same as :func:`ideal_point` with the conversion done for you, under a
    name that says which unit it wants — ``ideal_point_degrees(45)`` and
    ``ideal_point(0.7853981633974483)`` are the same point, and neither call
    can be misread as the other. The angle is *stored* in radians either way.

    Args:
        degrees: The direction, counter-clockwise from the horizon, in
            degrees. Folded into ``[0, 180)``.

    Returns:
        Point: The ideal point of that direction.

    Raises:
        ValueError: If the angle is infinite or not a number.
    """
    return Point.ideal(math.radians(degrees))


def _as_line(a: float, b: float, c: float) -> Line:
    """A line with its largest coefficient brought to 1.

    Args:
        a: First coefficient.
        b: Second coefficient.
        c: The offset.

    Returns:
        Line: The rescaled line.
    """
    big = max(abs(a), abs(b), abs(c))
    return Line(a / big, b / big, c / big)


def is_ideal(p: Point) -> bool:
    """Whether a point is at infinity — a direction rather than a place.

    Args:
        p: The point.

    Returns:
        bool: Whether it has no place, which is to say whether ``x`` is None.
    """
    return p.x is None


def place(p: Point) -> tuple | None:
    """Where an ordinary point is, as a plain pair.

    Args:
        p: The point.

    Returns:
        tuple | None: ``(x, y)`` from the centre, or None if the point is
            ideal and so has no place in the plane.
    """
    if p.x is None:
        return None
    return (p.x, p.y)


def direction_angle(line: Line) -> float:
    """Which way a line runs, counter-clockwise from the horizon.

    Args:
        line: The line.

    Returns:
        float: The direction in ``[0, π)``. ``0.0`` for the ideal line, which
            runs every way and so has no one direction — :func:`direction_of`
            refuses it rather than returning that.
    """
    if line.a == 0.0 and line.b == 0.0:
        return 0.0
    return math.atan2(-line.a, line.b) % math.pi


def _angle_sine(first: float, second: float) -> float:
    """The sine of the angle between two directions, folded at π.

    Args:
        first: One direction, in radians.
        second: The other.

    Returns:
        float: ``abs(sin(first - second))``, which is 0 exactly when the two
            directions agree, and never distinguishes a direction from its
            opposite.
    """
    return abs(math.sin(first - second))


def join(p: Point, q: Point) -> Line:
    """The line through two points.

    Three cases, because a point may be ideal: two places give the line
    between them, a place and a direction give the line through the place
    running that way, and two directions give the ideal line.

    Args:
        p: One point.
        q: The other.

    Returns:
        Line: The line through both, rescaled.

    Raises:
        Degenerate: If the two are one point. Every line through a point
            passes through it, so there is no single answer. For two places
            this is an exact test; for two directions it cannot be, because
            folding an angle into range rounds — see the module docstring.
    """
    if p.x is None and q.x is None:
        if _angle_sine(p.angle, q.angle) <= PARALLEL_EPS:
            raise Degenerate(
                f"{p!r} and {q!r} are the same ideal point, so they name no "
                f"one line: every line running that way passes through it."
            )
        return IDEAL_LINE
    if p.x is None:
        return _through(q, p.angle)
    if q.x is None:
        return _through(p, q.angle)
    if p.x == q.x and p.y == q.y:
        raise Degenerate(
            f"{p!r} and {q!r} are the same point, so they name no one line: "
            f"every line through a point passes through it."
        )
    return _as_line(p.y - q.y, q.x - p.x, p.x * q.y - q.x * p.y)


def _through(p: Point, angle: float) -> Line:
    """The line through a place, running in a direction.

    Args:
        p: An ordinary point.
        angle: The direction, in radians.

    Returns:
        Line: The line, rescaled.
    """
    along, up = math.cos(angle), math.sin(angle)
    return _as_line(-up, along, up * p.x - along * p.y)


def meet(first: Line, second: Line) -> Point:
    """The point where two lines cross.

    Parallels cross too, at the ideal point of the direction they share — so
    nothing here can fail to find a crossing, though which kind of point comes
    back depends on whether they are parallel.

    Args:
        first: One line.
        second: The other.

    Returns:
        Point: Their crossing. Ideal when the lines are parallel.

    Raises:
        Degenerate: If the two are one line, however scaled. It crosses itself
            at every one of its points, so there is no single answer.
    """
    weight = first.a * second.b - first.b * second.a
    if weight == 0.0:
        along = first.b * second.c - first.c * second.b
        up = first.c * second.a - first.a * second.c
        if along == 0.0 and up == 0.0:
            raise Degenerate(
                f"{first!r} and {second!r} are the same line, so they cross "
                f"nowhere in particular: they cross at every one of their "
                f"points."
            )
        # Parallel. Take the direction off whichever of them has one: the
        # ideal line has a zero normal, so reading it off that would give
        # atan2(0, 0) == 0 and claim every line runs along the horizon. It is
        # parallel to everything, so it reaches this branch against any line,
        # in either argument position.
        placed = first if (first.a, first.b) != (0.0, 0.0) else second
        return Point(None, None, direction_angle(placed))
    return Point(
        (first.b * second.c - first.c * second.b) / weight,
        (first.c * second.a - first.a * second.c) / weight,
    )


def rescaled(line: Line) -> Line:
    """The same line with its largest coefficient brought to 1.

    Points need no counterpart: their representation is canonical already,
    which is the one thing this scheme gains over homogeneous coordinates.

    Args:
        line: A line.

    Returns:
        Line: The same line, rescaled, or unchanged if every coefficient is
            zero, which is no line at all.
    """
    big = max(abs(line.a), abs(line.b), abs(line.c))
    if big in (0.0, 1.0):
        return line
    return Line(line.a / big, line.b / big, line.c / big)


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


def distance(p: Point, line: Line) -> float:
    """How far a point is from a line, in the figure's coordinate units.

    Unsigned, and not by omission: the projective plane is not orientable, so
    *which side of the line* is not a question with an answer here.

    A distance is only a distance between ordinary things. An ideal point is
    nowhere in the plane, so there is no distance from it to an ordinary line
    — not even when it *lies* on that line, which this answers as ``inf`` all
    the same. Whether an ideal point is on a line is a question about
    directions, so it is an angle, and :func:`on_line` owns it.

    Args:
        p: The point.
        line: The line.

    Returns:
        float: The distance in coordinate units, ``0.0`` when the point lies
            on the line, and ``inf`` whenever either of the two is ideal —
            except for an ideal point and the ideal line, which is ``0.0``.
    """
    ideal_line = line.a == 0.0 and line.b == 0.0
    if p.x is None or ideal_line:
        return 0.0 if (p.x is None and ideal_line) else math.inf
    return abs(p.x * line.a + p.y * line.b + line.c) / math.hypot(line.a, line.b)


def on_line(
    p: Point,
    line: Line,
    within: float = CONCURRENT_EPS,
    angle: float = PARALLEL_EPS,
) -> bool:
    """Whether a point lies on a line.

    By distance for an ordinary point and an ordinary line. For an ideal point
    the question is whether its direction is the line's, which is an angle —
    and every ideal point is on the ideal line, which no ordinary point is.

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
    if p.x is None:
        if ideal_line:
            return True
        return _angle_sine(p.angle, direction_angle(line)) <= angle
    if ideal_line:
        return False
    return distance(p, line) <= within


def separation(p: Point, q: Point) -> float:
    """How far apart two points are, in the figure's coordinate units.

    Like :func:`distance`, a measurement between ordinary things only: an
    ideal point has no place to measure from, so any pair involving one comes
    back ``inf``, including two ideal points that are in fact the same.
    :func:`same_point` compares those by angle instead.

    Args:
        p: One point.
        q: The other.

    Returns:
        float: The distance between their places, or ``inf`` if either is
            ideal.
    """
    if p.x is None or q.x is None:
        return math.inf
    return math.hypot(p.x - q.x, p.y - q.y)


def same_point(
    p: Point,
    q: Point,
    within: float = CONCURRENT_EPS,
    angle: float = PARALLEL_EPS,
) -> bool:
    """Whether two triples name one point.

    Ordinary points are compared as places, by distance. Ideal points are
    compared as directions, by angle, since no distance between two directions
    is finite. An ideal point is never an ordinary one.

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
    if (p.x is None) != (q.x is None):
        return False
    if p.x is None:
        return _angle_sine(p.angle, q.angle) <= angle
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
    scale = math.hypot(first.a, first.b) * math.hypot(second.a, second.b)
    if scale == 0.0:
        return 0.0
    return abs(first.a * second.b - first.b * second.a) / scale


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
    # distance: take the point of one nearest the centre and measure to the
    # other. The closed form is ideal only for the ideal line, ruled out above.
    scale = first.a * first.a + first.b * first.b
    foot = Point(-first.a * first.c / scale, -first.b * first.c / scale)
    return distance(foot, second) <= within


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
    if p.x is None or (line.a == 0.0 and line.b == 0.0):
        return 0.0 if on_line(p, line) else math.inf
    return distance(p, line)


def _best_lines(lines: tuple) -> tuple:
    """Which two of three lines are furthest from coincident.

    Their crossing is the best conditioned of the three, which is what keeps
    :func:`concurrence` from answering out of rounding noise when two of its
    arguments nearly coincide — :func:`meet` divides by ``a1·b2 - a2·b1``,
    which cancels catastrophically there. It also keeps three lines two of
    which are one line from raising rather than answering 0.0.

    A comparison between pairs of one figure, never against a constant — the
    quantity it ranks by carries the figure's scale, so a threshold on it
    would not travel.

    Args:
        lines: Exactly three lines.

    Returns:
        tuple: The indices of the two to cross, then the index of the third.
    """
    best, choice = -1.0, (0, 1, 2)
    for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        one, two = lines[i]._triple(), lines[j]._triple()
        product = (
            one[1] * two[2] - one[2] * two[1],
            one[2] * two[0] - one[0] * two[2],
            one[0] * two[1] - one[1] * two[0],
        )
        scale = (math.sqrt(sum(v * v for v in one))
                 * math.sqrt(sum(v * v for v in two)))
        if scale == 0.0:
            continue
        measure = math.sqrt(sum(v * v for v in product)) / scale
        if measure > best:
            best, choice = measure, (i, j, k)
    return choice


def _best_points(points: tuple) -> tuple:
    """Which two of three points are furthest apart.

    The dual of :func:`_best_lines` in shape but **not** in what it earns.
    Conditioning is not the reason: measured, joining two points a
    ten-trillionth apart at a coordinate of 1e6 still puts the third exactly
    on the line, because :func:`join` hands the small differences to
    :func:`_as_line`, which divides by the largest of them and so keeps the
    ratio. A line's :func:`meet` divides by ``a1·b2 - a2·b1`` instead, which
    for near-coincident lines cancels catastrophically — hence the asymmetry.

    What this does earn is totality: with three points two of which coincide,
    joining that pair would raise :class:`Degenerate`, and three points two of
    which are one point *are* collinear. Picking the distinct pair answers
    0.0, which is the right answer rather than an error.

    A pair involving an ideal point is infinitely far apart and so always
    preferred, which is right — a join onto a direction is exact.

    Args:
        points: Exactly three points.

    Returns:
        tuple: The indices of the two to join, then the index of the third.
    """
    best, choice = -1.0, (0, 1, 2)
    for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        measure = separation(points[i], points[j])
        if measure > best:
            best, choice = measure, (i, j, k)
    return choice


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
            conditioning choice crosses a non-parallel pair instead and
            measures to the third. ``inf`` only when the pair chosen is itself
            parallel and the remaining line does not share its direction.

    Raises:
        Degenerate: If all three name one line.
    """
    lines = (first, second, third)
    i, j, k = _best_lines(lines)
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

    The dual of :func:`concurrence`.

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
    i, j, k = _best_points(points)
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
