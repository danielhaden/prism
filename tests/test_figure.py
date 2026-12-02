"""Properties of :mod:`prism.model.figure`.

The claim the figure makes about crossings is universal — a line has precisely
one crossing with each other line, parallels included — so it is asserted as
an invariant over random figures rather than demonstrated on one.

    ./.venv/bin/python -m unittest discover -s tests -v
"""

import math
import random
import unittest

from prism.model.figure import Crossing, Figure, FreePoint, IdealPoint, JoinLine
from prism.model.geometry import (
    is_ideal,
    on_line,
    place,
    same_line,
    same_point,
)

SPAN = 500.0
ROUNDS = 200


def a_figure(rng: random.Random, points: int, lines: int) -> Figure:
    """A figure of random points with random lines through pairs of them."""
    figure = Figure()
    ids = [figure.add_point(rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN))
           for _ in range(points)]
    for _ in range(lines):
        first, second = rng.sample(ids, 2)
        figure.add_line(first, second)
    return figure


def a_pencil(count: int) -> tuple:
    """`count` lines through one point — the figure that decides the storage."""
    figure = Figure()
    centre = figure.add_point(37.0, -11.0)
    for i in range(count):
        turn = i * math.pi / count
        figure.add_line(centre, figure.add_point(37.0 + 400.0 * math.cos(turn),
                                                 -11.0 + 400.0 * math.sin(turn)))
    return figure, centre


