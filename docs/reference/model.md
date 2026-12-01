# Model

A representation of the figure that knows nothing about drawing it. Built
redundantly beside the scene and promoted a piece at a time; nothing in the
app imports it yet.

The rule deciding what belongs here is **if zooming changes it, it is not
model**. Positions, relations, defined-ness, identity and *geometric*
tolerances are the figure's; visible range, colour, selection, hit radii and
snap distances are the canvas'. The `fuse-crossings` bug was that rule being
broken — a distance measured on screen was deciding the identity of a point —
so the split is enforced structurally: **nothing under `prism.model` imports
Qt.**

::: prism.model

## Geometry

One infinite plane with a centre at `(0, 0)`, and the centre is bookkeeping
rather than geometry: a chart coordinates are written in, which nothing in the
console language names or can. Projectively there is no centre to the plane,
so a construction wanting an origin adds a point and uses that.

A point is `(x, y, angle)`. An ordinary point has numbers for `x` and `y` and
a bearing in `[0, 2π)` derived from them; an ideal point — a point at infinity
— has `None` for both and carries only the direction it stands for, folded
into `[0, π)` because a direction has no side. A line is `(a, b, c)`, still
given up to scale.

::: prism.model.geometry
