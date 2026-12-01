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

Calling it on a point gives that point's correspondent, and **either line will
do**:

```
(define p (perspectivity C l m))
(p A)      A on l, the answer on m
(p B)      B on m, the answer on l
```

The correspondence is between the two ranges, and the same join reads it in
both directions — so the point decides which way it is read. `from` and `to`
name the lines; they are not a restriction on the caller. The one point the
two lines share is their crossing, and it corresponds to itself.

A **projectivity** is a product of perspectivities. Two of them suffice for any
two distinct lines, and the line their intermediate range lies on is the
**axis** — Coxeter's "intermediary line" (§1.6, printed page 11):

```
(projectivity <perspectivity> <perspectivity> …)
```

Consecutive steps chain through the line they **share**, and that shared line
is the axis.

Which way round each step is written does not matter. A perspectivity is a
correspondence between two ranges, not a procedure run on one of them — the
same join reads it both ways — so a step is turned to meet the one before it
rather than refused:

```
> (define phi (projectivity (perspectivity P1 L2 L4)
                            (perspectivity P2 L3 L2)))
phi = (projectivity (perspectivity P1 L4 L2) (perspectivity P2 L2 L3))
```

Those two steps share `L2`, so that is the axis, and the chain is `L4` to `L2`
to `L3`. It reads back written the way it was made, which is how you check it
chained the way you meant.

A step already written the way the chain runs is left alone, so where both
ways would join up — two steps relating the same pair of lines — the order you
wrote them in is the one taken. Steps with no line in common are refused:
there is no range to carry from one to the other.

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

A chain reads backwards too. `C` lies on `n`, the line `phi` ends on, so
calling `phi` on it runs the steps the other way:

```
(phi C)        A, the point C corresponds to
(phi (phi X))  X again
```

The direction is read off the point, not asked for. A point on **both** end
lines — which is to say their crossing, when `l` and `n` cross — is the one
case where the two readings differ, and there the order the product was
written in wins. To read it the other way, write the product the other way
round:

```
(define phi-back (projectivity (perspectivity A n m)
                               (perspectivity C m l)))
```

### Carrying a whole range across

A projectivity is a value, so it keeps the company of the other values — and
a range of points is a list, so the lispy thing works:

```
(define r (points-on l))
(map phi r)                 the corresponding point for each point on l
```

That gives the images and drops the points they came from, which is what you
want when the images are the drawing. To keep each point **beside** its
correspondent — which is the whole content of a projectivity — use
[`(pairs …)`](console.md#pairs-function-list):

```
> (define r (points-on L1))
r = (P2 P3 P4 P5 P6)
> (pairs p r)
((P2 P7) (P3 P8) (P4 P9) (P5 P10) (P6 P11))
```

A range to carry across is quick to lay down with
[`(add-range …)`](console.md#add-range-segment-count), and quick to pick back up
with [`(points-between …)`](console.md#points-between-line-point-point), so the
three go together:

```
(define s (segment-on l A B))
(add-range s 10)             lay the range down
(pairs phi (points-between s))    and carry just that part across
```

`(points-on l)` would take the whole line, crossings and all; asking the
segment instead is how you carry across the part of the line you drew the
range on.

Each pair opens into its two points wherever points are wanted, so the
correspondence can be drawn as well as read:

```
(map join (pairs p r))
```

!!! warning "Turn off `fuse-crossings` first"
    The images of an evenly spaced range **bunch up** towards a limit — that
    is the content of the subject. By default the canvas treats crossings
    within the snap distance as one point, which destroys exactly that: a
    range of sixteen can come back with four images between them, which is
    silently wrong, since a projectivity is one-to-one. Sometimes it is caught
    and refused instead, saying the crossing "has been fused with a
    neighbouring one". Either way the cure is
    [`(canvas fuse-crossings false)`](console.md#fuse-crossings), and
    `(canvas auto-intersect false)` keeps the figure readable while you are
    at it.

For a **perspectivity** every one of those joins passes through the centre —
they are the pencil the correspondence is made of, so drawing them is as
direct a check on the figure as there is. For a two-step projectivity they do
not, and the fact that they don't is the reason the axis has to exist.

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
