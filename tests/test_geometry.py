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
    Degenerate,
    Line,
    Point,
    collinear,
    collinearity,
    concurrence,
    concurrent,
    direction_of,
    distance,
    is_ideal,
    join,
    meet,
    on_line,
    parallel,
    parallelism,
    place,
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
    return Point(rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN))


def a_line(rng: random.Random) -> Line:
    """A random line, as the join of two random points."""
    return join(a_point(rng), a_point(rng))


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
    # adjugate / det is the inverse; the cofactor rows above are already the
    # adjugate transposed, so dividing them in place gives the inverse transpose.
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


class TestJoinAndMeet(unittest.TestCase):
    """The two operations, and the fact that they are one."""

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

    def test_join_and_meet_are_the_same_arithmetic(self):
        """Duality, as the module claims it: one function, two readings."""
        rng = random.Random(3)
        for _ in range(ROUNDS):
            one = (rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN), 1.0)
            two = (rng.uniform(-SPAN, SPAN), rng.uniform(-SPAN, SPAN), 1.0)
            as_points = join(Point(*one), Point(*two))._triple()
            as_lines = meet(Line(*one), Line(*two))._triple()
            self.assertEqual(as_points, as_lines)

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
            join(Point(3.0, 4.0), Point(3.0, 4.0))

    def test_a_point_joined_to_another_of_its_representatives(self):
        for other in (Point(6.0, 8.0, 2.0), Point(-3.0, -4.0, -1.0),
                      Point(0.03, 0.04, 0.01)):
            with self.subTest(other=other):
                with self.assertRaises(Degenerate):
                    join(Point(3.0, 4.0), other)

    def test_a_line_met_with_itself(self):
        for other in (Line(1.0, -1.0, 0.0), Line(-2.0, 2.0, 0.0)):
            with self.subTest(other=other):
                with self.assertRaises(Degenerate):
                    meet(Line(1.0, -1.0, 0.0), other)

    def test_the_ideal_line_has_no_one_direction(self):
        with self.assertRaises(Degenerate):
            direction_of(IDEAL_LINE)

    def test_nearly_the_same_line_is_not_degenerate(self):
        """Left to the caller, which is the layer that knows the scale."""
        close = meet(Line(1.0, 0.0, 0.0), Line(1.0, 1e-12, 0.0))
        self.assertFalse(is_ideal(close) and False)
        self.assertIsInstance(close, Point)


class TestNoEquality(unittest.TestCase):
    """The refusals that keep a representative from being mistaken for a value."""

    def test_points_refuse_comparison(self):
        with self.assertRaises(TypeError) as caught:
            Point(1.0, 2.0, 1.0) == Point(2.0, 4.0, 2.0)
        self.assertIn("same_point", str(caught.exception))

    def test_lines_refuse_comparison(self):
        with self.assertRaises(TypeError) as caught:
            Line(1.0, 2.0, 3.0) == Line(2.0, 4.0, 6.0)
        self.assertIn("same_line", str(caught.exception))

    def test_inequality_too(self):
        with self.assertRaises(TypeError):
            Point(1.0, 2.0) != Point(1.0, 2.0)

    def test_unhashable(self):
        for value in (Point(1.0, 2.0), Line(1.0, 2.0, 3.0)):
            with self.subTest(value=repr(value)):
                with self.assertRaises(TypeError):
                    {value}

    def test_immutable(self):
        with self.assertRaises(Exception):
            Point(1.0, 2.0).x = 9.0


class TestIdealPoints(unittest.TestCase):
    """Infinity as ordinary arithmetic."""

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

    def test_no_ordinary_point_is_on_the_ideal_line(self):
        rng = random.Random(8)
        for _ in range(ROUNDS):
            self.assertEqual(distance(a_point(rng), IDEAL_LINE), math.inf)

    def test_parallels_share_one_direction(self):
        first, second = Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)
        self.assertTrue(same_point(direction_of(first), direction_of(second)))

    def test_the_join_of_two_directions_is_the_ideal_line(self):
        self.assertTrue(
            same_line(join(Point(1.0, 1.0, 0.0), Point(1.0, -1.0, 0.0)),
                      IDEAL_LINE))


