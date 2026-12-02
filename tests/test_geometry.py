"""Properties of :mod:`prism.model.geometry`, and theorems it has to satisfy.

Properties rather than examples, because the module's claims are universal:
a join holds both its points *whatever* the points, incidence survives *every*
projective transform, parallels meet at infinity *always*. Where a single
figure is used it is a theorem — Desargues, Pappus, Coxeter 4.31 — and the
figure is checked to the bit, not to the eye.

The module imports no Qt, so neither does this::

    ./.venv/bin/python -m unittest discover -s tests -v
"""

import math
import random
import unittest
from fractions import Fraction

from prism.model.geometry import (
    CONCURRENT_EPS,
    IDEAL_LINE,
    TURN,
    Degenerate,
    Line,
    Point,
    collinear,
    collinearity,
    concurrence,
    concurrent,
    direction_angle,
    direction_of,
    distance,
    ideal_point,
    ideal_point_degrees,
    is_ideal,
    join,
    meet,
    on_line,
    parallel,
    parallelism,
    place,
    point_at,
    rescaled,
    same_line,
    same_point,
    separation,
)

#: Figures are generated in this span of coordinates, about the size of the
#: canvas' default visible area.
SPAN = 500.0

#: How many random figures each property is asked of.
ROUNDS = 2000


def a_point(rng: random.Random) -> Point:
    """A random ordinary point in the usual span."""
    return Point.at(rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN))


def a_line(rng: random.Random) -> Line:
    """A random line, as the join of two random points."""
    return join(a_point(rng), a_point(rng))


def to_triple(p: Point) -> tuple:
    """A point as homogeneous coordinates, for matrix work.

    The conversion a projectivity written as a 3x3 matrix would need. Prism
    keeps the *relation* rather than the matrix — a perspectivity draws a join
    and takes a crossing — so nothing in the app needs this; the transform
    properties below do.
    """
    if p.x is None:
        return (math.cos(p.angle), math.sin(p.angle), 0.0)
    return (p.x, p.y, 1.0)


def from_triple(triple: tuple) -> Point:
    """Homogeneous coordinates back to a point, ideal when the weight is zero."""
    x, y, w = triple
    if w == 0.0:
        return Point.ideal(math.atan2(y, x))
    return Point.at(x / w, y / w)


def matrix_times(m: tuple, triple: tuple) -> tuple:
    """A 3x3 matrix applied to a triple."""
    return tuple(sum(m[r][c] * triple[c] for c in range(3)) for r in range(3))


def inverse_transpose(m: tuple) -> tuple:
    """The inverse transpose of a 3x3 matrix, which is how lines transform.

    A projective map sends points by ``M`` and lines by ``(M**-1).T``, which is
    exactly what keeps incidence: ``(M**-1).T l · M p == l · p``.
    """
    (a, b, c), (d, e, f), (g, h, i) = m
    cof = (
        (e * i - f * h, f * g - d * i, d * h - e * g),
        (c * h - b * i, a * i - c * g, b * g - a * h),
        (b * f - c * e, c * d - a * f, a * e - b * d),
    )
    det = a * cof[0][0] + b * cof[0][1] + c * cof[0][2]
    return tuple(tuple(x / det for x in row) for row in cof)


def a_transform(rng: random.Random) -> tuple:
    """A random projective transform that is comfortably invertible."""
    while True:
        m = tuple(
            tuple(rng.uniform(-2.0, 2.0) for _ in range(3)) for _ in range(3)
        )
        (a, b, c), (d, e, f), (g, h, i) = m
        det = (a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g))
        if abs(det) > 0.25:
            return m


def whole_triple_sine(first: Line, second: Line) -> float:
    """The test same_line deliberately does not use. See its docstring."""
    def norm(t):
        return math.sqrt(sum(c * c for c in t))
    a, b = first._triple(), second._triple()
    product = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
               a[0] * b[1] - a[1] * b[0])
    return norm(product) / (norm(a) * norm(b))


