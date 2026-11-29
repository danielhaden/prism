# Projectivities & Pivots

A **projectivity** in Prism is a *pencil* — a family of lines through a common
point. The defining behavior is that the lines stay **concurrent**: manipulating
one rotates it about the shared point rather than pulling it away.

## Pivots

A line can be **pinned** to a point (its *pivot*). While pinned:

- the line stays a full line **through** the point;
- dragging the line (anywhere) **rotates** it about the point;
- moving the point carries all its pinned lines along.

You can create pivots directly: right-click a point → **Pin Lines Through
Point** pins every line currently passing through it into a pencil. **Unpin
Lines From Point** releases them.

## Add Projectivity

To generate a fresh pencil on a line:

1. Right-click a line at the spot you want the pencil centered → **Add
   Projectivity…**
2. Fill in the dialog:
    - **Start angle** and **End angle** — degrees, measured **clockwise from the
      horizontal** (the positive x-axis, pointing right).
    - **Count** — the number of lines to spread evenly across the span, **or**
    - **Splay** — the fixed angle (in degrees) between adjacent lines.
3. Prism creates a **center point** at the clicked location (projected onto the
   line) and a pencil of infinite lines through it, all pinned to the center.

!!! tip "Count vs. splay"
    Use **count** when you want exactly *N* lines filling the span (endpoints
    included). Use **splay** when the angular *step* matters more than the total
    number of lines.

Because the pencil lines are pinned, you can then drag any one to rotate it
about the center, or drag the center to move the whole pencil — the foundation
for building perspective figures and harmonic nets.

## Projectivities in Coxeter's sense

!!! warning "Two meanings of one word"
    The **Add Projectivity…** menu item above makes a *pencil* — lines through
    a common point. That is not what Coxeter means by a projectivity, and it is
    not what the console's `(projectivity …)` form builds. The console uses the
    book's meaning: a correspondence between the points of one line and the
    points of another.

A **perspectivity** carries the range of points on one line to the range on
another, by joining each point to a fixed **centre** and taking where that join
crosses the second line. In the console:

```
(perspectivity <centre> <from-line> <to-line>)
```

The centre must lie on neither line. Every join from a point *on* a line is
that line again, so a centre on either one would send the whole range to a
single point — the console refuses it rather than drawing something that means
nothing.

A **projectivity** is a product of perspectivities. Two of them suffice for any
two distinct lines, and the line their intermediate range lies on is the
**axis** — Coxeter's "intermediary line" (§1.6, printed page 11):

```
(projectivity <perspectivity> <perspectivity> …)
```

Each step must end on the line the next one starts from.

### Carrying a point across

Given two lines `l` and `n`, a point `A` on `l`, a point `C` on `n`, and an
axis `m`, this is the projectivity that takes `A` to `C`:

```
(define phi (projectivity (perspectivity C l m)
                          (perspectivity A m n)))
(phi X)
```

Note which centre comes first. `C` lies on `n`, so it is `C` that projects *off*
`l` and onto the axis; then `A`, which lies on `l`, carries the axis onto `n`.
Each centre belongs to the line the *other* step touches. Getting them the wrong
way round is refused with an explanation rather than quietly accepted.

A projectivity is a value, so it keeps the company of the other values:

```
(map phi (points-on l))     the corresponding point for each point on l
```

### What is constructed, and what is refused

Calling a projectivity draws the joins and takes the crossings for real. The
image is a crossing on the canvas, so the whole correspondence holds when you
drag the figure — and a join the figure already has is reused rather than drawn
over, so mapping over a range does not stack lines.

Because it is built from crossings rather than computed from coordinates, two
things can stop a step, and both are reported rather than approximated:

- **The crossing falls outside the canvas.** The join and the next line do meet,
  but not within the working area, so there is nowhere to mark the point. Parallel
  lines meet at infinity instead — `(point <line> infinity)` surfaces that point.
- **The crossing has been fused with a neighbouring one.** The canvas treats
  crossings closer together than the snap radius as the one point, which is what
  makes three concurrent lines meet once rather than three times. Where a
  construction's own crossings come that close, the marker is pulled onto its
  neighbour's place and is no longer on the line it should be on. The step says
  so and gives the distance; moving the figure a little separates them.