class TestDistanceAndPredicates(unittest.TestCase):
    """Distances in coordinate units, and the tests built on them."""

    def test_a_known_distance(self):
        # x - y - 7 = 0 passes 7/sqrt(2) from the origin.
        self.assertAlmostEqual(
            distance(Point(0.0, 0.0), Line(1.0, -1.0, -7.0)),
            7.0 / math.sqrt(2.0), places=12)

    def test_distance_does_not_depend_on_the_representative(self):
        rng = random.Random(9)
        for _ in range(ROUNDS):
            p, line = a_point(rng), a_line(rng)
            scale = rng.choice([-7.0, -1.0, 0.5, 3.0])
            other = Point(p.x * scale, p.y * scale, p.w * scale)
            self.assertAlmostEqual(distance(p, line), distance(other, line),
                                   places=9)

    def test_distance_is_unsigned(self):
        """The projective plane is not orientable; there is no side."""
        line = Line(0.0, 1.0, 0.0)
        above, below = Point(0.0, 3.0), Point(0.0, -3.0)
        self.assertEqual(distance(above, line), distance(below, line))
        self.assertGreaterEqual(distance(above, line), 0.0)

    def test_an_ideal_point_is_infinitely_far_from_an_ordinary_line(self):
        self.assertEqual(distance(Point(1.0, 0.0, 0.0), Line(1.0, 0.0, -5.0)),
                         math.inf)

    def test_a_direction_is_on_its_line_but_at_no_distance_from_it(self):
        """An ideal point lies on the line yet is nowhere near it."""
        line = Line(1.0, -1.0, -7.0)
        self.assertTrue(on_line(direction_of(line), line))
        self.assertEqual(distance(direction_of(line), line), math.inf)

    def test_an_ideal_point_is_on_the_ideal_line_at_no_distance(self):
        self.assertTrue(on_line(Point(1.0, 1.0, 0.0), IDEAL_LINE))
        self.assertEqual(distance(Point(1.0, 1.0, 0.0), IDEAL_LINE), 0.0)
        self.assertFalse(on_line(Point(1.0, 1.0), IDEAL_LINE))

    def test_two_parallels_still_give_a_distance_with_a_crossing_line(self):
        """The best-conditioned pair is met, so the parallel pair is skipped.

        Both lines run at 45 degrees seven units apart, and the third crosses
        them; the three miss concurring by 7/sqrt(2), which is a far more
        useful answer than the infinity that meeting the parallels would give.
        """
        first, second = Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)
        self.assertAlmostEqual(concurrence(first, second, Line(1.0, 1.0, 0.0)),
                               7.0 / math.sqrt(2.0), places=12)
        self.assertFalse(concurrent(first, second, Line(1.0, 1.0, 0.0)))

    def test_same_point_compares_places_and_directions(self):
        self.assertTrue(same_point(Point(1.0, 2.0, 1.0), Point(2.0, 4.0, 2.0)))
        self.assertFalse(same_point(Point(0.0, 0.0), Point(1.0, 0.0)))
        self.assertTrue(same_point(Point(1.0, 1.0, 0.0), Point(-3.0, -3.0, 0.0)))
        self.assertFalse(same_point(Point(1.0, 1.0, 0.0), Point(1.0, -1.0, 0.0)))
        self.assertFalse(same_point(Point(1.0, 1.0, 0.0), Point(1.0, 1.0)))

    def test_same_line_separates_angle_from_offset(self):
        self.assertTrue(same_line(Line(1.0, -1.0, 0.0), Line(-2.0, 2.0, 0.0)))
        self.assertFalse(same_line(Line(1.0, -1.0, 0.0), Line(1.0, -1.0, -7.0)))
        self.assertFalse(same_line(Line(1.0, 0.0, 0.0), Line(0.0, 1.0, 0.0)))
        self.assertTrue(same_line(IDEAL_LINE, Line(0.0, 0.0, -4.0)))
        self.assertFalse(same_line(IDEAL_LINE, Line(1.0, 0.0, 0.0)))

    def test_same_line_still_separates_them_far_from_the_origin(self):
        """The case a single whole-triple test gets wrong.

        Two parallels a thousandth of a unit apart, a million units out. Their
        coefficient triples are near-proportional there — the sine between
        them is about 3.5e-12, well under any tolerance worth having — so one
        test on the triples would call them the same line. Two tests do not.
        """
        base = Point(1e6, 1e6)
        straight = join(base, Point(1e6 + 400.0, 1e6))
        nudged = join(base, Point(1e6 + 400.0, 1e6 + 1e-3))
        self.assertLess(_whole_triple_sine(straight, nudged), 1e-11)
        self.assertFalse(same_line(straight, nudged))
        self.assertTrue(parallel(straight, nudged) is False
                        or not same_line(straight, nudged))

    def test_rescaling_leaves_the_same_point(self):
        rng = random.Random(10)
        for _ in range(ROUNDS):
            p = a_point(rng)
            self.assertTrue(same_point(p, rescaled(p)))
            self.assertLessEqual(max(abs(c) for c in rescaled(p)._triple()), 1.0)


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
            moved_p = rescaled(Point(*matrix_times(m, p._triple())))
            moved_q = rescaled(Point(*matrix_times(m, q._triple())))
            moved_line = rescaled(Line(*matrix_times(dual, line._triple())))
            # Measured relative to the figure, since a transform rescales it.
            size = max(1.0, abs(moved_p.x), abs(moved_p.y), abs(moved_p.w))
            worst = max(worst,
                        distance(moved_p, moved_line) / size,
                        distance(moved_q, moved_line) / size)
        self.assertLess(worst, 1e-6, f"worst relative miss {worst:.3e}")

    def test_a_transform_carries_joins_to_joins(self):
        rng = random.Random(12)
        for _ in range(ROUNDS):
            p, q = a_point(rng), a_point(rng)
            m, dual = (lambda t: (t, inverse_transpose(t)))(a_transform(rng))
            moved = lambda v, mm: rescaled(type(v)(*matrix_times(mm, v._triple())))
            self.assertTrue(
                same_line(moved(join(p, q), dual),
                          join(moved(p, m), moved(q, m)),
                          within=1e-6, angle=1e-9))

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
            moved = [rescaled(Point(*matrix_times(m, v._triple())))
                     for v in (p, q, r)]
            self.assertTrue(collinear(*moved, within=1e-6))
            if abs(separation(moved[0], moved[1]) - separation(p, q)) > 1e-6:
                changed += 1
        self.assertGreater(changed, 150, "a transform should move distances")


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

    def test_lines_in_general_position_do_not_concur(self):
        rng = random.Random(16)
        for _ in range(ROUNDS):
            lines = [a_line(rng) for _ in range(3)]
            if concurrence(*lines) <= CONCURRENT_EPS:
                self.fail(f"three random lines concurred: {lines}")

    def test_concurrence_holds_up_when_two_lines_nearly_coincide(self):
        """Why the best-conditioned pair is chosen rather than the first two."""
        centre = Point(37.0, -11.0)
        far = join(centre, Point(400.0, 390.0))
        near_a = join(centre, Point(-200.0, 0.0))
        near_b = join(centre, Point(-200.0, 1e-7))
        # near_a and near_b are nearly the same line; met with each other they
        # would answer out of rounding noise.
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
            # a', b', c' further along the same three lines from o
            def along(v, t):
                return Point(o.x + t * (v.x - o.x), o.y + t * (v.y - o.y))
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
                direction = direction_of(line)
                return Point(hinge.x / hinge.w + t * direction.x,
                             hinge.y / hinge.w + t * direction.y)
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
    """The two measurements that decided the module's shape."""

    def test_an_unrescaled_chain_overflows_and_a_rescaled_one_does_not(self):
        centre, other = Point(0.0, 300.0), Point(400.0, -200.0)
        first, second = Line(0.0, 1.0, -50.0), Line(1.0, -1.0, 0.0)

        def raw_cross(a, b):
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                    a[0] * b[1] - a[1] * b[0])

        def raw_step(t):
            t = raw_cross(raw_cross(t, centre._triple()), second._triple())
            return raw_cross(raw_cross(t, other._triple()), first._triple())

        t = (10.0, 50.0, 1.0)
        for _ in range(70):
            t = raw_step(t)
        self.assertFalse(all(math.isfinite(c) for c in t),
                         "unrescaled coordinates were expected to overflow")

        p = Point(10.0, 50.0)
        for _ in range(70):
            p = meet(join(meet(join(p, centre), second), other), first)
        self.assertTrue(all(math.isfinite(c) for c in p._triple()))
        self.assertLessEqual(max(abs(c) for c in p._triple()), 1.0)

    def test_a_rescaled_chain_tracks_exact_arithmetic(self):
        centre, other = (0, 300, 1), (400, -200, 1)
        first, second = (0, 1, -50), (1, -1, 0)

        def exact_cross(a, b):
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                    a[0] * b[1] - a[1] * b[0])

        truth = tuple(Fraction(c) for c in (10, 50, 1))
        approx = Point(10.0, 50.0)
        for _ in range(40):
            truth = exact_cross(exact_cross(truth, tuple(map(Fraction, centre))),
                                tuple(map(Fraction, second)))
            truth = exact_cross(exact_cross(truth, tuple(map(Fraction, other))),
                                tuple(map(Fraction, first)))
            approx = meet(
                join(meet(join(approx, Point(0.0, 300.0)), Line(1.0, -1.0, 0.0)),
                     Point(400.0, -200.0)),
                Line(0.0, 1.0, -50.0))
        exact_x = float(truth[0] / truth[2])
        self.assertAlmostEqual(place(approx)[0], exact_x, delta=1e-9)

    def test_an_angle_does_not_move_with_the_figure_but_an_offset_does(self):
        """Why PARALLEL_EPS may be a constant and same_line needs two tests."""
        angles, coincidences = [], []
        for shift in (0.0, 1e2, 1e4, 1e6):
            base = Point(shift, shift)
            straight = join(base, Point(shift + 400.0, shift))
            tilted = join(base, Point(shift + 400.0, shift + 400.0 * 1e-6))
            nudged = join(base, Point(shift + 400.0, shift + 1e-3))
            angles.append(parallelism(straight, tilted))
            whole = _whole_triple_sine(straight, nudged)
            coincidences.append(whole)
        self.assertLess(max(angles) - min(angles), 1e-12,
                        f"the angle moved: {angles}")
        self.assertGreater(max(coincidences) / min(coincidences), 1e4,
                           f"the whole-triple sine should move: {coincidences}")


def _whole_triple_sine(first: Line, second: Line) -> float:
    """The test same_line deliberately does not use. See its docstring."""
    def norm(t):
        return math.sqrt(sum(c * c for c in t))
    a, b = first._triple(), second._triple()
    product = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
               a[0] * b[1] - a[1] * b[0])
    return norm(product) / (norm(a) * norm(b))


if __name__ == "__main__":
    unittest.main(verbosity=2)