class TestTheRepresentation(unittest.TestCase):
    """What a point is, and the invariants the constructor keeps."""

    def test_a_point_is_either_placed_or_ideal(self):
        for half in ((3.0, None), (None, 4.0)):
            with self.subTest(half=half):
                with self.assertRaises(ValueError):
                    Point(*half)

    def test_a_bearing_is_derived_and_cannot_lie(self):
        """Whatever angle is passed for a placed point is overwritten."""
        for claimed in (0.0, 1.0, -5.0, 99.0):
            with self.subTest(claimed=claimed):
                p = Point(3.0, 4.0, claimed)
                self.assertAlmostEqual(p.angle, math.atan2(4.0, 3.0), places=15)

    def test_a_bearing_runs_to_a_full_turn_and_keeps_its_side(self):
        rng = random.Random(21)
        for _ in range(ROUNDS):
            p = a_point(rng)
            self.assertTrue(0.0 <= p.angle < TURN, p.angle)
        here, opposite = Point.at(3.0, 4.0), Point.at(-3.0, -4.0)
        self.assertFalse(same_point(here, opposite))
        self.assertAlmostEqual(abs(here.angle - opposite.angle), math.pi,
                               places=12)

    def test_a_direction_folds_at_half_a_turn_and_has_no_side(self):
        rng = random.Random(22)
        for _ in range(ROUNDS):
            p = Point.ideal(rng.uniform(-20.0, 20.0))
            self.assertTrue(0.0 <= p.angle < math.pi, p.angle)
        self.assertTrue(same_point(Point.ideal(0.0), Point.ideal(math.pi)))
        self.assertTrue(same_point(Point.ideal(0.3), Point.ideal(0.3 + math.pi)))

    def test_the_representation_is_canonical(self):
        """One triple per point, so there is nothing to rescale."""
        rng = random.Random(23)
        for _ in range(ROUNDS):
            x, y = rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN)
            one, two = Point.at(x, y), Point(x, y, 7.0)
            self.assertEqual((one.x, one.y, one.angle),
                             (two.x, two.y, two.angle))

    def test_a_line_is_still_given_up_to_scale(self):
        self.assertTrue(same_line(Line(1.0, -1.0, 0.0), Line(-2.0, 2.0, 0.0)))
        self.assertEqual(rescaled(Line(-2.0, 2.0, 0.0))._triple(),
                         (-1.0, 1.0, 0.0))
        self.assertEqual(rescaled(Line(1.0, -1.0, 0.0))._triple(),
                         (1.0, -1.0, 0.0))

    def test_place_is_the_null_an_ideal_point_has_no_answer_for(self):
        self.assertEqual(place(Point.at(3.0, 4.0)), (3.0, 4.0))
        self.assertIsNone(place(Point.ideal(1.0)))

    def test_the_centre_has_no_bearing_and_zero_stands_in(self):
        self.assertEqual(Point.at(0.0, 0.0).angle, 0.0)


