# The Console

The **Console** is a dockable command line (bottom; toggle via **View → Show
Console**) for building and inspecting the canvas.

Type a command and press ++enter++. Use ++up++ / ++down++ to walk through your
command history.

## Syntax

Commands are **S-expressions** — every command is wrapped in parentheses:

```
(add horizon 1/3)
(list -points)
(help)
```

The point of the parentheses is **composition**: a form returns the element it
creates, so forms nest. Instead of placing a point and then referring to it,
you can describe it inline:

```
(add-line 260 (point L1 2/3))
```

That reads: *add a line at 260°, through the point two-thirds of the way along
line L1.* The inner form makes the point; the outer form uses it.

You can also put several forms on one line, which is the seed of scripting:

```
(add horizon 1/3) (add-line 250 (point L1 1/3))
```

## Remarks

A **`;`** begins a remark that runs to the end of the line, as in lisp — in
the console as well as in a [script](#scripts):

```
; a horizon, and a point two-thirds along it
(add horizon 1/3)         ; locked to the horizontal
(add-line
  250                     ; degrees clockwise from horizontal
  (point L1 1/3))
```

A remark may sit inside a form, as above, and it ends an element's name as
well: `(rm P1;why)` reads as `(rm P1` — and so reports a missing `)`, since
the bracket was inside the remark. A `;` in `"quoted text"` is ordinary text,
so labels can contain one.

## Naming elements

Elements are referred to either by their **label** (`A`, `a` — matched
case-insensitively) or by the **id shown by [`ls`](#ls-points-lines)** (`P1`, `L1`).

!!! note "Ids are positional"
    `P1` / `L1` are the numbers `list` prints *right now*; they shift as you
    add and remove elements. Labels are the stabler handle.

## Commands

### `(add point <across> <down>)`

Place a point on the canvas.

```
(add point 1/3 1/3)     # a third across, a third down
(add point 1/2 1/2)     # the centre
(add point 0.75 .25)    # decimals work too
```

Both coordinates are fractions of the **reference frame** (the fully-zoomed-out
canvas): **across** is 0 at the left edge and 1 at the right; **down** is 0 at
the top and 1 at the bottom. So `0 0` is the top-left corner and `1 1` the
bottom-right.

The point it returns can be fed straight to other forms:

```
(add-line 45 (add point 1/2 1/2))
```

### `(add horizon <fraction>)`

Add a **horizon**: a horizontal line across the canvas whose orientation is
**locked**, so it can be moved but never rotated.

```
(add horizon 1/2)     # halfway down the canvas
(add horizon 1/3)     # a third of the way down
(add horizon 0.25)    # decimals work too
```

The position is a fraction of the way down the **reference frame** (the
fully-zoomed-out canvas): **0 is the top, 1 is the bottom**. Values outside
that are allowed and mean above or below the frame — the canvas is larger than
it, and a construction can run off it.

!!! tip "The canvas runs this command too"
    **Right-click blank canvas → Add Horizon** doesn't do its own thing: it
    works out the fraction you clicked at and runs `(add horizon …)` for you.
    See [Clicking writes the script](#clicking-writes-the-script).

Otherwise it's an ordinary infinite line — style it, label it, hang pencils off
it, drag it up and down. Dragging an endpoint handle slides the whole line
rather than tilting it.

### `(add vertical <fraction>)`

The horizon a quarter turn round: a **vertical** line down the canvas, its
orientation **locked** in the same way.

```
(add vertical 1/2)     # down the middle
(add vertical 1/3)     # a third of the way across
(add vertical 0.75)    # decimals work too
```

The position is a fraction of the way **across** the reference frame: **0 is
the left edge, 1 is the right**. As with the horizon, values outside that are
allowed and mean left or right of the frame.

!!! tip "The canvas runs this one too"
    **Right-click blank canvas → Add Vertical** works out the fraction you
    clicked at and runs `(add vertical …)` for you.

A horizon and a vertical give you two fixed directions to build against, and
where they cross the canvas records a point for itself — so the pair is also a
way to put a point somewhere exactly, without measuring it out.

### `(add-line <points> <points>)`

Add infinite lines, in one of two forms. Both take **lists**, and a one-element
list is the plain case — one line.

**Joining points to points:**

```
(add-line (list A) (list B))             # the single line A-B
(add-line (list P1) (list P2 P3))        # P1-P2 and P1-P3
(add-line (list P1 P2) (list P3 P4))     # all four joins
(add-line P1 P2)                         # a bare point counts as a list of one
```

A line is drawn from **every** point of the first list to **every** point of
the second, which is how a net grows a round at a time:

```
(add-line (points-off L1 tri) (points-on L1 (points)))
```

Each endpoint is **bound** to its point, so the line follows them as they move.
A point paired with itself is skipped.

A pair the figure **already has a line through** is never drawn over — that
line comes back instead. Two distinct points determine one line, so if the
figure says both of them lie on one, that line *is* their join and there is
nothing to add. "Says" means the same recorded relation
[`(lines-through …)`](#enumerators-building-without-naming-every-step) reads: bound, anchored, pinned, or
a crossing.

That is what makes the cross product do real work. Given a triangle and a
horizon, the horizon's crossings are each on one side already, so joining the
crossings to the vertices draws **only** the edges that are genuinely missing:

```
(add-line (points-on L1) (points-off L1 tri))
```

Each crossing is on the side that made it, hence already joined to that side's
two vertices — leaving exactly the third. Those are the
[cevians](#draw-cevians-triangle-line), and the sides come back alongside them
rather than being drawn twice.

The value is the line when only one came of it, and the list of lines
otherwise — so it feeds straight into [`(format …)`](#format-element-size-colour-style-or-glow)
or [`(define …)`](#define-name-value).

**Through points, at an angle** (the first argument is a number):

```
(add-line 30 (list A))               # 30° through the point labelled A
(add-line -45 (list P1 P2))          # -45° through each of two points
(add-line 260 (point L1 2/3))        # through a point defined inline
```

- **angle** — degrees **clockwise from the horizontal** (the same convention as
  [projectivities](projectivities.md)). `0` is horizontal, `90` vertical. A
  name holding a number counts as one, which is how a pencil comes out of a
  [range](#range-from-to-step):
  `(map (lambda (a) (add-line a (list P1))) (range 0 150 30))`. A nested
  *form* yielding a number does not — write the number or name it.
- **points** — a label, an id, a nested form that yields a point, or a list of
  any of those.

Each line is **pinned** to its point, so it stays through it and rotates about
it. Repeating the command on one point builds a [pencil](projectivities.md)
line by line.

!!! note "It used to be `(add line …)`"
    Two words, and one point on each side. The form now always takes lists, so
    it is hyphenated — `(add-line …)`, a form in its own right rather than a
    kind of `add`. The old spelling says so if you type it.

### `(point <line> <fraction>)`

Make a point along a line, and return it.

```
(point L1 2/3)      # two-thirds along L1
(point a 0.5)       # the midpoint of line a
(point L1 1.8)      # past its right-hand end, off the frame
(point L1 -0.4)     # past its left-hand end
```

The span is measured where the line crosses the **reference frame**: `0` is its
**left-hand** end and `1` its **right-hand** end (top and bottom for a vertical
line). The point is **anchored** to the line, so it stays on it — drag it and
it slides along.

**Fractions outside `0`–`1` are allowed, and reach the rest of the line.** A
line is infinite, so the frame bounds the *ruler*, not the line: `1.8` is past
the right-hand end by eight-tenths of a frame, `-0.4` past the left-hand end by
four-tenths, and there is no limit in either direction. This is the same
latitude [`(add horizon …)`](#add-horizon-fraction) has, for the same reason —
a construction is not obliged to stay inside the view, and a point you cannot
see is still a point everything else can be built on. Use **Fit to Frame** or
the off-frame arrowheads to find where it went.

This form exists to be nested, so you can build in terms of existing geometry
rather than bare coordinates. With [`(range …)`](#range-from-to-step) it sweeps
a whole line rather than the part on screen:

```
(map (lambda (f) (point L2 f)) (range -0.8 1.9 0.27))
```

### `(point <line> <line>)`

The point where two lines meet.

```
(point L1 L2)       # where L1 crosses L2
(point a b)         # by label
```

Nothing is created: Prism already keeps a point wherever lines cross, so this
*finds* it — and shows it if you had [hidden](points-and-lines.md#hiding-a-point)
it. Making a second point there would be the same point twice.

If the two don't cross on the canvas the command says so rather than inventing
a point. When they are **parallel** it points you at the form below: they do
meet, at infinity.

!!! tip "From the canvas"
    Select two lines and right-click either of them → **Add Point at
    Intersection** runs this command for you.

### `(point <line> infinity)`

The point at infinity the line runs to — its **ideal point**. `inf` is accepted
as a short form.

```
(point L1 infinity)    # the ideal point of L1
(point a inf)          # by label
```

**Parallel lines share it.** Ask a second line in the same direction and you
get the *same* point back, now carrying both — which is the whole content of
"parallel lines meet at infinity". Once it is there, `(point L1 L2)` on those
two parallels finds it, and `(ls)` reports it as `[at infinity of L1, L2]`.

The point has no location, so there is nothing to drag: it *is* its direction.
What gets drawn is an **arrowhead** where each of its lines leaves the
reference frame, pointing the way that line runs. The point is named once —
`Ω`, then `Ω2` and so on — because an arrow says which way but not which
point. [`(label …)`](#label-element-text) renames it; `(label -auto)` leaves
these names alone.

Join it to a point and you get the **parallel** through that point:

```
(add-line (list A) (list Ω))    # the parallel to a through A
```

That line is pinned to A and orientation-locked, because the join of two
points is a determined line; it joins Ω too, so it draws its own arrowhead.
Two points at infinity can't be joined — they lie together on the line at
infinity, which can't be drawn — and `(add-line <angle> …)` refuses one, since
every line through it runs the same way.

Remove one of the parallels and the point stays, carried by the rest. Remove
the last of them and it goes too — there is no direction left for it to be the
ideal point of.

!!! tip "From the canvas"
    Right-click a line → **Add Point at Infinity**. The item names the lines
    that already share the point when there are any, and reads **Show Point at
    Infinity** once this line has it.

### `(canvas <property> <value>)`

A property of the canvas itself, rather than of anything on it.

```
(canvas)                           # list them all
(canvas auto-intersect)            # report one
(canvas auto-intersect false)      # set it
```

One form for all of them, so the next property costs a name in a list rather
than a command of its own.

#### `auto-intersect`

Whether a point is kept **wherever lines cross**. True by default, which is
what makes `(point L1 L2)` a matter of *finding* the crossing rather than
making one.

Set it false and the canvas marks only the crossings you ask for. In a
[harmonic net](../concepts/projective-basics.md#construction-by-composition)
every pair of lines crosses somewhere, and a figure of forty lines carries
hundreds of dots that say nothing about the construction. Turning it off
leaves the figure readable and the geometry untouched — the lines still meet
where they meet.

```
(canvas auto-intersect false)
(point L1 L2)                      # now this marks one, and keeps it
```

Switching it **off clears the markers nothing asks for**. It spares every one
you have labelled, hidden, built on, bounded a segment with, or asked for by
name — so nothing you have done is lost, and switching back **on** brings the
rest back with their labels intact.

A crossing you asked for stays for good: it follows its lines as they move,
you can build on it, it survives further drawing and a reload, and a later
sweep leaves it alone.

!!! note "It changes what is drawn, not what is true"
    Lines still meet where they meet. `(point L1 L2)` finds the crossing
    either way — with `auto-intersect` off it marks it at the same moment,
    which is the only difference.

#### `fuse-crossings`

Whether crossings **near each other** count as the one point. True by default,
which is what makes three lines dragged until they look concurrent meet once
rather than three times.

The distance is the snap distance — a distance **on screen**. So it is a
distance on the canvas that changes with the zoom, and with it how many points
the figure has: zoom out far enough and crossings that were distinct become
one.

```
(canvas fuse-crossings false)
```

Set it false and lines meet at one point only where they **actually** concur.
Crossings that merely come close stay apart.

Concurrence survives this, whether it is built or proved. Measured across
cevians through a shared point, the diagonal triangle of a complete
quadrangle, and a pencil of twelve, the three crossings of a concurrent triple
agree to about 10<sup>-12</sup> of a pixel — a theorem's concurrence comes out
of the same arithmetic as a construction's. The tolerance left is a millionth
of a pixel: a million times that error, and far below anything you could see.

Two things change, and both are the same fault seen from different sides:

```
(add point 0.504167 0.504167)      # a stray point, 7px off
(add horizon 1/2)
(add vertical 1/2)
(point L1 L2)
```

Fused, that reports **`L1 and L2 don't meet on the canvas`** — the stray point
stood in for the crossing and swallowed it. Unfused, the crossing is its own
point, which it is.

!!! tip "Carrying a range across"
    This is what a projectivity needs. The images of an evenly spaced range
    bunch up towards a limit — which is the whole content of the subject, and
    is precisely what fusing destroys: sixteen points of a range can come back
    with four images between them, all silently wrong, since a projectivity is
    one-to-one. Turn it off before
    [`(map phi r)`](projectivities.md#carrying-a-whole-range-across).

    `(canvas auto-intersect false)` goes well with it. Each step of the chain
    draws a join and every join crosses every line, so carrying a range of
    twelve across leaves a figure of 190 points — 40 with auto-intersect off,
    and the twelve images are the same either way.

### `(style "<script>")`

Take the canvas's **default look** from a script of `(format …)` commands.

```
(style "~/prism/styles/faint.prism")   # by path
(style faint)                          # by name, from your scripts folder
(style)                                # which one is attached?
(style -reapply)                       # run it again now
(style -none)                          # stop taking a look from it
```

A style is an ordinary `.prism` script that happens to hold only formatting:

```
; faint.prism — everything pale and thin
(format (points) 1 #888888 4)
(format (lines) 0.5 #cccccc)
```

So there is nothing new to learn and nothing new to manage. To write one:
**File → New Script**, type the `(format …)` lines, **Save Script As…** into
your scripts folder, then `(style <name>)` or **File → Attach Style…**. Or
write the file in any editor — it is plain text. You can keep a style beside
your drawings or in a repository, and send it to someone.

**The canvas stores the path, not the contents.** Several drawings can take
their look from one script, and editing that script reaches all of them. The
script is re-read whenever the style is asserted, so a change shows up as soon
as you draw anything.

**It is a default, not a one-off.** The style is re-asserted as each action
finishes, so whatever you draw next is already wearing it — including
[crossings](#point-line-line), which are rebuilt constantly and have never
kept formatting of their own through a reload. Under a style they come back
right every time.

#### Picking something out

Formatting an element **directly** makes it yours, and the style stops
touching it:

```
(style faint)                 # the whole figure goes pale
(format L3 2 red)             # L3 is yours now
(add point 1/2 1/2)           # the style re-runs… and L3 stays red
```

That is what lets a figure be pale except for the one line the construction
turns on. The same goes for the **Line Properties…** and **Modify Display
Properties…** dialogs — choosing a look by hand is choosing it by hand,
however you do it.

To hand an element back, give it the plain look again:

```
(format L3 -default)          # back to default, and back under the style
```

Detaching a style leaves what is drawn as it is — a style is how things are
dressed, not a costume whipped away. Only what comes next is left plain.

#### What a style may say

`(format …)`, and `(define …)` to name a value you use more than once.
Nothing else: **a style runs every time you draw**, so a command that
*builds* would add another copy of whatever it makes on every action. Those
lines are skipped, and attaching says which and why.

```
(define hair 0.4)
(format (lines) hair grey)
(add horizon 1/2)     ; skipped — that builds, and a style only dresses
```

A line Prism can't read is skipped the same way, and the rest of the style
still runs.

!!! warning "`(define …)` takes numbers, not colours"
    `(define hair 0.4)` works. `(define pale #bbbbbb)` does not — `(define
    …)` reads its value as an element or a number, and a colour is neither.
    This is older than styles and shows up in the console too; write colours
    out in each `(format …)` for now.

!!! note "Points and lines today; planes when they arrive"
    A style is whatever `(format …)` accepts, so it governs exactly the kinds
    that command knows. Planes aren't in Prism yet; when they are, a style
    will reach them without any change to this mechanism.

!!! tip "From the canvas"
    **File → Attach Style…** picks the script, and names it afterwards
    (*Change Style… (faint)*); **Detach Style** stops it. Attaching runs as
    `(style …)`, so the look a figure was drawn under is part of the script
    that rebuilds it.

### `(add-pencil <point> <count>)`

Draw `count` lines through a point, evenly spaced, and return them.

```
(add-pencil P1 10)      # ten lines through P1
(add-pencil A 24)       # a dense fan through A
```

Each line is pinned to the point, so the whole pencil turns about it, and the
first is horizontal with the rest following clockwise.

!!! note "Why the spacing is 180°/count"
    A line has **no direction** to it: the line at 10° through a point and the
    line at 190° through it are *the same line*. So the directions through a
    point fill half a turn, not a whole one.

    `(add-pencil P1 10)` therefore spaces its lines 18° apart, not 36°.
    Dividing 360 would draw every line twice over for an even count — ten
    asked for, five drawn, each with a twin stacked exactly on it.

    What you see is still a fan filling the circle. Each line runs *both* ways
    from the point, so ten lines make twenty rays, evenly spaced right round.

Refused for a point at infinity: every line through one runs the same way, so
there are no angles to space out.
[Join it to a point](#point-line-infinity) instead, for the parallel.

The lines come back as a list, so they compose:

```
(format (add-pencil P1 12) 1 grey)   # a pale fan
```

!!! tip "From the canvas"
    Right-click a point → **Add Pencil…** and give it a number.
    **Add Lines Through Point…** is the fuller form, with a start angle, an
    end angle and a splay to set; this one is the common case asked as a
    single number.

### `(move-snapped-point <point> <fraction>)`

Slide a point along the line it is snapped to, and return it.

```
(move-snapped-point P1 1/2)     # halfway along its line
(move-snapped-point A 0.8)      # by label
```

The fraction is measured exactly as
[`(point <line> <fraction>)`](#point-line-fraction) measures it: `0` is the
line's left-hand end where it crosses the reference frame, `1` its right-hand
end. Values outside `0`–`1` are allowed — the canvas is bigger than the frame,
and a point can be dragged past its edge.

The point **keeps its anchor**: this moves it *along* the line, never off it.
Everything built on the point follows, so a pencil pinned there swings round
with it.

This is what dragging the point does, written as an instruction — which is
the point of it. A drag used to leave nothing behind; now letting go writes
this command, so a figure you felt your way into can be replayed.

It is refused for a point that isn't snapped to a line (there is nothing to
slide it along — use **Snap Point to Line** first), and for one **locked** to
its line, since locking says to hold it where it is.

!!! tip "From the canvas"
    Just drag the point. The command is written for you when you let go.

### `(label <element> <text>)`

Name a point or a line. The label is drawn on the canvas beside it, and becomes
a way to refer to it in later commands.

```
(label P1 A)              # by id
(label L1 a)              # lines take labels too
(label P2 "centre")       # quote anything with spaces
(label A "")              # empty text removes the label
```

Points are set upright and lines **italic**, the usual convention and the same
styling `(label -auto)` applies, so hand-labelled elements sit beside
auto-labelled ones without looking out of place. Intersection points can be
labelled — the label sticks across recomputes.

### `(label -auto)` and `(label -clear)`

```
(label -auto)       # points A, B, C… and lines a, b, c…, in creation order
(label -clear)      # remove every label on the canvas
```

`-auto` labels **every** point, including the ones marking where lines cross —
in a construction those are usually the points you most need to name. Both
forms are a single undo step, and both are the console equivalent of
**Auto-label Scene** and **Clear All Labels** on the canvas's right-click menu.

!!! note "A crossing's label lives as long as the crossing"
    An intersection marker keeps its identity while its lines move, so its
    label moves with it and survives undo and redo. But if the lines stop
    crossing the marker is gone, and bringing them back together produces a
    fresh, unlabelled one — the crossing is derived from the lines, not stored.

!!! tip "Labels outlast ids"
    Ids are positional, so `(rm P1)` renumbers everything after it. A label
    stays put. In a script that removes or reorders anything, label first and
    refer to elements by name:

    ```
    (add point 1/4 1/2)
    (label P1 A)
    (add-line 30 A)       ; still works however the ids shift
    ```

### `(draw-triangle <point> <point> <point>)`

Draw the three sides joining three points.

```
(draw-triangle P1 P2 P3)
(draw-triangle tri)            # or a list of three
```

Each side is a line **bound to its two vertices**, so the figure stays a
triangle as you drag them — move a vertex and the two sides through it follow.
The command returns the three sides as a list, so you can name them:

```
(define sides (draw-triangle tri))
(label sides s)                # s1, s2, s3
```

A side that is **already drawn is reused**, not drawn again. Triangles sharing
an edge — which is most of what a net is made of — therefore don't stack lines
on top of each other.

In the projective sense a triangle needs three points **not on a line**, so
collinear points are refused rather than given three copies of the same side.
The same goes for the same point twice.

### `(format <element> <size> [<colour>] [<style or glow>])`

Change how a line or a point is drawn.

```
(format L14 0.5 #d3d3d3 "dashed")
(format L2 3)                       # size alone
(format L2 1 grey)                  # a colour name works too
(format (lines) 0.25 #aabbcc "dotted")
(format (points) 3 red)             # every point at once
(format (points) 3 red 9)           # …with a wider surround
```

**Size** is a line's thickness or a point's radius — the one measure each kind
has. Both are in **screen pixels** and stay that size at any zoom. Colour is a
hex code or any name Qt knows.

`(format <element> -default)` puts an element back to the plain built-in
look — and back under the canvas's [style](#style-script), if one is
attached, since formatting something directly is what took it out from under
one.

The **last argument** belongs to whichever kind you are formatting: for lines
a dash style — `solid`, `dashed`, `dotted`, `dash-dot`, `dash-dot-dot` — and
for points the radius of the [surround](points-and-lines.md#display-properties)
that cuts lines away behind the dot. It is read as a number if it is one and
as a style name otherwise. Giving a style where nothing in the list is a line,
or a glow where nothing is a point, says so rather than passing silently.

Arguments after the element may be left off, so `(format L1 0.5)` changes only
the thickness.

**A list works in place of a single element**, which is the point of
[`(lines)`](#enumerators-building-without-naming-every-step) and `(points)`:

```
(format (lines) 2 blue)              # every line
(format (points) 3 red)              # every point
(format (list (points) (lines)) 2 teal)   # both, one colour
```

That is the useful form for a net — dropping every construction line back to a
pale hairline leaves the figure you care about standing out:

```
(define scaffolding (lines))
… build …
(format scaffolding 0.5 #d3d3d3 "dashed")
```

Naming the list first is worth doing when you mean *these* lines: `(lines)`
read later includes everything drawn since.

Formatting is undoable, and is kept with the drawing between sessions — with
one exception.

!!! warning "A crossing's formatting doesn't persist"
    Points where lines meet are **not saved**: they are recomputed from the
    lines when the drawing is reopened, and come back in the default style.
    `(format (points) …)` styles them for the session, and free points keep
    their styling as you would expect. Style the lines, or place the points
    you mean to keep.

### `(draw-cevians <triangle> <line>)`

From each point where the line crosses the triangle, draw the edge that is
missing.

```
(draw-triangle P1 P2 P3)
(draw-cevians P1 P2 P3 L1)
(draw-cevians tri L1)          # a named list works too
```

Each side meets the line somewhere, and that crossing already lies on a side —
so it is already joined to *two* vertices. The third vertex is the one with no
edge to it, and that edge is what gets drawn: three in all, one per crossing.
They are the triangle's **cevians** through those points.

The three cevians do **not** meet in a point. They cross one another in three
places, forming a second triangle inside the first — which is what makes this
the start of a harmonic construction rather than a dead end.

A side parallel to the line never meets it, so there is no point to draw to;
the command says which side and stops rather than drawing something arbitrary.
Running it twice draws nothing new.

### `(segment <line> <point> <point>)`

Draw only the part of a line between two points on it.

```
(segment L1 P2 P3)              # by id
(segment a B C)                 # by label
(segment L1 (list P2 P3))       # a list of two works
(segment L1 (meets L1 (list L2 L3)))   # the two crossings, whatever they are
(segment L1 -full)              # draw the whole line again
```

The line is **unchanged**. It still lies where it lay, points still slide along
the whole of it, and it still meets what it meets along the drawn part. Only the
drawing stops at the two points.

It stops *at them*, not where they were: the two points are what is remembered,
so the segment follows them. Slide one along the line and the end goes with it.
Move a line whose crossing bounds the segment and the end goes with the
crossing — including out past the other end, which simply draws the segment the
other way round.

Both points have to be on the line. A point anchored to it, or a crossing the
line helps make, is on it outright; anything else is measured, against the same
band a click gets. A point that isn't on the line is refused by name:

```
> (segment L1 P1 P2)
P2 isn't on L1, so there is no part of the line it could bound. Put it on
the line first — (point L1 <fraction>) places one there, and a crossing is
already on both its lines.
```

Setting a segment replaces a
[visible range](points-and-lines.md#anchor-and-extents) set the other way, and
vice versa: a line is cut down one way or the other, never both.

!!! note "The crossings beyond the ends"

    A crossing exists where the **drawn** parts of two lines meet, so the
    crossings out past the ends go away while the segment is drawn, and come
    back with the whole line. One that something is built on, or that you have
    labelled or hidden, stays on as an undefined point rather than going
    entirely.

    The crossings that **bound** the segment are the exception: those are
    looked for along the whole line, since a segment must not get to decide
    where its own ends are.

`-full` puts the whole line back, and is what the canvas's **Show Full Line**
writes. Deleting either bounding point does the same thing.

A segment you have **named** can be handed over whole, which is the same cut
said the short way:

```
(define s (segment-on L1 P1 P2))
(segment s)                     # draw only that part of L1
```

### `(segment-on <line> <point> <point>)`

The same part of the same line, as a **value**. Nothing is drawn.

```
(segment-on L1 P1 P2)                 # by id
(segment-on L1 A B)                   # by label
(define s (segment-on L1 A B))        # named, to use more than once
```

`(segment L1 A B)` *draws* the part between A and B; `(segment-on L1 A B)` *is*
that part. The words are the same in the same order, because they name the same
thing; the `-on` is what says it is the part rather than the drawing of it.

The two **points** are kept, not where they are, so a segment follows its ends
as they move — slide A along L1 and the segment is the shorter one it now
bounds. Both ends have to be on the line, by the same test
[`(segment …)`](#segment-line-point-point) uses: a point merely near the line
bounds nothing, and a fraction measured to it would be measured to its shadow
on the line instead.

A name outlives what it holds. Delete an end and the segment says which part
went, when you come to use it:

```
> (add-range s 10)
s can't be used: the point it runs to is no longer on the canvas.
```

### `(add-range <segment> <count>)`

Put points along a segment, evenly spaced.

```
(add-range (segment-on L1 A B) 10)    # ten points between A and B
(add-range s 10)                      # a segment already named
(add-range L1 10)                     # a line already drawn as a segment
```

The points go **between** the ends, not on them. The ends are already points,
and a second point stacked on one would be a duplicate nothing points at — so
*n* points cut the segment into *n+1* equal steps, and the whole range, the two
ends and the *n* between them, comes out evenly spaced.

```
> (point L1 1/6)
P1  (-400.0, 0.0)  [on-line]
> (point L1 5/6)
P2  (400.0, 0.0)  [on-line]
> (add-range (segment-on L1 P1 P2) 10)
(P3 P4 P5 P6 P7 P8 P9 P10 P11 P12)
```

They come back in order from the end the segment was named from, so naming the
ends the other way round gives them back the other way round. Each one is
anchored to the line, exactly as [`(point <line>
<fraction>)`](#point-line-fraction) leaves it — it slides along the line when
dragged, and the figure knows it is on the line, so `(points-on L1)` finds it.

The whole range is **one action**: one ++ctrl+z++ takes it back, and the canvas
is swept for crossings once at the end rather than once per point.

Being a list, it feeds straight into anything that takes one:

```
(format (add-range s 10) 4 crimson)   # the new points, all at once
(join (add-range s 3))                # and every line between them
```

!!! note "Evenly spaced, along the line"
    Equal spacing is not a projective property: a projectivity carries this
    range to one that is not evenly spaced, which is rather the point of the
    subject. What `(add-range …)` gives is the even division
    `(point <line> <fraction>)` already measures in, done in one command
    instead of ten — a ruler to carry across, not a claim about the geometry.

A line drawn whole is not a segment and says so, rather than picking a part of
it to mean:

```
> (add-range L1 10)
L1 is drawn whole, so no one part of it is the segment. Name the two ends —
(segment-on L1 <point> <point>) — or cut the drawing down to them first with
(segment L1 <point> <point>).
```

### `(points-between <line> <point> <point>)`

The points of a line between two of its points — the range on that segment,
read off it.

```
(points-between L1 A B)               # the line and the two ends
(points-between s)                    # a segment already named
(points-between (segment-on L1 A B))  # or named in passing
```

It is the companion to [`(add-range …)`](#add-range-segment-count): what that
puts along a segment, this gives back, in the same order.

```
> (define s (segment-on L1 P1 P2))
s = (segment-on L1 P1 P2)
> (add-range s 4)
(P3 P4 P5 P6)
> (points-between s)
(P3 P4 P5 P6)
```

But it is a question about the figure, not a memory of that command: anything
else that arrived between the ends is in the list too — a crossing, a point you
placed, a point you dragged there — and a point that has left is not.

The **ends are not in it**, which is what *between* says, and is the rule
`(add-range …)` places by. For every point on the line, ends included, ask
[`(points-on L1)`](#enumerators-building-without-naming-every-step).

They come back in order from the end named first, so naming the ends the other
way round gives them back the other way round — the same as `(add-range …)`, so
the two orders agree:

```
(points-between L1 A B)      # (P3 P4 P5 P6)
(points-between L1 B A)      # (P6 P5 P4 P3)
```

A point has to lie on the line in the figure's sense — the same test
`(points-on …)` applies, and the same
[warning](#enumerators-building-without-naming-every-step) goes with it: a point
that merely sits on the line with no relation recorded is not on it. And it has
to be **strictly between** the ends: a point beyond one of them is on the line
and not between them, so what you get is the segment's own range and nothing
else.

Being a list, it feeds whatever takes one — which is the use of it, since the
range is usually what you want to carry across:

```
(pairs phi (points-between s))     # the correspondence on just this part
(format (points-between s) 4 crimson)
(map hide (points-between s))
```

### `(rm <element>)`

Remove a point or a line from the canvas.

```
(rm P1)             # by id, as (ls) shows it
(rm A)              # by label
(rm L2)             # a line
```

Whatever referenced the removed element simply **comes free**, rather than
being removed in turn — a line bound to a deleted point keeps its position and
loses the binding, a line's pivot or visible-range anchor is cleared, and a
point anchored to a deleted line becomes an ordinary free point. This is
exactly what the ++delete++ key does on the canvas, so the console and the
canvas agree. One ++ctrl+z++ puts it back.

**Intersection points can't be removed.** They are computed from the lines that
cross there and would reappear immediately; remove one of those lines instead.

!!! warning "Ids shift"
    Ids are positional — `P1` is simply the first point. Removing `P1` renumbers
    everything after it, so re-run `(ls)` before leaning on an id again.
    Labels are stable, and worth using in a script that removes things.

### `(clear)`

Empty the whole canvas.

```
(clear)
```

The names you have [defined](#define-name-value) are **left alone**. A list
prunes itself to what is still there when it is next used, and a
[function](#lambda-name-body) doesn't depend on the canvas at all — so a
script can clear and rebuild without losing what it defined. That is the usual
way to begin a script, since one otherwise draws on top of whatever happens to
be there already.

It says what it removed, and clearing an empty canvas is not an error. **Undo**
(++ctrl+z++) brings the canvas back.

To remove a single element, use [`(rm …)`](#rm-element) instead. The toolbar's
**Clear** runs this command, so clearing by clicking is written to the console
like everything else.

### `(ls [-points | -lines])`

List the elements on the canvas.

```
(ls)            # everything
(ls -points)    # points only
(ls -lines)     # lines only
```

Points show coordinates, label, `on-line` if anchored, `[meet of …]` for a
point where lines cross, and `[hidden]`. Lines show their defining endpoints,
`infinite` or `range[…]`, plus `locked`, `pivot`, and their label.

!!! note "This used to be `(list)`"
    `(list …)` now gathers elements into a list value, so listing the canvas
    moved to `(ls)`. Typing the old spelling says so rather than doing
    something surprising. No saved script is affected — inspection commands
    were never recorded.

### `(list <item> …)`

Gather elements — or numbers — into a **list value**.

```
(list P1 P2 P3)       # a list of three points
(list L1 L2)          # lines work too
(list 2/10 5/10 8/10) # and so do numbers
```

A list of numbers is what [`(map …)`](#map-function-list) walks when the
thing that varies is a *position* rather than a point. Write them out when
they are irregular; [`(range …)`](#range-from-to-step) spells out an even
run for you.

On its own a list isn't much use — name it with
[`(define …)`](#define-name-value) and then act on all of it at once. Lists
**flatten**, so they compose: `(list tri P4)` is a list of four points, not a
list containing a list.

### `(define <name> <value>)`

Give a value a name.

```
(define tri (list P1 P2 P3))
(define apex P4)
(define tilt 30)              # a number is a value too
(define tenths (range 0 1 1/10))
```

The name can then be used wherever the value could be, and a name you define
takes precedence over a label of the same text — you chose it deliberately.

Several commands take a list and act on each element:

```
(label tri V)     # labels them V1, V2, V3
(hide tri)
(show tri)
(rm tri)
```

`(label …)` numbers the elements, since one name across three points would be
ambiguous.

A name can outlive what it holds — clear the canvas, or remove one of the
points, and the list quietly shrinks to what is still there. If nothing is
left, using the name says so. Numbers are never pruned this way: they were
never on the canvas to lose.

!!! warning "Names don't outlive the session"
    A definition lives as long as the app is open. The canvas persists between
    sessions but the names you gave it don't, so a script that defines what it
    needs is the durable form.

### `(lambda (<name> …) <body>)`

A **function**, as a value. The parameters are bare words in their own
parentheses; the body is one or more forms, run when the function is *called*
with the parameters bound to the arguments. Nothing in the body is evaluated
before then.

```
(lambda (q) (add-line (list q) (points-off L1 tri)))
```

Give it a name and it reads as a command of its own:

```
(define cevian (lambda (q) (add-line (list q) (points-off L1 tri))))
(cevian P4)
```

or write the two together, which means the same thing:

```
(define (cevian q) (add-line (list q) (points-off L1 tri)))
```

This is how the language grows **in itself**: a construction you work out at
the console becomes a form you can call, without anything being added to
Prism. The body's last value is the function's value, so a function that draws
gives back what it drew.

A function may also be called where it stands, with no name at all:

```
((lambda (q) (points-off q tri)) L1)
```

- Parameters **shadow** a `(define …)` name, which shadows a label — innermost
  wins, as in any lisp.
- A function made inside another call keeps that call's parameters, so
  `(define (maker a) (lambda (b) (list a b)))` gives functions that remember
  their `a`.
- A **built-in form always wins** over a name, so `(points)` can't be
  redefined out from under you.
- Unlike a list of elements, a function doesn't depend on the canvas, so
  clearing it leaves your functions intact.

!!! note "A function that calls itself"
    Allowed, but calls may not nest more than 50 deep; past that Prism says a
    function is probably calling itself without end, rather than falling over.

### `(range <from> <to> <step>)`

The numbers from one to another, by a step — **both ends included**.

```
(range 2/10 9/10 1/10)   # 0.2 0.3 0.4 0.5 0.6 0.7 0.8 0.9
(range 0 150 30)         # 0 30 60 90 120 150 — angles, not positions
(range 9/10 2/10 1/10)   # the same run downwards
```

This is the list [`(map …)`](#map-function-list) was missing. A point whose
place varies has nothing to iterate over otherwise — there is no element to
walk, only a number that changes:

```
(map (lambda (d) (add point 3/10 d)) (range 2/10 9/10 1/10))
```

Eight points down the vertical at 3/10, a tenth apart. Along a line you have
already drawn, [`(point <line> <fraction>)`](#point-line-fraction) is the
better body: those points are **anchored** to the line and ride it when it
moves.

```
(add vertical 3/10)
(map (lambda (f) (point L1 f)) (range 1/10 9/10 1/10))
```

The step is a distance; its sign is ignored, and the walk runs from the
first number toward the second whichever way round they are. A step that
doesn't divide the span stops short of the far end rather than overshooting
it — `(range 0 1 0.3)` gives `0 0.3 0.6 0.9`. At most 200 numbers.

**Joining the run to a point off the line** needs nothing further:
[`(add-line …)`](#add-line-points-points) is already a cross product, so name
what the map gave back and hand it the other point.

```
(add vertical 3/10)
(define col (map (lambda (f) (point L1 f)) (range 1/10 9/10 1/10)))
(define v (add point 8/10 1/2))
(add-line col v)
```

Nine lines, each from one point of the run through `v` — a pencil cut by a
transversal, which is where harmonic work tends to start. Every line is bound
to both its points, so dragging `v` swings the whole pencil and sliding the
vertical carries the run along it.

### `(map <function> <list>)`

Call a function on **each element** of a list, in turn:

```
(map cevian (points-on L1))
(map (lambda (q) (add-line (list q) (points-off L1 tri))) (points-on L1))
(map (lambda (d) (add point 3/10 d)) (range 2/10 9/10 1/10))
```

This is the form to reach for when the thing to draw **depends on** the
element. Where it doesn't — where you simply want every one of these joined to
every one of those — [`(add-line …)`](#add-line-points-points) already does
that in one go, and is the shorter way to say it.

The results are gathered into one **flat** list, as lists are everywhere else
here, so a function drawing several lines per element still gives back a list
of lines. The name of a built-in form works too, where it takes a single
argument:

```
(map hide (points-on L1))
```

### `(pairs <function> <list>)`

The same calls [`(map …)`](#map-function-list) makes, but each element is kept
beside its answer.

```
(define r (points-on L1))
(pairs phi r)
```

```
> (pairs phi r)
((P2 P7) (P3 P8) (P4 P9) (P5 P10) (P6 P11))
```

`(map …)` keeps the answers and drops the questions, which is what you want
when the answers are the drawing. A **correspondence** is the other case: the
whole content of a projectivity is *which* point goes to which, and reading
that off two separate lists is work the console should be doing.

Pairs are values, not lists of two, so the result is as flat as every other
list here — which is the only way it could be, since
[`(list …)`](#list-item) flattens. Each pair opens into its two elements
wherever elements are wanted, so the forms that take points take pairs of them
without knowing what a pair is:

```
(map join (pairs phi r))      # the join of each point to its image
(format (pairs phi r) 4 red)  # both halves of every pair
```

For a **perspectivity** those joins are the pencil through the centre, every
one of them — which is as direct a check on the figure as you will get.

The function is called once per element, left to right, so anything it draws
is drawn in that order and the pairs come back in it too. It has to answer
with one thing per element: a function drawing several lines per point has no
pair to make, and is sent to `(map …)` instead.

A name holding pairs outlives them the way any name does — delete half of one
and that pair goes from the list, since half a correspondence is not one.

### `(help)`

List the available commands.

## Enumerators: building without naming every step

Writing a net out by hand means chasing ids that Prism assigned — join two
points, see what the new crossing is called, join that, and so on. These forms
let you talk about the canvas instead.

| Form | Gives |
|------|-------|
| `(points)` / `(lines)` | everything on the canvas, as a list |
| `(meets <lines>)` | the points where those lines cross |
| `(lines-through <point>)` | the lines that point lies on |
| `(points-on <line> [<points>])` | of those, the ones on the line |
| `(points-off <line> [<points>])` | of those, the ones that aren't |
| [`(points-between <line> <p> <p>)`](#points-between-line-point-point) | those between two of its points |
| `(join <points>)` | a line between every pair of them |
| `(diff <list> <list>)` | what is in the first but not the second |
| `(intersect <list> <list>)` | what is in both |
| `(take <n> <list>)` / `(last <n> <list>)` | the first or last n |
| `(repeat <n> <form>)` | run a form n times |

`(diff …)` and `(intersect …)` are exact counterparts — one keeps what the
second list has, the other drops it — so between them they divide the first
list in two, in its own order:

```
(intersect (points-on L1) (points-on L2))   # the point both lines carry
(intersect (lines-through P1) (lines-through P2))   # the line joining them
```

Elements match by **identity**, not by looking alike: two points in the same
place are two points. Note that `(join …)` is *not* a set operation — it draws
a line between every pair of points.

!!! note "`(diff …)` used to be `(without …)`"
    Renamed so the set operations read as a family alongside
    `(intersect …)`. The old spelling says so if you type it.

`(repeat …)` re-evaluates its form each round, so anything reading the canvas
sees what the round before it made. **You never add the points** — Prism
already keeps one wherever lines cross, so growing a figure is only ever a
matter of joining points and letting the crossings appear.

```
(repeat 4 (join (last 4 (points))))
```

Each round joins the four newest points; their crossings become the newest
points for the round after. Starting from a triangle on a horizon:

| round | points | lines |
|-------|--------|-------|
| start | 6 | 4 |
| 1 | 10 | 10 |
| 2 | 10 | 16 |
| 3 | 14 | 19 |
| 4 | 15 | 25 |

`(last …)` is usually what you want: points come in creation order, so the
last of them are what the previous step produced. `(take …)` keeps re-joining
the seed you started from, which quickly does nothing at all.

!!! warning "Joining everything runs away"
    `n` points joined pairwise is `n(n-1)/2` lines — 20 points is 190, 30 is
    435 — and those lines cross in far more places again. `(join …)` refuses
    above 300 lines and tells you the count; narrow the list with
    `(take …)`, `(last …)` or `(diff …)` and join a part of it. A net of
    harmonicity is a *disciplined* construction, not everything joined to
    everything.

`(lines-through …)` is the dual of `(meets …)`: one goes from lines to the
points they cross at, the other from a point to the lines through it. They
compose — `(meets (lines-through P1))` is every crossing on the pencil through
`P1`. A list of points gives the lines through any of them, each once.

A filter's result goes straight into another form, so these compose directly:

```
(add-line P6 (points-off L2 (list P1 P2 P3)))
```

`L2` is the side `P1P2`, so the only vertex off it is `P3` — and `P6` is
joined to it. If `P6` happens to be the crossing on the side through `P3`, the
answer is that side itself rather than a second line along it. Where a form
draws one thing *per* element,
[`(add-line …)`](#add-line-points-points) among them, a filter giving several
simply draws several. Where one element is wanted and a filter gives several,
the command says how many and shows them rather than guessing; if it gives
none, it says that too.

`(points-on …)` and `(points-off …)` are exact complements, and each is the
dual of `(lines-through …)` — one asks a point which lines it lies on, the
other asks a line which points lie on it. Given a list they filter it; given
none they take the whole canvas:

```
(points-off L1 (points))     # the triangle — none of it on the horizon
(points-on L1)               # every point on the horizon
(join (points-off L1 (points)))
```

[`(points-between …)`](#points-between-line-point-point) asks the same question
of a *part* of the line: the points on it, cut down to those between two of
them. It takes a segment rather than a list, since which part is being asked
about is exactly what two points say.

!!! warning "They report relations, not geometry"
    A line counts as through a point when the figure **says** so: the point is
    its crossing, or the line is bound to it, pinned to pivot on it, anchored
    to it, carries its visible range, or is drawn only as far as it. Two
    lines that happen to cross
    exactly at a *placed* point are **not** reported — Prism makes no crossing
    point there (the point you placed is already the meet), so no relation was
    ever recorded:

    ```
    (lines-through P1)   ->   ()     # even with two lines visibly crossing at P1
    ```

    Build through a point — pin or bind to it — and the relation exists.

To reach exactly what a step created, keep a mark and subtract:

```
(define before (points))
(join (last 4 (points)))
(diff (points) before)         # just the new crossings
```

## Clicking writes the script

A canvas command with a console equivalent **runs that command**. It appears in
the console as though you had typed it, and is recorded into the next script
you save — so a figure built by clicking replays as one built by typing. You
can work on the canvas and come away with the script for what you did.

| Canvas | runs |
|--------|------|
| Add Free Point | `(add point <across> <down>)` |
| Add Horizon | `(add horizon <fraction>)` |
| Add Vertical | `(add vertical <fraction>)` |
| Add Point to Line | `(point <line> <fraction>)` |
| Add Point at Intersection | `(point <line> <line>)` |
| Add Line Through Point | `(add-line 45 (list <point>))` |
| Add Pencil… | `(add-pencil <point> <count>)` |
| Attach Style… / Detach Style | `(style "<script>")` / `(style -none)` |
| Add Lines Through Point… | one `(add-line <angle> (list <point>))` per ray |
| Add Line Through Points | `(add-line (list <point>) (list <point>))` |
| Add / Edit / Remove Label | `(label <element> "…")` |
| Auto-label Scene / Clear All Labels | `(label -auto)` / `(label -clear)` |
| Delete Point / Hide Point | `(rm <element>)` |
| Clear (toolbar) | `(clear)` |
| Show N Hidden Points | `(show -all)` |
| Show Segment Between Points Only | `(segment <line> <point> <point>)` |
| Show Full Line | `(segment <line> -full)` |
| *Dragging* a point snapped to a line | `(move-snapped-point <point> <fraction>)` |

### Dragging writes it too

Menu commands were the easy half. The way a figure actually gets made is by
**moving things about** — and until now a drag left nothing behind, so you
could noodle your way into a diagram, save it, and find the script rebuilt
everything in its first position.

A drag is now written down when you let go: one command, at the place it
ended, not one per twitch of the mouse. Picking a point up and putting it back
writes nothing.

So far this covers a **point snapped to a line**. Its position is a single
number — how far along the line it sits — which is exactly what the command
takes. Dragging a free point, a label or a group still writes nothing; those
have no command to their name yet, and Prism passes over what it can't say
rather than guessing.

Some canvas commands have no console form either, and so write nothing:
**Modify Display Properties…**, **Line Properties…**, **Define Visible
Range…**, **Snap Point to Line**, **Lock to Line**, and **Pin Lines Through
Point**. A script of a session that used those will be missing those steps.

!!! note "Ids shift"
    Commands are written with ids (`P1`, `L2`), and removing an element
    renumbers the ones after it. Deleting several points at once therefore
    writes them highest-first, so each `(rm …)` still names the point meant.
    For a script you intend to keep and edit, label things first and the names
    stay put.

## Scripts

Anything you build from the console can be saved and replayed.

### Handing a session to the editor

Click **>>** next to the input. The session's **building** commands go to the
end of whatever script is open in the Scripts panel — inspection commands
(`(ls)`, `(help)`) are left out, so what arrives is just the construction.

```
(add horizon 1/3)
(point L1 1/3)

(add-pencil P1 6)          ; a second press, a second paragraph
```

Two things follow from it going to the **buffer** rather than to a file.
Nothing is written until you [save](#opening-a-script) — so you can look at
what arrived, tidy it, cut the false starts, and throw it away if it was a
dead end. And the session's record is **emptied** afterwards, so pressing
**>>** again appends only what you have done since rather than a second copy
of everything.

That is the whole working rhythm: noodle on the canvas, press **>>**, noodle
some more, press it again — and what you end up with is a script that
rebuilds the figure.

### Opening a script

Scripts are opened from the **File** menu:

| Command | What it does |
|---------|--------------|
| **New Script** (Ctrl+N) | Start an empty script in the editor |
| **Open Prism Script…** (Ctrl+O) | Open a `.prism` file from anywhere on disk |
| **Open Recent** | The last few scripts you opened, by name |
| **Save Script** (Ctrl+S) | Write the editor back to its file |
| **Save Script As…** (Ctrl+Shift+S) | Write it somewhere new |

A script is an ordinary file and may live wherever you keep your work — beside
a drawing, in a notes folder, in a repository. That is why the File menu opens
one rather than a list in the panel: a list can only show one folder, and the
script you want is as often as not in another.

**Open Recent** names scripts by their own name, and adds the folder when two
of them share it. A script you have deleted or moved drops off the list rather
than sitting there offering to open nothing.

### The Scripts panel

**View → Show Scripts** opens a dock (tabbed with the Book) holding the
**editor** for whichever script is open. Opening one raises the panel, so the
File menu brings it forward for you.

The editor **numbers its lines** in a small grey gutter on the left. A script
is read as much as it is written — to find the step that drew a line, or the
round a net went wrong in — and an error that mentions a line is only useful
when you can see which one it is. The gutter widens to fit the longest number,
and the numbers are drawn smaller than the text so they stay out of the way.
The number of the line the cursor is on is **bold and darker**, so you can see
where you are without hunting for the caret.

**Parentheses are coloured by depth.** The outermost pair of a form is blue,
the next amber, then violet, teal and plum, and a pair always shares its
colour — so the bracket that closes a form can be found by eye rather than by
counting. The colours cycle after five, which a script is unlikely to reach.

When the cursor is **at** a parenthesis — just past it, or on it — that one and
the one answering it are drawn with a band behind them. Typing a `)` shows you
immediately which form you just closed.

A `)` that closes nothing is drawn **red, on pink**, where it stands. The
script would not run, and the editor is a better place to learn that than the
console afterwards. The same marking appears while a form is half-typed, which
is simply the truth about the text so far.

Remarks and quoted text are left alone, exactly as the reader leaves them: a
`(` inside `; a remark` or inside `"quoted text"` is neither coloured nor
counted, so it cannot be mistaken for the opener of a form.

| Button | What it does |
|--------|--------------|
| **Run** | Execute what's in the editor; commands and output are echoed to the console |
| **Save** | Write the editor back to the file |
| **Revert** | Throw away your edits and re-read the file |

A command may be **written across several lines**. A line is a command, as it
always was, except that a form still open at the end of a line is finished by
the lines after it — which is how a nested form is written:

```
(define phi (projectivity (perspectivity C l m)
                          (perspectivity A m n)))
```

Blank lines and whole-line remarks between commands are skipped; inside an
unfinished form they are part of it.

**Run uses the editor, not the file**, so you can try a change before keeping
it. Edit, run, look at the canvas, adjust — then **Save** when it does what you
want, or **Revert** when it doesn't.

A script with unsaved edits is marked *modified* under the editor, and opening
another one — or closing Prism — asks before discarding them. Saving a script
that has never been written asks where to put it, starting in your default
folder.

The line under the buttons says where the open script is. With nothing open it
names the default folder instead, which is where a new one would go.

Replaying a script doesn't re-record its commands, so running one won't
duplicate it into the next thing you save.

### Where scripts live

Scripts are plain text files (`.prism`), so you can edit them in any editor as
well as in the panel.

One folder is the **default**: it is where **Save Script As…** starts and
where **Open Prism Script…** looks first. It defaults to a per-user application-data directory and is
remembered between sessions. Two ways to change it, both under **File**:

- **Set Default Script Folder…** picks one with a folder dialog.
- **Use Current Script's Folder** adopts the folder the open script came from.
  It is only offered when that script is somewhere else, since otherwise it
  would do nothing.

Opening a script from another folder is a one-off and changes nothing — the
default is a starting point, not a fence. Settle into a folder of your own and
adopt it once, and everything afterwards goes there.

Scripts may contain blank lines and [remarks](#remarks):

```
; a horizon with a vanishing point
(add horizon 1/3)
(add-line 250 (point L1 1/3))   ; the pencil's first ray
```

## Worked example

A horizon with two vanishing points, each carrying a pencil — no coordinates
and no hand-placed points:

```
(add horizon 1/3)
(add-line 250 (point L1 1/3))
(add-line 265 P1) (add-line 280 P1) (add-line 295 P1)
(add-line 230 (point L1 2/3))
(add-line 245 P2) (add-line 260 P2) (add-line 275 P2)
```
