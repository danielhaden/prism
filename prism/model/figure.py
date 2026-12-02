"""A figure: points and lines, what they are built from, and what meets what.

The geometry in :mod:`prism.model.geometry` is values — a point is three
numbers and nothing else, with no identity and no history. A figure is where
identity lives. Every point and line in it is a **node** with a stable id, and
a node is either **free**, holding numbers a drag may write, or **derived**,
holding a rule and the ids it reads.

Nothing here imports Qt either.

Two directions, one fact
------------------------

What a node is **incident to** is exactly what it is **built from**: the line
through P and Q passes through P and Q; the crossing of L and M lies on L and
M. So incidence is the construction graph read backwards, not a second
relation to keep in step with the first, and :meth:`Figure.points_on` and
:meth:`Figure.lines_through` are two filtered readings of one index. They
cannot disagree, because they read the pair of entries written by one loop
iteration.

The index is rebuilt whole on every change rather than patched. Measured at
21µs for a 195-node figure, against 27µs for a single ``lines_through`` scan
in the canvas today — so there is nothing to gain by maintaining it
incrementally, and a whole class of staleness bug to lose.

Each node declares :meth:`incident_to` separately from the ids it reads, even
though every node here returns the same tuple for both. The day a node breaks
that — the image of a point under a projectivity is built from a projectivity
it does not lie on — only that node changes.

Crossings: one for every other line, and why they are not stored
----------------------------------------------------------------

Two distinct lines of the projective plane meet at exactly one point. Always:
parallels included, since they meet at an ideal point. So a line has precisely
one crossing with each other line in the figure, and
:meth:`Figure.crossings_of` returns exactly that — one entry per other line,
no exceptions, which the tests assert as an invariant.

Those crossings are **computed, not held**. Holding them is quadratic, and the
figures Prism exists for are the worst case: 97 lines through one point give
97 × 96 = 9,312 crossing entries at **one** place, measured at 34ms to build
and 1.6MB to keep — per drag step. Computing one line's 96 crossings instead
costs 47µs, and a drag needs the ones it is asked for rather than all of them.

A crossing one wants to *build on* is a different thing from a crossing one
wants to *know about*. :meth:`Figure.add_crossing` promotes a pair to a node,
which then has an id, can carry a label, can have lines drawn through it, and
turns up in :meth:`Figure.points_on` like any other point of the line. The
rest stay arithmetic.

Two guards that nothing can currently trip
------------------------------------------

Fault injection proved both inert, and both are kept deliberately rather than
deleted, so the reasons are recorded here.

The **kind filter** in :meth:`Figure._of_kind` never excludes anything,
because the index is **bipartite**: a :class:`JoinLine` reads points, a
:class:`Crossing` reads lines, and a free node reads nothing, so every edge
runs point-to-line. The filter is what makes :meth:`Figure.points_on` and
:meth:`Figure.lines_through` correct *by construction* rather than by
accident, and the day a node is built from its own kind — the polar of a line,
say — it is the only thing standing between those two readings and nonsense.
``test_the_index_is_bipartite`` records the fact.

Clearing the **value cache** in :meth:`Figure._reindex` likewise cannot
currently matter: adding a node cannot change an existing node's value, and
removing one is refused while anything reads it, so no cached value can go
stale. It is a guard for the drag that phase 1 still owes — a free point whose
``x`` and ``y`` a mutation writes — and the day that lands, forgetting it
would be a silent wrong answer rather than a crash. The memo itself is not
inert: it is what keeps evaluating a diamond-shaped graph linear in its depth
rather than exponential.

Undefined
---------

A node keeps its identity when its definition stops holding — the crossing of
two lines that have become one line, a line through two points that have
become one point. :meth:`Figure.point` and :meth:`Figure.line` answer None
there, as ``Anchor.position()`` does in the canvas, and the answer cascades:
anything built on an undefined node is undefined too.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from prism.model.geometry import (
    Degenerate,
    Line,
    Point,
    ideal_point,
    join,
    meet,
    point_at,
)

__all__ = [
    "Crossing",
    "Figure",
    "FreePoint",
    "IdealPoint",
    "JoinLine",
]


@dataclass(frozen=True, slots=True)
class FreePoint:
    """A point at a place nothing else decides. A drag writes ``x`` and ``y``."""

    x: float
    y: float

    #: Which of the two filtered readings of the index this node answers to.
    kind = "point"

    def incident_to(self) -> tuple:
        """Nothing: a free point is not recorded as being on anything."""
        return ()


@dataclass(frozen=True, slots=True)
class IdealPoint:
    """A point at infinity, held as the direction it stands for."""

    angle: float

    kind = "point"

    def incident_to(self) -> tuple:
        """Nothing. Every line running that way passes through it, but being
        *recorded* as through it is what :meth:`Figure.lines_through` reports,
        and a line says that for itself by being a :class:`JoinLine` onto it.
        """
        return ()


@dataclass(frozen=True, slots=True)
class JoinLine:
    """The line through two points, named by their ids."""

    first: int
    second: int

    kind = "line"

    def incident_to(self) -> tuple:
        """Its two points, which it passes through by construction."""
        return (self.first, self.second)


@dataclass(frozen=True, slots=True)
class Crossing:
    """The point where two lines cross, named by their ids.

    One of these exists only because someone asked for it. Every *other* pair
    of lines crosses too, and :meth:`Figure.crossings_of` reports those
    without making nodes of them.
    """

    first: int
    second: int

    kind = "point"

    def incident_to(self) -> tuple:
        """Its two lines, which it lies on by construction."""
        return (self.first, self.second)


class Figure:
    """Points and lines with identity, and the relations between them."""

    def __init__(self) -> None:
        self._nodes: dict[int, object] = {}
        self._touching: dict[int, dict[int, None]] = {}
        self._values: dict[int, object] = {}
        self._seq = 0

    # --- adding ------------------------------------------------------

    def add_point(self, x: float, y: float) -> int:
        """Add a free point at a place, in the plane's own coordinates.

        Args:
            x: Distance along from the centre.
            y: Distance up from the centre.

        Returns:
            int: The new node's id.
        """
        return self._add(FreePoint(float(x), float(y)))

    def add_ideal_point(self, radians: float) -> int:
        """Add a point at infinity, given as a direction in radians.

        Args:
            radians: The direction, counter-clockwise from the horizon.

        Returns:
            int: The new node's id.
        """
        return self._add(IdealPoint(float(radians)))

    def add_ideal_point_degrees(self, degrees: float) -> int:
        """Add a point at infinity, given as a direction in degrees.

        Args:
            degrees: The direction, counter-clockwise from the horizon.

        Returns:
            int: The new node's id.
        """
        return self._add(IdealPoint(math.radians(degrees)))

    def add_line(self, first: int, second: int) -> int:
        """Add the line through two points.

        Args:
            first: A point's id.
            second: Another point's id.

        Returns:
            int: The new node's id.

        Raises:
            KeyError: If either id is unknown.
            TypeError: If either id names a line.
            ValueError: If the two ids are the same.
        """
        self._expect(first, "point")
        self._expect(second, "point")
        if first == second:
            raise ValueError(
                f"A line needs two points and {first} is one point named "
                f"twice. Every line through a point passes through it."
            )
        return self._add(JoinLine(first, second))

    def add_crossing(self, first: int, second: int) -> int:
        """Add the point where two lines cross, as a node with an id.

        Only worth doing for a crossing something will be built on, labelled or
        named. :meth:`crossings_of` reports every other crossing of a line
        without any node existing for it.

        Args:
            first: A line's id.
            second: Another line's id.

        Returns:
            int: The new node's id.

        Raises:
            KeyError: If either id is unknown.
            TypeError: If either id names a point.
            ValueError: If the two ids are the same.
        """
        self._expect(first, "line")
        self._expect(second, "line")
        if first == second:
            raise ValueError(
                f"A crossing needs two lines and {first} is one line named "
                f"twice. A line crosses itself at every one of its points."
            )
        return self._add(Crossing(first, second))

    def _add(self, node: object) -> int:
        """Give a node the next id, file it, and rebuild the index."""
        self._seq += 1
        self._nodes[self._seq] = node
        self._reindex()
        return self._seq

    def remove(self, nid: int) -> None:
        """Take a node out, once nothing is built on it.

        Args:
            nid: The node's id.

        Raises:
            KeyError: If the id is unknown.
            ValueError: If anything in the figure reads this node. What reads
                it is what the index already says touches it — so this needs no
                second pass over the figure.
        """
        self._expect(nid, None)
        held = [other for other in self._touching[nid]
                if nid in self._nodes[other].incident_to()]
        if held:
            raise ValueError(
                f"{self._name(nid)} still carries {sorted(held)}. Remove "
                f"those first."
            )
        del self._nodes[nid]
        self._reindex()

    # --- reading the geometry ----------------------------------------

    def point(self, nid: int) -> Point | None:
        """What point a node evaluates to.

        Args:
            nid: A point node's id.

        Returns:
            Point | None: The point, or None if its definition does not
                currently hold — see the module docstring on undefined.

        Raises:
            KeyError: If the id is unknown.
            TypeError: If the id names a line.
        """
        self._expect(nid, "point")
        return self._value(nid)

    def line(self, nid: int) -> Line | None:
        """What line a node evaluates to.

        Args:
            nid: A line node's id.

        Returns:
            Line | None: The line, or None if its definition does not
                currently hold.

        Raises:
            KeyError: If the id is unknown.
            TypeError: If the id names a point.
        """
        self._expect(nid, "line")
        return self._value(nid)

    def _value(self, nid: int) -> object:
        """Evaluate a node, memoised until the next change."""
        if nid in self._values:
            return self._values[nid]
        node = self._nodes[nid]
        found: object
        if isinstance(node, FreePoint):
            found = point_at(node.x, node.y)
        elif isinstance(node, IdealPoint):
            found = ideal_point(node.angle)
        else:
            one, two = (self._value(ref) for ref in node.incident_to())
            if one is None or two is None:
                found = None                      # the cascade
            else:
                try:
                    found = (join if isinstance(node, JoinLine) else meet)(one, two)
                except Degenerate:
                    found = None
        self._values[nid] = found
        return found

    # --- reading the relations ---------------------------------------

    def points(self) -> tuple:
        """Every point node's id, in the order they were added."""
        return tuple(nid for nid, node in self._nodes.items()
                     if node.kind == "point")

    def lines(self) -> tuple:
        """Every line node's id, in the order they were added."""
        return tuple(nid for nid, node in self._nodes.items()
                     if node.kind == "line")

    def points_on(self, line: int) -> tuple:
        """Every point recorded as lying on a line, in the order they were added.

        *Recorded*, not numeric: a point that merely happens to fall on the
        line is not on it, exactly as the canvas' ``lines_through`` has it. So
        this is the two points a :class:`JoinLine` was built from, plus any
        :class:`Crossing` node naming it.

        Args:
            line: A line node's id.

        Returns:
            tuple: The point ids.

        Raises:
            KeyError: If the id is unknown.
            TypeError: If the id names a point.
        """
        self._expect(line, "line")
        return self._of_kind(line, "point")

    def lines_through(self, point: int) -> tuple:
        """Every line recorded as passing through a point, in the order added.

        The dual of :meth:`points_on`, and the same index read the other way.

        Args:
            point: A point node's id.

        Returns:
            tuple: The line ids.

        Raises:
            KeyError: If the id is unknown.
            TypeError: If the id names a line.
        """
        self._expect(point, "point")
        return self._of_kind(point, "line")

    def is_on(self, point: int, line: int) -> bool:
        """Whether a point is recorded as lying on a line.

        One dictionary lookup, and symmetric by construction: this cannot
        disagree with :meth:`points_on` or :meth:`lines_through`.

        Args:
            point: A point node's id.
            line: A line node's id.

        Returns:
            bool: Whether the figure records the relation.

        Raises:
            KeyError: If either id is unknown.
            TypeError: If either id names the wrong kind.
        """
        self._expect(point, "point")
        self._expect(line, "line")
        return line in self._touching[point]

    def crossings_of(self, line: int) -> tuple:
        """Where a line crosses each other line in the figure.

        Exactly one entry per other line, with no exceptions — two distinct
        lines of the projective plane meet at exactly one point, parallels
        included, where the crossing is an ideal point. The entries are
        ``(other line's id, the crossing)``, in id order.

        The crossings are computed here rather than stored; the module
        docstring has the measurements. A crossing worth building on is
        promoted to a node with :meth:`add_crossing`, which then also appears
        in :meth:`points_on`.

        Args:
            line: A line node's id.

        Returns:
            tuple: One ``(int, Point | None)`` pair per other line. The point
                is None when there is no single crossing to give: either line
                undefined, or the two being the same line, which cross at
                every one of their points rather than at one.

        Raises:
            KeyError: If the id is unknown.
            TypeError: If the id names a point.
        """
        mine = self.line(line)
        found = []
        for other in self.lines():
            if other == line:
                continue
            theirs = self._value(other)
            if mine is None or theirs is None:
                found.append((other, None))
                continue
            try:
                found.append((other, meet(mine, theirs)))
            except Degenerate:
                found.append((other, None))
        return tuple(found)

    # --- the index ---------------------------------------------------

    def _reindex(self) -> None:
        """Rebuild both directions of incidence, and drop the value cache.

        Whole rather than patched: see the module docstring.
        """
        self._touching = {nid: {} for nid in self._nodes}
        for nid, node in self._nodes.items():
            for other in node.incident_to():
                self._touching[nid][other] = None
                self._touching[other][nid] = None
        self._values.clear()

    def _of_kind(self, nid: int, kind: str) -> tuple:
        """The nodes touching this one that are points, or that are lines."""
        return tuple(sorted(other for other in self._touching[nid]
                            if self._nodes[other].kind == kind))

    # --- housekeeping ------------------------------------------------

    def _expect(self, nid: int, kind: str | None) -> None:
        """Check an id is known, and names the kind of thing wanted."""
        if nid not in self._nodes:
            raise KeyError(f"No node {nid!r} in this figure.")
        if kind is not None and self._nodes[nid].kind != kind:
            raise TypeError(
                f"{self._name(nid)} is a {self._nodes[nid].kind}, and a "
                f"{kind} was wanted."
            )

    def _name(self, nid: int) -> str:
        """A node for an error message: its id and what sort it is."""
        return f"{type(self._nodes[nid]).__name__} {nid}"

    def __len__(self) -> int:
        """How many nodes the figure holds."""
        return len(self._nodes)

    def __repr__(self) -> str:
        """The counts.

        Returns:
            str: ``Figure(4 points, 6 lines)``.
        """
        return (f"Figure({len(self.points())} points, "
                f"{len(self.lines())} lines)")