class TestTheConstructors(unittest.TestCase):
    """The two ways of naming a point, and what each refuses."""

    def test_a_place_in_absolute_coordinates(self):
        rng = random.Random(28)
        for _ in range(ROUNDS):
            x, y = rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN)
            p = point_at(x, y)
            self.assertEqual(place(p), (x, y))
            self.assertFalse(is_ideal(p))
            self.assertAlmostEqual(p.angle, math.atan2(y, x) % TURN, places=15)

    def test_a_direction_in_radians_and_in_degrees(self):
        for degrees in (0.0, 1.0, 30.0, 45.0, 89.9, 120.0, 179.0):
            with self.subTest(degrees=degrees):
                self.assertTrue(same_point(ideal_point_degrees(degrees),
                                           ideal_point(math.radians(degrees))))

    def test_degrees_fold_at_a_straight_angle(self):
        """A direction has no side, so 225 and 45 name one point."""
        for degrees, folded in ((180.0, 0.0), (225.0, 45.0), (-45.0, 135.0),
                                (360.0, 0.0), (540.0, 0.0)):
            with self.subTest(degrees=degrees):
                self.assertTrue(same_point(ideal_point_degrees(degrees),
                                           ideal_point_degrees(folded)))
                self.assertTrue(0.0 <= ideal_point_degrees(degrees).angle
                                < math.pi)

    def test_the_functions_and_the_classmethods_agree(self):
        rng = random.Random(29)
        for _ in range(ROUNDS):
            x, y = rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN)
            self.assertEqual(place(point_at(x, y)), place(Point.at(x, y)))
            radians = rng.uniform(-10.0, 10.0)
            self.assertEqual(ideal_point(radians).angle,
                             Point.ideal(radians).angle)

    def test_an_infinite_coordinate_is_not_a_point_at_infinity(self):
        """The mistake this pair of functions invites, refused with a pointer."""
        for bad in ((math.inf, 0.0), (0.0, -math.inf), (math.nan, 1.0),
                    (1.0, math.nan), (math.inf, math.inf)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as caught:
                    point_at(*bad)
                self.assertIn("ideal_point", str(caught.exception))

    def test_a_direction_has_to_be_a_number(self):
        for bad in (math.inf, -math.inf, math.nan):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    ideal_point(bad)
                with self.assertRaises(ValueError):
                    ideal_point_degrees(bad)

    def test_a_direction_joins_a_place_into_a_line_running_that_way(self):
        """What the two constructors are for, used together."""
        line = join(point_at(3.0, 4.0), ideal_point_degrees(0.0))
        self.assertTrue(on_line(point_at(3.0, 4.0), line))
        self.assertTrue(on_line(point_at(-500.0, 4.0), line))
        self.assertFalse(on_line(point_at(3.0, 5.0), line))
        self.assertAlmostEqual(direction_angle(line), 0.0, places=12)

    def test_a_vertical_through_the_centre(self):
        line = join(point_at(0.0, 0.0), ideal_point_degrees(90.0))
        self.assertTrue(on_line(point_at(0.0, 1000.0), line))
        self.assertAlmostEqual(direction_angle(line), math.pi / 2.0, places=12)


class TestJoinAndMeet(unittest.TestCase):
    """The two operations, and the cases that None brings with it."""

    def test_a_join_holds_both_its_points(self):
        rng = random.Random(1)
        worst = 0.0
        for _ in range(ROUNDS):
            p, q = a_point(rng), a_point(rng)
            line = join(p, q)
            worst = max(worst, distance(p, line), distance(q, line))
        self.assertLess(worst, 1e-9, f"worst miss {worst:.3e}")

    def test_a_meet_lies_on_both_its_lines(self):
        rng = random.Random(2)
        worst = 0.0
        for _ in range(ROUNDS):
            first, second = a_line(rng), a_line(rng)
            crossing = meet(first, second)
            if is_ideal(crossing):
                continue
            worst = max(worst, distance(crossing, first), distance(crossing, second))
        self.assertLess(worst, 1e-9, f"worst miss {worst:.3e}")

    def test_a_place_joined_to_a_direction_runs_that_way(self):
        rng = random.Random(24)
        worst_miss, worst_turn = 0.0, 0.0
        for _ in range(ROUNDS):
            p = a_point(rng)
            heading = Point.ideal(rng.uniform(0.0, math.pi))
            line = join(p, heading)
            worst_miss = max(worst_miss, distance(p, line))
            worst_turn = max(worst_turn,
                             abs(math.sin(direction_angle(line) - heading.angle)))
        self.assertLess(worst_miss, 1e-9, f"worst miss {worst_miss:.3e}")
        self.assertLess(worst_turn, 1e-12, f"worst turn {worst_turn:.3e}")

    def test_two_directions_join_to_the_ideal_line(self):
        self.assertTrue(same_line(join(Point.ideal(0.0), Point.ideal(1.0)),
                                  IDEAL_LINE))

    def test_the_meet_of_two_joins_is_their_shared_point(self):
        rng = random.Random(4)
        worst = 0.0
        for _ in range(ROUNDS):
            shared, p, q = a_point(rng), a_point(rng), a_point(rng)
            found = meet(join(shared, p), join(shared, q))
            worst = max(worst, separation(found, shared))
        self.assertLess(worst, 1e-6, f"worst drift {worst:.3e}")

    def test_order_does_not_matter(self):
        rng = random.Random(5)
        for _ in range(ROUNDS):
            p, q = a_point(rng), a_point(rng)
            self.assertTrue(same_line(join(p, q), join(q, p)))
            first, second = a_line(rng), a_line(rng)
            self.assertTrue(same_point(meet(first, second), meet(second, first)))


class TestDegeneracy(unittest.TestCase):
    """One node named twice is refused, exactly, with no tolerance."""

    def test_a_point_joined_to_itself(self):
        with self.assertRaises(Degenerate):
            join(Point.at(3.0, 4.0), Point.at(3.0, 4.0))

    def test_a_direction_joined_to_itself(self):
        """Not an exact test, and it cannot be: the fold rounds.

        ``Point.ideal(0.3 + pi)`` folds to 0.3 only to within a few bits, so
        joining it to ``Point.ideal(0.3)`` has to compare angles against
        PARALLEL_EPS. Over homogeneous coordinates the same case cancelled to
        exactly zero.
        """
        for other in (Point.ideal(0.3), Point.ideal(0.3 + math.pi)):
            with self.subTest(other=other):
                with self.assertRaises(Degenerate):
                    join(Point.ideal(0.3), other)
        gap = abs(Point.ideal(0.3 + math.pi).angle - 0.3)
        self.assertGreater(gap, 0.0, "the fold was expected to round")
        self.assertLess(gap, 1e-12)

    def test_two_different_directions_do_join(self):
        self.assertTrue(same_line(join(Point.ideal(0.3), Point.ideal(0.4)),
                                  IDEAL_LINE))

    def test_a_line_met_with_itself(self):
        for other in (Line(1.0, -1.0, 0.0), Line(-2.0, 2.0, 0.0)):
            with self.subTest(other=other):
                with self.assertRaises(Degenerate):
                    meet(Line(1.0, -1.0, 0.0), other)

    def test_the_ideal_line_met_with_itself(self):
        with self.assertRaises(Degenerate):
            meet(IDEAL_LINE, Line(0.0, 0.0, -4.0))

    def test_the_ideal_line_has_no_one_direction(self):
        with self.assertRaises(Degenerate):
            direction_of(IDEAL_LINE)

    def test_nearly_the_same_line_is_not_degenerate(self):
        """Left to the caller, which is the layer that knows the scale."""
        close = meet(Line(1.0, 0.0, 0.0), Line(1.0, 1e-12, 0.0))
        self.assertIsInstance(close, Point)


class TestNoEquality(unittest.TestCase):
    """The refusals that keep floats from being compared as values."""

    def test_points_refuse_comparison(self):
        with self.assertRaises(TypeError) as caught:
            Point.at(1.0, 2.0) == Point.at(1.0, 2.0)
        self.assertIn("same_point", str(caught.exception))

    def test_lines_refuse_comparison(self):
        with self.assertRaises(TypeError) as caught:
            Line(1.0, 2.0, 3.0) == Line(2.0, 4.0, 6.0)
        self.assertIn("same_line", str(caught.exception))

    def test_inequality_too(self):
        with self.assertRaises(TypeError):
            Point.at(1.0, 2.0) != Point.at(1.0, 2.0)

    def test_unhashable(self):
        for value in (Point.at(1.0, 2.0), Line(1.0, 2.0, 3.0)):
            with self.subTest(value=repr(value)):
                with self.assertRaises(TypeError):
                    {value}

    def test_immutable(self):
        with self.assertRaises(Exception):
            Point.at(1.0, 2.0).x = 9.0

    def test_two_routes_to_one_place_are_the_same_point_but_not_identical(self):
        """Why == stays refused even though the representation is canonical."""
        rng = random.Random(25)
        differing = 0
        for _ in range(ROUNDS):
            centre, p, q = a_point(rng), a_point(rng), a_point(rng)
            one = meet(join(centre, p), join(centre, q))
            if (one.x, one.y) != (centre.x, centre.y):
                differing += 1
            self.assertTrue(same_point(one, centre))
        self.assertGreater(differing, ROUNDS // 2,
                           "exact coordinates should usually differ")


class TestIdealPoints(unittest.TestCase):
    """Infinity, as a direction with no place."""

    def test_parallels_meet_at_an_ideal_point(self):
        rng = random.Random(6)
        for _ in range(ROUNDS):
            a, b = rng.uniform(-5, 5), rng.uniform(-5, 5)
            if a == 0.0 and b == 0.0:
                continue
            c, offset = rng.uniform(-SPAN, SPAN), rng.uniform(0.1, SPAN)
            first, second = Line(a, b, c), Line(a, b, c + offset)
            crossing = meet(first, second)
            self.assertTrue(is_ideal(crossing), f"{first!r} {second!r}")
            self.assertIsNone(place(crossing))
            self.assertTrue(parallel(first, second))

    def test_a_direction_lies_on_its_line_and_on_the_ideal_line(self):
        rng = random.Random(7)
        for _ in range(ROUNDS):
            line = a_line(rng)
            ideal = direction_of(line)
            self.assertTrue(is_ideal(ideal))
            self.assertTrue(on_line(ideal, line))
            self.assertTrue(on_line(ideal, IDEAL_LINE))

    def test_a_meets_direction_matches_the_lines(self):
        rng = random.Random(26)
        worst = 0.0
        for _ in range(ROUNDS):
            line = a_line(rng)
            ideal = direction_of(line)
            worst = max(worst, abs(math.sin(ideal.angle - direction_angle(line))))
        self.assertLess(worst, 1e-15, f"worst {worst:.3e}")

    def test_no_ordinary_point_is_on_the_ideal_line(self):
        rng = random.Random(8)
        for _ in range(ROUNDS):
            self.assertEqual(distance(a_point(rng), IDEAL_LINE), math.inf)
            self.assertFalse(on_line(a_point(rng), IDEAL_LINE))

    def test_the_ideal_line_gives_the_other_lines_direction_either_way_round(self):
        """The ideal line is parallel to everything, so it reaches that branch.

        Its own normal is (0, 0), so reading the direction off it would give
        atan2(0, 0) == 0 and claim every line runs along the horizon. The
        guard has to hold whichever argument it arrives in.
        """
        line = Line(1.0, -1.0, 0.0)          # 45 degrees
        for pair in ((line, IDEAL_LINE), (IDEAL_LINE, line)):
            with self.subTest(order=repr(pair)):
                found = meet(*pair)
                self.assertTrue(is_ideal(found))
                self.assertAlmostEqual(found.angle, math.pi / 4.0, places=12)

    def test_parallels_share_one_direction(self):
        first, second = Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)
        self.assertTrue(same_point(direction_of(first), direction_of(second)))

    def test_a_projectivity_carries_a_direction_to_a_place(self):
        """The case nulls have to survive, and the reason join branches."""
        centre = Point.at(0.0, 300.0)
        source, target = Line(0.0, 1.0, 0.0), Line(1.0, -1.0, -400.0)
        ideal = direction_of(source)
        image = meet(join(ideal, centre), target)
        self.assertFalse(is_ideal(image))
        self.assertAlmostEqual(image.x, 700.0, places=9)
        self.assertAlmostEqual(image.y, 300.0, places=9)
        back = meet(join(image, centre), source)
        self.assertTrue(same_point(back, ideal))


