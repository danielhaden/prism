"""A representation of the figure that knows nothing about drawing it.

Today the Qt scene graph *is* the model: position lives in
``QGraphicsItem.pos()``, relations live as attributes on the items, and what a
thing is built on is read back out of those attributes on demand. This package
is the other half of that split, built redundantly beside the scene and
promoted a piece at a time.

Nothing under ``prism.model`` imports Qt. That constraint is most of the
value: it makes the geometry fast to test, and it makes the split impossible
to violate quietly. The rule deciding what belongs here is **if zooming
changes it, it is not model** — positions, relations, defined-ness, identity
and geometric tolerances are the figure's; visible range, colour, selection,
hit radii and snap distances are the canvas'.

So far: :mod:`prism.model.geometry`, the projective arithmetic.
"""