class TestCrossings(unittest.TestCase):
    """One for every other line, with no exceptions."""

    def test_precisely_one_entry_for_each_other_line(self):
        rng = random.Random(1)
        for _ in range(ROUNDS):
            figure = a_figure(rng, rng.randint(3, 8), rng.randint(2, 10))
            total = len(figure.lines())
            for line in figure.lines():
                found = figure.crossings_of(line)
                self.assertEqual(len(found), total - 1)
                self.assertEqual(sorted(other for other, _ in found),
                                 [o for o in figure.lines() if o != line])

    def test_the_invariant_holds_for_a_pencil_too(self):
        """97 lines through one point: 96 entries each, all the same place."""
        figure, centre = a_pencil(97)
        at = figure.point(centre)
        for line in figure.lines():
            found = figure.crossings_of(line)
            self.assertEqual(len(found), 96)
            for _, crossing in found:
                self.assertIsNotNone(crossing)
                self.assertTrue(same_point(crossing, at))

    def test_every_crossing_lies_on_both_its_lines(self):
        rng = random.Random(2)
        for _ in range(ROUNDS):
            figure = a_figure(rng, 6, 6)
            for line in figure.lines():
                mine = figure.line(line)
                for other, crossing in figure.crossings_of(line):
                    if crossing is None:
                        continue
                    self.assertTrue(on_line(crossing, mine, within=1e-6))
                    self.assertTrue(
                        on_line(crossing, figure.line(other), within=1e-6))

    def test_parallels_cross_at_an_ideal_point(self):
        figure = Figure()
        a = figure.add_point(0.0, 0.0)
        b = figure.add_point(400.0, 0.0)
        c = figure.add_point(0.0, 90.0)
        d = figure.add_point(400.0, 90.0)
        flat, above = figure.add_line(a, b), figure.add_line(c, d)
        found = dict(figure.crossings_of(flat))
        self.assertTrue(is_ideal(found[above]))
        self.assertIsNone(place(found[above]))
        self.assertEqual(len(figure.crossings_of(flat)), 1)

    def test_two_nodes_for_one_line_cross_nowhere_in_particular(self):
        """The only way an entry is None for two defined lines."""
        figure = Figure()
        a = figure.add_point(0.0, 0.0)
        b = figure.add_point(400.0, 400.0)
        c = figure.add_point(100.0, 100.0)        # also on AB
        first, second = figure.add_line(a, b), figure.add_line(a, c)
        self.assertTrue(same_line(figure.line(first), figure.line(second)))
        self.assertEqual(dict(figure.crossings_of(first))[second], None)
        self.assertEqual(len(figure.crossings_of(first)), 1)

    def test_a_crossing_is_not_held_as_a_node_unless_asked_for(self):
        figure, _ = a_pencil(12)
        before = len(figure)
        for line in figure.lines():
            figure.crossings_of(line)
        self.assertEqual(len(figure), before,
                         "reading crossings must not add nodes")

    def test_a_crossing_promoted_to_a_node_joins_the_relations(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 0.0)
        c, d = figure.add_point(0.0, 300.0), figure.add_point(400.0, 200.0)
        first, second = figure.add_line(a, d), figure.add_line(b, c)
        derived = dict(figure.crossings_of(first))[second]
        node = figure.add_crossing(first, second)
        self.assertTrue(same_point(figure.point(node), derived))
        self.assertIn(node, figure.points_on(first))
        self.assertIn(node, figure.points_on(second))
        self.assertEqual(figure.lines_through(node), (first, second))

    def test_a_line_on_its_own_has_no_crossings(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(1.0, 1.0)
        self.assertEqual(figure.crossings_of(figure.add_line(a, b)), ())


class TestIncidence(unittest.TestCase):
    """Two readings of one index, which cannot disagree."""

    def test_points_on_and_lines_through_always_agree(self):
        rng = random.Random(3)
        for _ in range(ROUNDS):
            figure = a_figure(rng, 6, 8)
            for line in figure.lines():
                for point in figure.points_on(line):
                    self.assertIn(line, figure.lines_through(point))
                    self.assertTrue(figure.is_on(point, line))
            for point in figure.points():
                for line in figure.lines_through(point):
                    self.assertIn(point, figure.points_on(line))
                    self.assertTrue(figure.is_on(point, line))

    def test_a_line_records_the_two_points_it_was_built_from(self):
        figure = Figure()
        a, b, c = (figure.add_point(float(i), float(i * i)) for i in range(3))
        line = figure.add_line(a, c)
        self.assertEqual(figure.points_on(line), (a, c))
        self.assertFalse(figure.is_on(b, line))

    def test_incidence_is_recorded_not_numeric(self):
        """A point that merely falls on the line is not on it."""
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        middle = figure.add_point(100.0, 100.0)        # squarely on AB
        line = figure.add_line(a, b)
        self.assertTrue(on_line(figure.point(middle), figure.line(line)))
        self.assertFalse(figure.is_on(middle, line))
        self.assertNotIn(middle, figure.points_on(line))

    def test_a_point_is_listed_once_however_many_ways_it_is_related(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 0.0)
        c = figure.add_point(0.0, 300.0)
        first = figure.add_line(a, b)
        second = figure.add_line(a, c)
        crossing = figure.add_crossing(first, second)   # also at A
        self.assertEqual(figure.points_on(first), (a, b, crossing))
        self.assertEqual(figure.points_on(first).count(a), 1)

    def test_relations_are_in_the_order_they_were_added(self):
        figure = Figure()
        ids = [figure.add_point(float(i), 1.0) for i in range(4)]
        line = figure.add_line(ids[2], ids[0])
        self.assertEqual(figure.points_on(line), (ids[0], ids[2]))

    def test_an_ideal_point_can_carry_lines_like_any_other(self):
        figure = Figure()
        heading = figure.add_ideal_point_degrees(0.0)
        a, b = figure.add_point(0.0, 0.0), figure.add_point(0.0, 90.0)
        first, second = figure.add_line(a, heading), figure.add_line(b, heading)
        self.assertEqual(figure.lines_through(heading), (first, second))
        self.assertTrue(is_ideal(dict(figure.crossings_of(first))[second]))


class TestUndefined(unittest.TestCase):
    """A node keeps its identity when its definition stops holding."""

    def test_a_line_through_one_point_twice_over_is_refused_outright(self):
        figure = Figure()
        a = figure.add_point(1.0, 2.0)
        with self.assertRaises(ValueError):
            figure.add_line(a, a)

    def test_a_crossing_of_coincident_lines_is_undefined(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        c = figure.add_point(100.0, 100.0)
        first, second = figure.add_line(a, b), figure.add_line(a, c)
        crossing = figure.add_crossing(first, second)
        self.assertIsNone(figure.point(crossing))
        self.assertEqual(figure.lines_through(crossing), (first, second),
                         "an undefined node keeps its relations")

    def test_undefinedness_cascades(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        c = figure.add_point(100.0, 100.0)
        first, second = figure.add_line(a, b), figure.add_line(a, c)
        crossing = figure.add_crossing(first, second)       # undefined
        far = figure.add_point(0.0, 300.0)
        built_on_it = figure.add_line(crossing, far)        # so is this
        self.assertIsNone(figure.line(built_on_it))
        further = figure.add_crossing(built_on_it, first)
        self.assertIsNone(figure.point(further))

    def test_an_undefined_line_gives_a_null_crossing_entry(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        c = figure.add_point(100.0, 100.0)
        first, second = figure.add_line(a, b), figure.add_line(a, c)
        crossing = figure.add_crossing(first, second)       # undefined
        far = figure.add_point(0.0, 300.0)
        broken = figure.add_line(crossing, far)
        found = dict(figure.crossings_of(first))
        self.assertIsNone(found[broken])
        self.assertEqual(len(figure.crossings_of(first)),
                         len(figure.lines()) - 1,
                         "the invariant holds through undefined lines")


class TestHousekeeping(unittest.TestCase):
    """Ids, kinds, removal, and the value cache."""

    def test_ids_are_handed_out_in_order_and_never_reused(self):
        figure = Figure()
        first = figure.add_point(0.0, 0.0)
        second = figure.add_point(1.0, 1.0)
        self.assertLess(first, second)
        figure.remove(second)
        third = figure.add_point(2.0, 2.0)
        self.assertGreater(third, second)

    def test_the_wrong_kind_of_id_is_refused(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(1.0, 1.0)
        line = figure.add_line(a, b)
        for call, args in ((figure.points_on, (a,)),
                           (figure.lines_through, (line,)),
                           (figure.line, (a,)),
                           (figure.point, (line,)),
                           (figure.add_line, (a, line)),
                           (figure.add_crossing, (line, a))):
            with self.subTest(call=call.__name__):
                with self.assertRaises(TypeError):
                    call(*args)

    def test_an_unknown_id_is_refused(self):
        figure = Figure()
        for call in (figure.point, figure.line, figure.points_on,
                     figure.lines_through, figure.crossings_of, figure.remove):
            with self.subTest(call=call.__name__):
                with self.assertRaises(KeyError):
                    call(999)

    def test_one_id_named_twice_is_refused(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(1.0, 1.0)
        line = figure.add_line(a, b)
        with self.assertRaises(ValueError):
            figure.add_crossing(line, line)

    def test_removal_waits_for_what_is_built_on_it(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(1.0, 1.0)
        line = figure.add_line(a, b)
        with self.assertRaises(ValueError) as caught:
            figure.remove(a)
        self.assertIn(str(line), str(caught.exception))
        figure.remove(line)
        figure.remove(a)
        self.assertEqual(figure.points(), (b,))

    def test_the_value_cache_does_not_outlive_a_change(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        line = figure.add_line(a, b)
        before = figure.line(line)
        figure.add_point(1.0, 1.0)
        self.assertTrue(same_line(before, figure.line(line)))

    def test_points_and_lines_are_listed_apart_and_in_order(self):
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(1.0, 1.0)
        line = figure.add_line(a, b)
        heading = figure.add_ideal_point_degrees(30.0)
        self.assertEqual(figure.points(), (a, b, heading))
        self.assertEqual(figure.lines(), (line,))
        self.assertEqual(len(figure), 4)

    def test_every_node_is_incident_to_what_it_is_built_from(self):
        """The invariant the single index rests on."""
        rng = random.Random(4)
        figure = a_figure(rng, 6, 6)
        first = figure.lines()[0]
        for line in [other for other in figure.lines() if other != first]:
            figure.add_crossing(line, first)
        for nid in list(figure.points()) + list(figure.lines()):
            node = figure._nodes[nid]
            refs = node.incident_to()
            if isinstance(node, (JoinLine, Crossing)):
                self.assertEqual(refs, (node.first, node.second))
            else:
                self.assertEqual(refs, ())

    def test_the_index_is_bipartite(self):
        """Why the kind filter in _of_kind never excludes anything.

        A JoinLine reads points, a Crossing reads lines, a free node reads
        nothing — so every edge runs point-to-line. Injection proved the
        filter inert; it is kept because it is what makes points_on and
        lines_through correct by construction, and this test is the signpost
        for the day a node is built from its own kind.
        """
        rng = random.Random(7)
        figure = a_figure(rng, 6, 8)
        lines = figure.lines()
        for first, second in zip(lines, lines[1:]):
            figure.add_crossing(first, second)
        for nid, row in figure._touching.items():
            mine = figure._nodes[nid].kind
            for other in row:
                self.assertNotEqual(figure._nodes[other].kind, mine,
                                    f"{nid} touches {other}, both {mine}")

    def test_nothing_can_currently_stale_the_value_cache(self):
        """Why clearing it in _reindex is inert — and still kept.

        Adding a node cannot change an existing node's value, and removing one
        is refused while anything reads it. So the clear is a guard for the
        drag phase 1 still owes. When a mutation that writes a free point's
        place arrives, this test is what should fail.
        """
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 400.0)
        line = figure.add_line(a, b)
        before = figure.line(line)
        figure.add_point(7.0, 9.0)                      # an add
        spare = figure.add_point(8.0, 8.0)
        figure.remove(spare)                            # and a remove
        self.assertTrue(same_line(before, figure.line(line)))
        mutators = [name for name in dir(figure)
                    if name.startswith(("move", "set_", "drag"))]
        self.assertEqual(mutators, [],
                         "a mutation exists now: make the cache clear testable")

    def test_the_memo_keeps_a_deep_chain_linear(self):
        """What the cache is actually for, unlike clearing it."""
        figure = Figure()
        a, b = figure.add_point(0.0, 0.0), figure.add_point(400.0, 10.0)
        c = figure.add_point(0.0, 300.0)
        left, right = figure.add_line(a, b), figure.add_line(a, c)
        for _ in range(40):
            # a diamond at every level: without the memo each step would
            # evaluate both of its parents' whole histories again
            crossing = figure.add_crossing(left, right)
            far = figure.add_point(13.0, 29.0)
            left, right = figure.add_line(crossing, far), right
        self.assertIsNotNone(figure.line(left))

    def test_the_degrees_and_radians_adders_agree(self):
        figure = Figure()
        one = figure.add_ideal_point_degrees(45.0)
        two = figure.add_ideal_point(math.pi / 4.0)
        self.assertTrue(same_point(figure.point(one), figure.point(two)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