class TestDistanceAndPredicates(unittest.TestCase):
    """Distances in coordinate units, and the tests built on them."""

    def test_a_known_distance(self):
        # x - y - 7 = 0 passes 7/sqrt(2) from the centre.
        self.assertAlmostEqual(
            distance(Point.at(0.0, 0.0), Line(1.0, -1.0, -7.0)),
            7.0 / math.sqrt(2.0), places=12)

    def test_distance_does_not_depend_on_the_lines_scale(self):
        rng = random.Random(9)
        for _ in range(ROUNDS):
            p, line = a_point(rng), a_line(rng)
            scale = rng.choice([-7.0, -1.0, 0.5, 3.0])
            other = Line(line.a * scale, line.b * scale, line.c * scale)
            self.assertAlmostEqual(distance(p, line), distance(p, other),
                                   places=9)

    def test_distance_is_unsigned(self):
        """The projective plane is not orientable; there is no side."""
        line = Line(0.0, 1.0, 0.0)
        above, below = Point.at(0.0, 3.0), Point.at(0.0, -3.0)
        self.assertEqual(distance(above, line), distance(below, line))
        self.assertGreaterEqual(distance(above, line), 0.0)

    def test_an_ideal_point_is_infinitely_far_from_an_ordinary_line(self):
        self.assertEqual(distance(Point.ideal(0.0), Line(1.0, 0.0, -5.0)),
                         math.inf)

    def test_a_direction_is_on_its_line_but_at_no_distance_from_it(self):
        """An ideal point lies on the line yet is nowhere near it."""
        line = Line(1.0, -1.0, -7.0)
        self.assertTrue(on_line(direction_of(line), line))
        self.assertEqual(distance(direction_of(line), line), math.inf)

    def test_an_ideal_point_is_on_the_ideal_line_at_no_distance(self):
        self.assertTrue(on_line(Point.ideal(0.7), IDEAL_LINE))
        self.assertEqual(distance(Point.ideal(0.7), IDEAL_LINE), 0.0)

    def test_same_point_compares_places_and_directions(self):
        self.assertTrue(same_point(Point.at(1.0, 2.0), Point.at(1.0, 2.0)))
        self.assertFalse(same_point(Point.at(0.0, 0.0), Point.at(1.0, 0.0)))
        self.assertTrue(same_point(Point.ideal(0.25), Point.ideal(0.25)))
        self.assertFalse(same_point(Point.ideal(0.25), Point.ideal(1.25)))
        self.assertFalse(same_point(Point.ideal(0.25), Point.at(1.0, 1.0)))

    def test_same_line_separates_angle_from_offset(self):
        self.assertTrue(same_line(Line(1.0, -1.0, 0.0), Line(-2.0, 2.0, 0.0)))
        self.assertFalse(same_line(Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)))
        self.assertFalse(same_line(Line(1.0, 0.0, 0.0), Line(0.0, 1.0, 0.0)))
        self.assertTrue(same_line(IDEAL_LINE, Line(0.0, 0.0, -4.0)))
        self.assertFalse(same_line(IDEAL_LINE, Line(1.0, 0.0, 0.0)))

    def test_same_line_still_separates_them_far_from_the_centre(self):
        """The case a single whole-triple test gets wrong.

        Two parallels a thousandth of a unit apart, a million units out. Their
        coefficient triples are near-proportional there — the sine between
        them is about 3.5e-12, well under any tolerance worth having — so one
        test on the triples would call them the same line. Two tests do not.
        """
        base = Point.at(1e6, 1e6)
        straight = join(base, Point.at(1e6 + 400.0, 1e6))
        nudged = join(base, Point.at(1e6 + 400.0, 1e6 + 1e-3))
        self.assertLess(whole_triple_sine(straight, nudged), 1e-11)
        self.assertFalse(same_line(straight, nudged))


