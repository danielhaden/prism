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

A point is three numbers, a line is three numbers, and the join of two points
is the same arithmetic as the meet of two lines. Duality is not an analogy
here but one function called twice, and a point at infinity is one whose
weight is zero rather than a case to handle.

::: prism.model.geometry