class TestProjectiveInvariance(unittest.TestCase):
    """Incidence is what a projective transform preserves, and all it does."""

    def test_incidence_survives_a_random_transform(self):
        rng = random.Random(11)
        worst = 0.0
        for _ in range(ROUNDS):
            p, q = a_point(rng), a_point(rng)
            line = join(p, q)
            m = a_transform(rng)
            dual = inverse_transpose(m)
            moved_p = from_triple(matrix_times(m, to_triple(p)))
            moved_q = from_triple(matrix_times(m, to_triple(q)))
            moved_line = rescaled(Line(*matrix_times(dual, line._triple())))
            size = max(1.0, abs(moved_p.x), abs(moved_p.y))
            worst = max(worst,
                        distance(moved_p, moved_line) / size,
                        distance(moved_q, moved_line) / size)
        self.assertLess(worst, 1e-6, f"worst relative miss {worst:.3e}")

    def test_a_transform_carries_joins_to_joins(self):
        rng = random.Random(12)
        for _ in range(ROUNDS):
            p, q = a_point(rng), a_point(rng)
            m = a_transform(rng)
            dual = inverse_transpose(m)
            moved = rescaled(Line(*matrix_times(dual, join(p, q)._triple())))
            rebuilt = join(from_triple(matrix_times(m, to_triple(p))),
                           from_triple(matrix_times(m, to_triple(q))))
            self.assertTrue(same_line(moved, rebuilt, within=1e-6, angle=1e-9))

    def test_collinearity_is_preserved_but_distance_is_not(self):
        rng = random.Random(13)
        changed = 0
        for _ in range(200):
            p, q = a_point(rng), a_point(rng)
            line = join(p, q)
            r = meet(line, a_line(rng))
            if is_ideal(r):
                continue
            self.assertTrue(collinear(p, q, r))
            m = a_transform(rng)
            moved = [from_triple(matrix_times(m, to_triple(v)))
                     for v in (p, q, r)]
            self.assertTrue(collinear(*moved, within=1e-6))
            if abs(separation(moved[0], moved[1]) - separation(p, q)) > 1e-6:
                changed += 1
        self.assertGreater(changed, 150, "a transform should move distances")

    def test_a_transform_can_send_a_direction_to_a_place(self):
        """And the null has to survive the round trip."""
        rng = random.Random(27)
        sent = 0
        for _ in range(500):
            ideal = Point.ideal(rng.uniform(0.0, math.pi))
            m = a_transform(rng)
            moved = from_triple(matrix_times(m, to_triple(ideal)))
            if not is_ideal(moved):
                sent += 1
        self.assertGreater(sent, 400,
                           "most transforms should place an ideal point")


class TestConcurrenceAndCollinearity(unittest.TestCase):
    """The two predicates a theorem is checked with."""

    def test_three_lines_through_one_point_concur(self):
        rng = random.Random(14)
        worst = 0.0
        for _ in range(ROUNDS):
            centre = a_point(rng)
            lines = [join(centre, a_point(rng)) for _ in range(3)]
            worst = max(worst, concurrence(*lines))
        self.assertLess(worst, CONCURRENT_EPS, f"worst {worst:.3e}")

    def test_three_points_of_one_line_are_collinear(self):
        rng = random.Random(15)
        worst = 0.0
        for _ in range(ROUNDS):
            line = a_line(rng)
            points = []
            for _ in range(3):
                crossing = meet(line, a_line(rng))
                if is_ideal(crossing):
                    break
                points.append(crossing)
            if len(points) < 3:
                continue
            worst = max(worst, collinearity(*points))
        self.assertLess(worst, CONCURRENT_EPS, f"worst {worst:.3e}")

    def test_three_parallels_concur_at_their_shared_direction(self):
        lines = [Line(1.0, -1.0, c) for c in (0.0, -7.0, 13.0)]
        self.assertEqual(concurrence(*lines), 0.0)
        self.assertTrue(concurrent(*lines))

    def test_two_parallels_still_give_a_distance_with_a_crossing_line(self):
        """The best-conditioned pair is crossed, so the parallel pair is skipped."""
        first, second = Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)
        self.assertAlmostEqual(concurrence(first, second, Line(1.0, 1.0, 0.0)),
                               7.0 / math.sqrt(2.0), places=12)
        self.assertFalse(concurrent(first, second, Line(1.0, 1.0, 0.0)))

    def test_two_directions_and_a_place_are_not_collinear(self):
        self.assertEqual(collinearity(Point.ideal(0.0), Point.ideal(1.0),
                                      Point.at(3.0, 4.0)), math.inf)
        self.assertFalse(collinear(Point.ideal(0.0), Point.ideal(1.0),
                                   Point.at(3.0, 4.0)))

    def test_a_direction_is_collinear_with_two_places_on_its_line(self):
        p, q = Point.at(0.0, 0.0), Point.at(400.0, 400.0)
        self.assertTrue(collinear(p, q, direction_of(join(p, q))))
        self.assertFalse(collinear(p, q, Point.ideal(0.0)))

    def test_a_duplicate_among_three_answers_rather_than_raising(self):
        """What the conditioning choice earns on the point side.

        Three points two of which are one point are collinear — joining that
        pair would raise, so the distinct pair is joined instead. Same for
        three lines two of which are one line.
        """
        p, q = Point.at(37.0, -11.0), Point.at(400.0, 390.0)
        self.assertEqual(collinearity(p, p, q), 0.0)
        self.assertTrue(collinear(p, p, q))
        first, second = Line(1.0, -1.0, 0.0), Line(0.0, 1.0, -5.0)
        self.assertEqual(concurrence(first, first, second), 0.0)
        self.assertEqual(concurrence(first, Line(-2.0, 2.0, 0.0), second), 0.0)
        self.assertTrue(concurrent(first, first, second))

    def test_joining_the_closer_pair_loses_nothing_for_points(self):
        """Why _best_points is not about conditioning, unlike _best_lines.

        join hands its small differences to _as_line, which divides by the
        largest of them and keeps the ratio; meet divides by a cancellation
        instead. So near-coincident points are harmless and near-coincident
        lines are not.
        """
        a = Point.at(1e6, 1e6)
        b = Point.at(1e6 + 1e-7, 1e6 + 1e-7)
        c = Point.at(1e6 + 400.0, 1e6 + 400.0)
        self.assertEqual(distance(c, join(a, b)), 0.0)
        self.assertEqual(collinearity(a, b, c), 0.0)

    def test_lines_in_general_position_do_not_concur(self):
        rng = random.Random(16)
        for _ in range(ROUNDS):
            lines = [a_line(rng) for _ in range(3)]
            if concurrence(*lines) <= CONCURRENT_EPS:
                self.fail(f"three random lines concurred: {lines}")

    def test_concurrence_holds_up_when_two_lines_nearly_coincide(self):
        """Why the best-conditioned pair is chosen rather than the first two."""
        centre = Point.at(37.0, -11.0)
        far = join(centre, Point.at(400.0, 390.0))
        near_a = join(centre, Point.at(-200.0, 0.0))
        near_b = join(centre, Point.at(-200.0, 1e-7))
        self.assertLess(concurrence(near_a, near_b, far), CONCURRENT_EPS)
        self.assertTrue(concurrent(near_a, near_b, far))


class TestTheorems(unittest.TestCase):
    """Figures whose answers are decided before the arithmetic runs."""

    def test_desargues(self):
        """Triangles in perspective from a point are in perspective from a line."""
        rng = random.Random(17)
        worst = 0.0
        for _ in range(500):
            o = a_point(rng)
            a, b, c = (a_point(rng) for _ in range(3))

            def along(v, t):
                return Point.at(o.x + t * (v.x - o.x), o.y + t * (v.y - o.y))

            a2, b2, c2 = (along(v, rng.uniform(1.4, 3.0)) for v in (a, b, c))
            try:
                x = meet(join(a, b), join(a2, b2))
                y = meet(join(b, c), join(b2, c2))
                z = meet(join(c, a), join(c2, a2))
            except Degenerate:
                continue
            if any(is_ideal(v) for v in (x, y, z)):
                continue
            worst = max(worst, collinearity(x, y, z))
        self.assertLess(worst, 1e-6, f"the axis missed by {worst:.3e}")

    def test_pappus(self):
        """Six points alternating on two lines give three collinear crossings."""
        rng = random.Random(18)
        worst = 0.0
        for _ in range(500):
            first, second = a_line(rng), a_line(rng)
            hinge = meet(first, second)
            if is_ideal(hinge):
                continue

            def on(line, t):
                heading = direction_of(line)
                return Point.at(hinge.x + t * math.cos(heading.angle),
                                hinge.y + t * math.sin(heading.angle))

            a, b, c = (on(first, rng.uniform(-400, 400)) for _ in range(3))
            d, e, f = (on(second, rng.uniform(-400, 400)) for _ in range(3))
            try:
                x = meet(join(a, e), join(b, d))
                y = meet(join(a, f), join(c, d))
                z = meet(join(b, f), join(c, e))
            except Degenerate:
                continue
            if any(is_ideal(v) for v in (x, y, z)):
                continue
            worst = max(worst, collinearity(x, y, z))
        self.assertLess(worst, 1e-6, f"the Pappus line missed by {worst:.3e}")

    def test_a_perspectivity_joins_through_its_centre(self):
        """Every join of corresponding points passes through the centre."""
        rng = random.Random(19)
        worst = 0.0
        for _ in range(500):
            centre = a_point(rng)
            source, target = a_line(rng), a_line(rng)
            for _ in range(5):
                p = meet(source, a_line(rng))
                if is_ideal(p) or same_point(p, centre):
                    continue
                try:
                    image = meet(join(p, centre), target)
                except Degenerate:
                    continue
                if is_ideal(image):
                    continue
                worst = max(worst, distance(centre, join(p, image)))
        self.assertLess(worst, 1e-6, f"a join missed the centre by {worst:.3e}")

    def test_coxeter_4_31(self):
        """The cross joins of a projectivity's pairs meet on its axis.

        Only for the construction's own factorization — centres on the two
        outer lines — which is the shape the console builds and the mistake a
        previous session made by putting both centres in general position.
        """
        rng = random.Random(20)
        worst = 0.0
        for _ in range(200):
            l, n = a_line(rng), a_line(rng)
            m = a_line(rng)
            c = meet(n, a_line(rng))     # first centre, on n
            d = meet(l, a_line(rng))     # second centre, on l
            if is_ideal(c) or is_ideal(d):
                continue
            axis = m
            pairs = []
            for _ in range(4):
                p = meet(l, a_line(rng))
                if is_ideal(p):
                    continue
                try:
                    middle = meet(join(p, c), m)
                    image = meet(join(middle, d), n)
                except Degenerate:
                    continue
                if is_ideal(middle) or is_ideal(image):
                    continue
                pairs.append((p, image))
            for i in range(len(pairs)):
                for j in range(i + 1, len(pairs)):
                    (p1, q1), (p2, q2) = pairs[i], pairs[j]
                    try:
                        crossing = meet(join(p1, q2), join(p2, q1))
                    except Degenerate:
                        continue
                    if is_ideal(crossing):
                        continue
                    worst = max(worst, distance(crossing, axis))
        self.assertLess(worst, 1e-5, f"a cross join missed the axis by {worst:.3e}")


class TestScale(unittest.TestCase):
    """What the representation does over a long chain, and across the plane."""

    def test_a_long_chain_stays_bounded_and_tracks_exact_arithmetic(self):
        """Dividing the weight out at every meet is what keeps this finite.

        Homogeneous coordinates grow about 5e4 a step here and reach inf by
        step 60 unless rescaled. Taking the place at every crossing holds the
        coordinates to the size of the figure instead, for free.
        """
        centre, other = Point.at(0.0, 300.0), Point.at(400.0, -200.0)
        first, second = Line(0.0, 1.0, -50.0), Line(1.0, -1.0, 0.0)

        def exact_cross(a, b):
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                    a[0] * b[1] - a[1] * b[0])

        truth = (Fraction(10), Fraction(50), Fraction(1))
        p = Point.at(10.0, 50.0)
        for _ in range(200):
            truth = exact_cross(
                exact_cross(truth, (Fraction(0), Fraction(300), Fraction(1))),
                (Fraction(1), Fraction(-1), Fraction(0)))
            truth = exact_cross(
                exact_cross(truth, (Fraction(400), Fraction(-200), Fraction(1))),
                (Fraction(0), Fraction(1), Fraction(-50)))
            p = meet(join(meet(join(p, centre), second), other), first)
            self.assertFalse(is_ideal(p))
            self.assertLess(abs(p.x), 1e4, "coordinates should stay bounded")
        self.assertAlmostEqual(p.x, float(truth[0] / truth[2]), delta=1e-9)

    def test_an_angle_does_not_move_with_the_figure_but_an_offset_does(self):
        """Why PARALLEL_EPS may be a constant and same_line needs two tests."""
        angles, coincidences = [], []
        for shift in (0.0, 1e2, 1e4, 1e6):
            base = Point.at(shift, shift)
            straight = join(base, Point.at(shift + 400.0, shift))
            tilted = join(base, Point.at(shift + 400.0, shift + 400.0 * 1e-6))
            nudged = join(base, Point.at(shift + 400.0, shift + 1e-3))
            angles.append(parallelism(straight, tilted))
            coincidences.append(whole_triple_sine(straight, nudged))
        self.assertLess(max(angles) - min(angles), 1e-12,
                        f"the angle moved: {angles}")
        self.assertGreater(max(coincidences) / min(coincidences), 1e4,
                           f"the whole-triple sine should move: {coincidences}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
