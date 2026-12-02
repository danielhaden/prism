# Prism — project notes for Claude

Prism is a **PySide6 desktop app for projective-geometry drawings**. The goal is
to build complex projective constructions (pencils, complete quadrangles,
harmonic nets, perspective figures) through *composition* — snapping, pinning,
grouping, and a scripting console. The long-term target is
reproducing dense harmonic-net drawings.

Core philosophy: elements are **projective entities**. Lines are infinite by
default, there is **no metric grid or origin axes**, and a "metric" (if wanted)
is imposed *projectively* using the app's own elements.

## Running & environment

- Python **3.12** in `.venv` (rebuild it with `uv venv --python 3.12`; the old
  `/opt/homebrew/bin/python3.12` this was first made with is gone).
- Run the app: `python main.py` (or the VS Code "Prism" launch config, F5).
- App deps: `requirements.txt` (PySide6). Docs deps: `requirements-docs.txt`.

## Working conventions (IMPORTANT)

- **Feature-branch workflow, always**: branch off `main` as
  `feature/<description>` → commit → push → the user raises/merges the PR. Never
  commit feature work directly to `main`. After a merge, pull `main` and cut a
  fresh branch. (The user raises and merges PRs themselves.)
  A repair taken from the backlog is branched `fix/pb-<n>-<slug>` instead and
  follows **Taking an issue from the backlog** below — one issue, one branch,
  one PR.
- Commit messages end with the `Co-Authored-By: Claude` trailer.
- **`STATUS.md` is gitignored** — never commit it.
- **`BACKLOG.md` is the work queue, and it is committed.** Daniel logs
  issues into it from the Assistant panel while using Prism; a session asked
  to "take the next thing in the backlog" takes the **first `open` entry
  from the top** (oldest first). Closing one means setting its status to
  `fixed` and adding a `- **Fixed**:` line naming the commit that did it —
  on the same branch, so the entry and its repair travel together in the
  same PR. It cannot be the same *commit* as the fix: a commit cannot hold
  its own hash. Never
  renumber or delete entries: an id that has been written in a commit
  message must not come back meaning something else. Two reports of one
  fault are **folded into the older entry**, which then carries both
  symptoms; the newer one keeps its id and its own words, takes the status
  `duplicate`, and gains a `- **Duplicate of**:` line. `open` is the only
  status in the queue, so `fixed` and `duplicate` both take an entry out of
  it without anything being deleted.
- **Docs must stay green**: after any docstring/API change run
  `mkdocs build --strict` (exit 0). Recurring gotcha: a Google-style `Returns:`
  or `Args:` block that documents something **without a type annotation** fails
  griffe in strict mode — annotate both the return (e.g. `-> tuple`,
  `-> float | None`) and every parameter you list under `Args:`.
- **Headless testing**: verify behavior with
  `QT_QPA_PLATFORM=offscreen ./.venv/bin/python -u -c "..."`. Filter noise with
  `grep -v "propagateSizeHints\|font family"`. For rendering/visual checks,
  render the scene/view to a `QImage` and inspect pixels (state checks alone
  have hidden real rendering bugs — see below).
- The shell's working directory sometimes drifts; prefer `cd
  /Users/dhaden/projects/prism && …` in one-off commands.

## Taking an issue from the backlog

**One issue, one branch, one PR.** This is the per-issue counterpart to the
feature branch above, and for backlog work it replaces "unrelated commits
share the active branch": a repair spread across a branch carrying four
other things cannot be reviewed *as* the repair for that entry, which is
most of the reason the entry was written down.

1. **Start from a current `main`** — `git switch main && git pull` — with no
   other branch in flight. A fix cut from a stale `main` is one the PR
   cannot show cleanly.
2. **Take the first `open` entry from the top** of `BACKLOG.md` (oldest
   first; `fixed` and `duplicate` are out of the queue). One entry, not two
   whose titles rhyme — folding two reports together is for the *same
   fault*, established by reading the code, not by reading the headings.
3. **Cut `fix/pb-<n>-<short-slug>`**, e.g. `fix/pb-1-book-panel-page`. The
   id is in the branch name so the branch, the PR and the entry can be laid
   side by side afterwards.
4. **Reproduce it before changing anything.** A headless harness that
   *fails*, printing numbers rather than a verdict — that measurement is
   what later says the fix worked, and it is what goes in the commit
   message and the entry. An issue that will not reproduce is said so in
   the entry and left `open`; a repair for a fault nobody has seen is a
   repair nobody can check.
5. **Fix it**, then run the new harness (now passing), the harnesses around
   whatever was touched, and `mkdocs build --strict` (exit 0). Where the
   fault was a crash, keep a fault injection beside the harness — a harness
   that always passes is indistinguishable from one that tests nothing.
6. **Close the entry on the same branch**: status `fixed`, plus a
   `- **Fixed**:` line naming the commit that did it. That is the last
   commit on the branch, since a commit cannot contain its own hash.
7. **Push and hand over the branch URL.** Daniel raises, reviews and merges
   the PR. Pull `main` again before taking the next entry.

**Nothing on a fix branch that the entry did not ask for.** A fault noticed
on the way is logged as a new entry — from the Assistant panel, or by hand,
since the file is appended to and never rewritten — and taken in its turn.
A fix PR that also tidies three unrelated things is one nobody can review
as a fix.

Harnesses are written in the session scratchpad and are **not committed**,
so the durable record of a repair is the measurement in the commit message
and in the closed entry. (The references below to `scratchpad/horizon_point.py`
and `scratchpad/inject_hidden.py` are to files that were never in the repo.
If harnesses should start being kept, a tracked directory is the change to
make, and this paragraph is what changes with it.)

## Architecture

```
main.py → prism/app.py → prism/main_window.py (QMainWindow)
  CanvasView (canvas/view.py)   — pan, wheel-zoom (capped)
  CanvasScene (canvas/scene.py) — the hub: owns geometry, propagates deps
  Docks: ConsolePanel, ScriptsPanel, ElementsPanel, BookPanel
```

- **`CanvasScene`** coordinates everything: snapping, endpoint bindings, pivots
  (pencils), point↔line anchors, automatic intersections, undo/redo, naming,
  grouping, labeling.
- **Model** (`prism/model/`): the figure as pure geometry, no Qt — redundant
  beside the scene for now. See **The model layer** below.
- **Items** (`prism/items/`): `PointItem` (+ `Labelable` mixin), `LineItem`,
  `GroupItem`, `LabelItem`. There is **one** point type.

### Points & anchors (recently refactored — read carefully)

- **All points are `PointItem`.** There is no `IntersectionPointItem` anymore.
- A point may carry an invisible **anchor** (`prism/anchors.py`) that *pins its
  position*. Anchors are pseudo-points, never drawn:
  - `MeetAnchor(lines)` — pins a point to where a **set** of lines meet. Two
    determine it; further concurrent lines **join the same anchor**, so three
    concurrent lines give one point, not three stacked (stage 3). Read the
    same relation from the other side with `LineItem.meets()`.
  - `LineAnchor(line, t, locked)` — keeps a point on a line; **dragging
    slides** it, unless `locked`, when it is held at `t`. A locked anchor's
    `constrain_drag` returns its current position: returning `None` means
    "the anchor let go", which is the opposite of locking. `locked` is
    persisted, and counts towards `is_determined()`.
- `PointItem.is_meet()` / `meeting_lines()` / `has_anchor()` / `set_anchor()` /
  `clear_anchor()` / `is_determined()`. `itemChange` applies the anchor's drag rule; a `_syncing`
  guard lets the scene reposition anchored points without detaching/churning.
- Default point styling: **radius 1, glow 7, black** (glow = a background-color
  disc drawn behind the dot but over the lines, so converging lines are cut
  away — the harmonic-net look).
- **Visibility is a property** (`Definable.is_shown`/`set_shown`, stage 1 of
  flattening the point model): an item is drawn only when it is both *defined*
  and *shown*. Hiding is a choice and changes nothing else — position, label
  and dependents all survive, and you can build on a hidden point. Delete and
  `(rm …)` on a crossing **hide** it rather than refusing, since the lines
  still meet there. `(hide …)`, `(show …)`, `(show -all)`, and a canvas-menu
  entry bring them back; `shown` is persisted for placed points and, like
  labels, for crossings keyed by their line pair.
- **Being a meet is no longer a gate** (stage 2; the predicate was then
  called `is_intersection()`). Where a limit is
  real it is now stated as a *constraint*: `PointItem.is_determined()` ("the
  lines pin it completely, so it has no freedom to give"), which is what
  "Snap Point to Line" tests. Grouping a crossing is allowed — a group moves
  its children, and a determined point simply stays where its lines put it.
  The meet test survives only where derivation genuinely matters: snapshots
  don't store meets (they are recomputed), `rm` hides rather
  than removes, and `(list)` describes one as `[meet of L1, L2, …]` — the
  relation, not a kind.
- **An anchored point cannot be set loose.** There is no "Remove Anchor"
  command any more, and `MeetAnchor.constrain_drag` returns its position
  rather than `None`, so dragging a crossing no longer detaches it into a free
  point. Hiding is the way to be rid of a point you don't want drawn. The
  removed command was also the **crash when dragging** from the session log:
  `clear_anchor()` left a released point in `scene._meets` with no anchor, and
  the next recompute (one per drag step) died in `_claim_meet` with
  `AttributeError: 'NoneType' has no attribute 'references_line'` — it
  vanished on restart because reopening rebuilds `_meets`. `clear_anchor()`
  now tells the scene and `_apply_meets` drops anchorless entries defensively,
  so the API is safe even though the menu no longer calls it.
- A point's menu also carries **Lock to Line / Unlock From Line** (only when
  it has a `LineAnchor`) and **Delete Point** — which reads **Delete N
  Points** for a multi-selection and **Hide Point** on a meet, since a meet
  can only be hidden.
- `PointItem.contextMenuEvent` shows **Add Line Through Points disabled, with
  the reason**, when the selection isn't exactly two ("3 points selected, need
  2", "right-click one of the two"). It used to vanish silently, which read as
  a bug — see the RCA in the session log. When the join *is* available the two
  single-point line commands are **omitted** (`joining` flag): with a pair
  selected, three ways to draw a line in one menu is noise.
- **Stage 3 (done):** meets are grouped **by place**, not by line pair.
  `_gather_meeting_places()` collects crossings and clusters them within
  `snap_radius()`; `_apply_meets()` reconciles them with the scene's `_meets`
  list, claiming an existing point when it shares **two** lines with a place
  (so a label and anything built on it stay attached as lines come and go).
  `PointItem.is_meet()`/`meeting_lines()` replace `is_intersection()`.
- **Relationships onto a meet survive persistence** (the gap stage 3 found,
  now closed): a meet has no index in the stored point list, so `capture()`
  names it `{"meet": [line indices]}` via `point_ref()`, and `restore()` wires
  those in a **second pass after the recompute** (`_wire_lines(meets_ready)`),
  because meets don't exist until then. Before this a pivot onto a crossing
  was silently dropped — `"pivot": None` — so a net built on crossings lost
  its pinning on every undo.
- **Geometry can now be built on a computed point** — endpoint binding, pin,
  add-line-through, joining two crossings, console `(add-line … (list X))`. Updates
  run in dependency order (see **Propagation**), so what you build follows.
  Still excluded, deliberately: anchoring a meet to a line (its position is
  already determined — `is_determined()`), `rm` of a meet (it hides instead,
  since the lines still meet), and storing meets in snapshots (they're
  recomputed). Grouping a meet **is** allowed as of stage 2.

### Lines (`LineItem`)

- **Infinite by default**, clipped to the scene rect for drawing/intersections
  (`display_line()`); the two defining endpoints are draggable handles.
- The clickable band is `HIT_PX` (12) **screen pixels**, converted with `_px()`
  — as endpoint grabbing and point radii already were. It used to be 12 *scene*
  units, which at the fully-zoomed-out default is 4.5px wide: miss a line by 3
  pixels and you got neither selection nor its context menu, just the canvas
  menu. Keep hit tolerances in screen pixels.
- **Endpoint binding**: an endpoint can bind to a `PointItem` and follow it.
- **Pivot**: pinned through a point → rotates about it (pencils/projectivities).
- **Visible range**, two forms, never both at once (each setter clears the
  other): an **anchor point + neg/pos extents** ("Define Visible Range…"), or
  **two points on the line** that the drawn part runs between
  (`set_segment_ends`, "Show Segment Between Points Only", `(segment L1 P2
  P3)`). The two-point form keeps the *points*, not their positions, so the
  segment follows them; `_live_segment_ends()` returns None when an end is
  deleted or undefined, and the line then draws in full rather than guessing.
  `has_visible_range()` covers both; `has_segment_ends()`/`segment_ends()`/
  `bounded_by()` are the two-point form alone. `scene.show_full_line()` undoes
  either, and removes an anchor point the dialog made (it was never part of the
  figure) while leaving two bounding points alone.
- **A segment must not decide where its own ends are.** `_intersection_of` and
  `MeetAnchor.position` ask `meeting_line(other)`, not `display_line()`. Two
  things it does: (1) grows the segment by `MEET_EPS` (1e-6) at each end, since
  a crossing *at* an end is the ordinary case and a zero-tolerance bounded test
  loses it to rounding — **measured, 1911 of 4000** random configurations; and
  (2) where `other` is a line that *makes* one of the bounding points, uses
  `unbounded_line()` instead. Without (2) there is a feedback loop, seen before
  it was fixed: drag the line outward, its crossing lands past the segment's
  end, the crossing is lost, the segment reopens, the crossing returns — the
  drawing a pass behind the drag. Crossings *not* bounding the segment do go
  away beyond the ends, which is the pre-existing "a crossing lives where the
  drawn parts meet" rule.
- **Segment ends are not dependencies.** `dependencies_of()` deliberately does
  not list them, though it does list the range *anchor*: a segment end is
  normally a point on the line (anchored to it, or a crossing of it), so the
  edge would close a cycle every time. The line's *position* isn't computed
  from them — only its drawing. The two consequences are handled by hand:
  `_detach_point_references` clears the segment when an end is deleted, and
  `_apply_meets` keeps a crossing that `_bounds_a_segment()`, alongside the
  labelled/hidden/depended-on cases.
- **Orientation lock**: `set_orientation_locked(True)` freezes direction (can
  move, can't rotate). The horizon and the vertical use this, and nothing
  else does — the mechanism is direction-agnostic, but there is no UI for
  locking a line at an arbitrary angle. Both are built by
  `_add_locked_line(start, end)`, which they share.
- Line properties dialog: color, thickness (cosmetic), dash style. The same
  thing from the console is `(format <element> <size> [<colour>] [<style or
  glow>])` → `LineItem.set_style()`, which the dialog now shares. Trailing
  arguments may be omitted, a **list** works, colours are hex or Qt names, and
  styles are `solid`/`dashed`/`dotted`/`dash-dot`/`dash-dot-dot`. The pen
  stays **cosmetic**, so thickness is screen pixels at any zoom.
- `(format …)` takes **points too** → `PointItem.set_display()`: size is the
  radius, and the fourth argument is the glow radius rather than a dash style.
  Which one it is is read off the argument — a number is a glow, anything else
  a style name — and a style with no line in the list (or a glow with no
  point) is refused rather than ignored. `(format (points) 3 red)` is the
  whole reason the form exists in that shape.
- **A crossing's formatting does not persist.** `scene_state.capture()` saves
  only points with no anchor; meets are recomputed on restore and come back
  in the default style. Formatting a free point survives, so the two behave
  differently through a reload. Pre-existing — the point dialog has always
  had it — but `(format (points) …)` makes it easy to hit. Fixing it means
  capturing each meet's style against its defining lines and reapplying after
  `recompute_intersections()`.
- Right-click a line → **Add Point to Line** adds a line-anchored point where
  you clicked (`CanvasScene.add_point_on_line_at`, which projects the click
  with `LineItem.closest_scene_point`). Unlike `add_point_on_line` it takes a
  position, not a fraction, so it works past the reference frame. Gated on
  `click_is_on_line()` only: **not** on selection, which was tried and removed
  — a new line isn't selected and any stray click clears the selection, so the
  natural flow (add a horizon, right-click it) never offered the command.
- The same entry appears in the **canvas** menu when the click is blank space
  within `CanvasScene.NEAR_LINE_PX` (40 screen px) of a selected line
  (`nearest_selected_line`, nearest wins). Without it the command is
  unreachable unless you hit the line's ~6px band, since a miss opens the
  canvas menu instead — which is what "the command doesn't appear" meant.
- **`(add-pencil <point> <count>)`** draws `count` lines through a point,
  evenly spaced, via `CanvasScene.add_pencil` → `add_projectivity`.
  **The step is 180°/count, not 360°/count, and that is geometry rather than
  a saving**: a line has no direction, so the line at 10° through a point and
  the line at 190° through it are the same line. The directions through a
  point fill half a turn. Dividing 360 would draw every line twice over for
  an even count — ten asked for, five drawn, each with a twin stacked exactly
  on it. The picture is unchanged: each line runs both ways, so n lines make
  2n rays evenly spaced right round, which is what "evenly spaced around the
  point" looks like. Verified with a pixel probe — a circle round the centre
  of a 12-line pencil crosses 24 bands.
  Hyphenated, not `(add pencil …)`, by the rule that split `add-line` off:
  `add`'s own subforms take numbers and this takes an element. `(add pencil
  …)` is kept as an error saying where it went, as `(add line …)` is.
  `PENCIL_LIMIT` is 360; the count must be whole.
- A point's menu offers **Add Line Through Point** (one line at
  `PointItem.NEW_LINE_ANGLE`, 45°), **Add Pencil…** (a count, defaulting to
  `PointItem.PENCIL_COUNT`, written as one `(add-pencil …)`) and **Add Lines
  Through Point…** (the `ProjectivityDialog` angles — the fuller form, with a
  start, an end and a splay, written as one `(add-line <angle> …)` per ray).
  All go through `add_projectivity`, so the
  lines are **pinned** to the point and it commits undo for them. Both are
  available on intersection points too: the lines are new, so nothing can
  depend on them yet and no cycle is possible. Note "Pin Lines Through Point" only pins *existing*
  lines — before this there was no way to *create* a line through a single
  point except the console.
- Select **two lines**, right-click either → **Add Point at Intersection**
  (`CanvasScene.meet_of`, console `(point <line> <line>)`). It *finds* the
  meet rather than creating one — since stage 3 a point already exists wherever
  lines cross — and shows it if hidden. Disabled with a reason when more than
  two lines are selected. Fires the console command, like Add Horizon.
- Right-click blank canvas → **Add Free Point** (`CanvasScene.add_free_point`)
  adds an unattached point there, **Add Horizon** a horizontal
  orientation-locked line at the clicked height, and **Add Vertical** the
  same a quarter turn round at the clicked width (`add_vertical_at`).
- **Dragging writes the script too** (`_log_drag`, called from
  `end_item_drag`). Menu actions were the easy half; the way a figure is
  actually made is by moving things, and a drag used to leave nothing behind
  — you could noodle your way into a diagram, save it, and find the script
  rebuilt everything in its first position. One command is written **when the
  gesture ends**, from the `(item, position at the press)` pairs
  `begin_item_drag` collected, not one per mouse-move; an item that ended
  where it started writes nothing. `end_item_drag` clears `_drag_items`
  *before* logging, so nothing the command sets off finds a drag apparently
  still in flight. The re-run lands the item where it already is, so
  `commit_undo`'s "nothing actually changed" check leaves a drag at **one**
  undo step — measured.
  **Only a point snapped to a line so far**
  (`PointItem.slides_on_line()` → `(move-snapped-point <point> <fraction>)`):
  its position is a single number, the fraction along its line, which is what
  the command takes. A free point, a label's offset and a group have no
  command to their name yet and are **passed over rather than guessed at** —
  that is the next piece, and the goal is every canvas action logged.
- `CanvasScene.slide_point_to(point, fraction)` moves the **anchor's
  parameter**, not the point; the point follows through `sync_to_anchor`, and
  `itemChange` notifies as usual so dependents come with it. It **honours a
  locked `LineAnchor`** and returns False — locking says "hold it here", and
  a command that moved it anyway would make the lock a suggestion. The form
  refuses first, with the remedy (Unlock From Line) in the message.
  `position_along_line()` is the exact inverse of `fraction_along_line()`,
  shared with `add_point_on_line`, so a position read off the canvas and one
  named in a command mean the same thing.
- **Canvas actions should run as console commands.** `MainWindow` hands the
  scene `console.run_command` via `set_command_runner()`; an action calls
  `scene.run_as_command("(…)")`, which returns False when no runner is set so
  the caller can fall back to doing the work directly (keeps the scene usable
  headless). **Every canvas action with a console equivalent now does this**
  — a figure built by clicking replays as one built by typing. Conversions
  live on the scene: `canvas_fractions()`, `horizon_fraction_at()`,
  `vertical_fraction_at()`,
  `fraction_along_line()`, `point_id()`/`line_id()`/`element_id()`. Deleting
  several points writes `(rm …)` **highest id first**, since removing one
  renumbers those after it. A label containing `"` is applied directly — the
  s-expression reader has no escapes. Still with no console form, so they
  write nothing: visible range, Snap Point to Line, Lock to Line, Pin Lines
  Through Point. (Show Full Line now writes `(segment <line> -full)`.) (Display properties now have one —
  `(format …)` — though the dialogs themselves still don't route through it.)
- `(add point …)` and `(point <line> <fraction>)` take fractions **outside
  0-1** too (`_as_canvas_fraction`), for the same reason `(add horizon …)`
  does: a click outside the frame is ordinary and the menu must be able to
  express it. `(move-snapped-point …)` shares it, through the same
  `position_along_line`, which is plain linear extrapolation and has no cap —
  `(point L1 1000)` lands 1.2M units out and nothing minds.
  **The frame bounds the ruler, not the line**, which is the sentence three
  places had been missing: `(help)`, both usage messages and the guide each
  stopped at "0 = its left end, 1 = its right", and `add_point_on_line`'s
  docstring said "from 0 to 1" outright, so a capability that had always
  worked read as absent. Nothing in the code changed to fix that.
- `(add horizon …)` and `(add vertical …)` accept fractions **outside 0-1**
  (beyond the frame) via `_as_canvas_fraction`; `_as_fraction` stays strict
  for the other forms.
  Clicking outside the frame is ordinary, so the command had to allow it. The scene's `contextMenuEvent` routes to the
  topmost label/point/line first, so this is only reached on empty space.
- **Nothing may leave the scene while a mouse gesture is in flight, and Prism
  moves the selection itself.** A drag ran `PointItem.itemChange` →
  `recompute_intersections` → `_apply_meets`, which `removeItem()`d a marker
  whose lines had stopped meeting — freeing it while Qt was still working on
  it. The crash reports say exactly where: in `QGraphicsItem::setPos`, at the
  instruction after `itemChange(ItemPositionChange)` returns, reloading
  `this->d_ptr` to compare the new position with the old. `x0` is 0 there: the
  item was freed inside its own `itemChange` and its memory had been recycled.
  `EXC_BAD_ACCESS`, no traceback, the app simply dies. Two things keep that
  shut, and both are needed:
    * `drag_items` does the moving. Qt's own `QGraphicsItem::mouseMoveEvent`
      walks a **raw** `QList<QGraphicsItem*>` of the selected items, taken
      before it hands control to any `itemChange`. Prism walks its own list
      instead, holding the items as Python references — which is also what
      keeps a `removeItem`'d item alive, since that hands ownership back to
      Python — and skipping anything that has left the canvas. `PointItem`,
      `GroupItem` and `LabelItem` route their `mouseMoveEvent` through it;
      lines were never in that loop (`ItemIsMovable` is off) and handle their
      own drags.
    * `_retire_point` only *hides* a point while `_mid_gesture()` — any event
      being delivered, or a drag between press and release — and keeps a
      reference to it. `_sweep_retired_meets` removes them once the gesture
      is over. Before this, a drag over a busy figure destroyed markers
      between one move event and the next, dozens of times a gesture. Every
      removal of computed geometry goes through it: intersection markers, and
      a point at infinity whose last line has gone.
  Adding items mid-gesture is fine; freeing them is not. Anything new that
  deletes geometry from a signal or an `itemChange` has to go the same way.
- Testing gotcha: `QMenu.exec` **can't be monkeypatched** (it's a C++ method —
  the real modal menu opens and the test hangs). Patch the module's name
  instead: `prism.items.line_item.QMenu = FakeMenu`. And re-fetch items after
  an undo: the snapshot rebuild deletes the C++ objects behind stale wrappers.

### Intersections

- The scene auto-maintains one point per **place** where lines meet, in
  `_meets` (see **Stage 3** above). Reused across recomputes so a selection or
  label sticks; kept but undefined when the crossing goes and something
  depends on it, is labelled or is hidden; a crossing coincident with an
  existing point is skipped — that point *is* the meet.
- `auto_label` labels meets **too** (it used to skip them). A
  label follows its marker as the lines move and through undo/redo, but a
  crossing that stops existing takes its label with it — the marker that comes
  back is a new one.

### Undo/redo & persistence

- `prism/scene_state.py` snapshots/restores the **whole scene** as plain data
  (also groundwork for save/load). Undo = snapshot after each action + rebuild.
  Intersections are recomputed, not stored — **except their labels**, which are
  the user's work: `capture` stores them under `"crossings"` keyed by the pair
  of line indices, and `_restore_crossing_labels` re-applies them after the
  recompute. Without that, labelling a crossing didn't survive undo/redo. `CanvasScene.commit_undo()` is
  called from actions/drags/dialogs; it no-ops when state is unchanged.

## The model layer (`prism/model/`)

A representation of the figure that knows nothing about drawing it, built
**redundantly beside the scene** and promoted a piece at a time. Phase 0 only:
`prism/model/geometry.py` exists, and **nothing in the app imports it yet**.

- **The rule deciding what belongs there: if zooming changes it, it is not
  model.** Positions, relations, defined-ness, identity and *geometric*
  tolerances are the figure's; visible range, colour, selection, `HIT_PX`,
  `SNAP_PX` are the canvas'. `fuse-crossings` was this rule being broken — a
  distance measured on screen deciding the identity of a point.
- **Nothing under `prism.model` imports Qt.** That is the enforcement, not a
  preference: it keeps the geometry testable in milliseconds and makes the
  split impossible to violate quietly.

### The plane and its centre

One infinite plane, centre at `(0, 0)`, every ordinary point given as its
distance along and up from there. **The centre is bookkeeping, not geometry**
— a chart, which nothing in the console language names or can. Projectively
there is no centre to the plane (any point goes to any other under a
projectivity), so this does not contradict *no metric grid or origin axes*: a
construction wanting an origin adds a point and uses that. Say so if anyone
proposes building on `(0, 0)`.

### A point is `(x, y, angle)`

Chosen by Daniel over homogeneous `(x, y, w)`, after both were built and
measured. The trade is recorded here because it is easy to re-litigate.

- **Ordinary point**: numbers for `x` and `y`, plus a **bearing** in `[0, 2π)`,
  counter-clockwise from the horizon. The bearing is **derived in
  `__post_init__` and overwrites whatever was passed**, so it can never
  contradict the place. Read it; never set it.
- **Ideal point**: `None` for both `x` and `y` — there is no place to measure
  — plus the **direction** it stands for, folded into `[0, π)`. The angle is
  the whole of the point there.
- **The two ranges differ deliberately.** A bearing has a side: `(3, 4)` and
  `(-3, -4)` are different points, so it runs to 2π. A direction has none: the
  place where parallels meet is one point, not two, so it folds at π.
- `x` and `y` are **both numbers or both None**; a half-placed point raises at
  construction.
- **Naming a point** — three module-level functions, which are the front door;
  `Point.at` / `Point.ideal` are the same thing for when the class is what you
  have, and the module is functions throughout:

  ```python
  point_at(x, y)                # absolute coordinates, from the chart's centre
  ideal_point(radians)          # a point at infinity, by direction
  ideal_point_degrees(45)       # the same, in degrees; stored as radians
  ```

  Radians and degrees are **named apart** rather than flagged, so neither call
  site can be misread as the other. The *readers* (`direction_angle`, the
  `angle` field) stay radians.
- `place(p)` returns `None` for an ideal point — the null at the boundary,
  where the question has no answer.
- **A non-finite coordinate is refused**, pointing at `ideal_point`. This pair
  of functions invites `point_at(float("inf"), 0)`, which used to sail through
  and give a point claiming to be placed but not being; `nan` gave a `nan`
  bearing that poisoned everything downstream. **A point at infinity is not a
  point with an infinite coordinate — it has no place at all.**

**What this gains.** The representation is **canonical**, one triple per point,
so there is nothing to rescale and no overflow: `meet` divides the weight out
at every crossing, which holds coordinates to the size of the figure. Measured:
a two-perspectivity projectivity iterated **200 steps** stays bounded and
tracks exact `Fraction` arithmetic to 2.8e-14. Homogeneous coordinates grow
~5e4 a step and reach `inf` by step 60 unless explicitly rescaled. A direction
is also readable straight off a point, which is what Daniel wanted it for.

**What it costs.** Three things, all paid inside this module:

1. **`join` and `meet` are two implementations, not one.** Points and lines
   have different shapes now, so duality is stated twice rather than embodied
   once, and each carries the `None` cases — a join branches on whether either
   end is ideal, a meet on whether the lines are parallel.
2. **Degeneracy stops being tolerance-free in one case.** Folding an angle
   into `[0, π)` rounds, so two routes to one direction are never
   bit-identical and `join` of two ideal points must compare against
   `PARALLEL_EPS`. Over `(x, y, w)` that case was exact — proportional triples
   cancel to exactly zero. This is a tolerance the *representation* introduces,
   not one the geometry demands.
3. **A matrix projectivity needs conversion.** `(x, y, w)` made one a matrix
   multiply. Here it is convert → multiply → convert, with a branch on the
   weight (see `to_triple`/`from_triple` in the tests). Prism keeps the
   *relation* rather than the matrix, so nothing in the app needs this — but a
   future `(matrix …)` form would.

Cost in time is small: +13% on the 48-line sweep (0.538ms against 0.478ms for
1128 crossings), 2x on bare point construction from the `atan2`. Both are ~200x
under `_intersection_of`'s 96.2ms on the same figure, so performance does not
pick between them.

### Still no `==`

The representation is canonical, so `==` would no longer *lie* about
projective identity the way it would over homogeneous coordinates. It stays
refused for the plainer reason that these are floats: two points computed by
different routes to one place differ in the last bits, so `==` answers `False`
while `if p in seen` quietly goes wrong — measured, the coordinates differ in
over half of random figures. `Point` and `Line` raise on `==` and are
unhashable. **Identity lives on the node, never on the triple.**

### Which tolerances may be constants

- An angle is scale-free, so `PARALLEL_EPS = 1e-6` ports unchanged from
  `LineItem`.
- A distance in coordinate units is comparable with other such distances, so
  `CONCURRENT_EPS = 1e-6` ports unchanged from `CanvasScene`.
- But the obvious single test for *same line* — the sine between whole
  coefficient triples — mixes direction with offset, and the offset carries the
  figure's units: **measured, it swings six orders of magnitude when one
  unchanged configuration is translated from the origin to a megapixel out.**
  So `same_line` runs two tests, angle as an angle and offset as a distance.
  **Classify a tolerance before moving it.**

### Distances, and where there are none

**A distance is only between ordinary things.** An ideal point has no place, so
`distance`/`separation` answer `inf` there *even when the point lies on the
line*; `on_line` owns that case and compares directions by angle. This was a
real bug first time round — an exact residual test reported `inf` for a point
that was on the line — caught by the properties.

### The conditioning choice, and its asymmetry

`concurrence`/`collinearity` combine the **best-conditioned pair**, not the
first two. The reason differs by side, and fault injection is what established
that:

- **For lines it is genuinely conditioning.** `meet` divides by
  `a1·b2 - a2·b1`, which cancels catastrophically for near-coincident lines, so
  three lines two of which nearly coincide would answer from rounding noise.
- **For points it is not.** `join` hands its small differences to `_as_line`,
  which divides by the largest of them and keeps the ratio — measured, joining
  two points 1e-7 apart at a coordinate of 1e6 still puts the third *exactly*
  on the line. What `_best_points` earns is **totality**: three points two of
  which coincide are collinear, and joining that pair would raise instead of
  answering 0.0.

Two parallels among three still give a genuine finite miss, because a crossing
pair is preferred.

### Numeric incidence is not `lines_through`

The canvas reports *recorded relations*: a line that merely passes through a
point is not through it. **`on_line` must never answer `(points-on …)`**, or
every figure built on one changes meaning. Decided: when the model takes over,
`commands.py` unions the model's geometric relations with the scene's drawing
relations (`range_anchor`, `bounded_by`), since it is the layer that already
knows about drawing.

### The figure (`prism/model/figure.py`)

Where identity lives. The geometry module is values — a point is three numbers
with no history; a figure's points and lines are **nodes with stable ids**,
either *free* (numbers a drag may write) or *derived* (a rule plus the ids it
reads). `add_point`, `add_ideal_point(_degrees)`, `add_line`, `add_crossing`,
`remove`; `point(id)` / `line(id)` evaluate.

- **Incidence is the construction graph read backwards.** What a node is
  incident to is exactly what it is built from — the line through P and Q
  passes through P and Q; the crossing of L and M lies on both. So there is
  **one** index, recorded in both directions in a single loop, and
  `points_on` / `lines_through` / `is_on` are three readings of it that
  *cannot* disagree. Measured: `points_on` 0.3µs and `is_on` 0.1µs against the
  canvas' 27µs `lines_through` scan — 90x and 270x.
- **The index is rebuilt whole on every change**, 18µs at 97 lines. Nothing to
  gain from incremental maintenance, a class of staleness bug to lose.
- **`incident_to()` is declared separately from the refs**, even though every
  node returns the same tuple for both. The day a node breaks it (the image of
  a point under a projectivity is built from a projectivity it does not lie
  on) only that node changes.

#### Crossings: one per other line, computed not stored

Two distinct lines meet at **exactly one** point, parallels included, so
`crossings_of(line)` returns precisely one entry per other line, no
exceptions — asserted as an invariant over random figures, pencils and
undefined lines alike. An entry's point is `None` only when a line is
undefined or the two nodes are the same line (which cross at every one of
their points, not at one).

**They are derived.** Holding them is quadratic and Prism's own figures are
the worst case: 97 lines through one point give 97 × 96 = **9,312 entries at
one place**, 34ms and 1.6MB *per change*. Computing one line's 96 crossings
costs 52µs. A crossing worth *building on* is a different thing from one worth
*knowing about* — `add_crossing` promotes a pair to a node, which then has an
id, can be labelled, and appears in `points_on` like any other point.

#### Undefined

A node keeps its identity when its definition stops holding; `point()` /
`line()` answer `None`, as `Anchor.position()` does, and it cascades.

#### Two guards proven inert and kept anyway

Injection found both; they are documented in the module rather than deleted.

1. **The kind filter in `_of_kind` excludes nothing**, because the index is
   bipartite — a `JoinLine` reads points, a `Crossing` reads lines, free nodes
   read nothing, so every edge runs point-to-line. Kept because it is what
   makes `points_on` and `lines_through` correct *by construction*;
   `test_the_index_is_bipartite` records the fact.
2. **Clearing the value cache in `_reindex` cannot currently matter** —
   adding a node can't change an existing node's value, and removing one is
   refused while anything reads it. A guard for the drag phase 1 still owes.
   `test_nothing_can_currently_stale_the_value_cache` asserts no mutator
   exists yet and **is meant to fail** the day one does. The memo itself is
   not inert: it keeps a diamond-shaped graph linear in depth.

**Still owed by phase 1**: the write-back path — a mutation that moves a free
point — plus `PointOn(line, t)` for a point sliding along a line.

### Tests (`tests/`)

New with the model layer, and a departure from the scratchpad harnesses: the
model needs no Qt, so its tests are cheap, tracked and run in under 0.2s with
the standard library alone.

```
./.venv/bin/python -m unittest discover -s tests -v
```

101 checks across `test_geometry.py` and `test_figure.py`, **fault-injected
26 ways: 24 caught, 2 proven inert and kept with the reasons recorded**. Properties over
thousands of random figures rather than examples, plus theorems checked to the
bit: Desargues, Pappus, a perspectivity's joins through its centre, Coxeter
4.31, and incidence preserved under random projective transforms.

**Two injections missed on the first pass, and both pointed at missing checks
rather than dead code** — the ideal line passed as `meet`'s *first* argument
(every test had it second), and a duplicate point among three. Both now
tested. The same pass also proved a docstring claim false: `_best_points` was
documented as a conditioning choice, which measurement contradicted.

## The console (S-expression CLI)

- Commands are **S-expressions**; forms **return the element they create**, so
  they compose: `(add-line 260 (point L1 2/3))`.
- Reader: `prism/sexpr.py`. `;` starts a remark to end of line, **and ends an
  atom**, as in lisp — so `(rm P1;why)` loses its `)` to the remark and reports
  a missing bracket, which is what lisp does too. A `;` inside `"quoted text"`
  is ordinary text, since the quote branch is tried first. Interpreter:
  `prism/commands.py` (`run()` returns `(output, ok)`; `is_recordable`).
- Commands so far: `(add point <across> <down>)`, `(add horizon <fraction>)`,
  `(add vertical <fraction>)`,
  `(add-line <angle> <points>)`, `(add-line <points> <points>)`,
  `(point <line> <fraction>)`, `(point <line> <line>)`, `(rm <element>)`,
  `(label <element> <text>)`, `(label -auto|-clear)`, `(hide …)`, `(show …)`,
  `(list <element> …)`, `(define <name> <value>)`, `(clear)`,
  `(add-pencil <point> <count>)`, `(style "<script>")`,
  `(canvas <property> <value>)`,
  `(format <element> -default)`,
  `(move-snapped-point <point> <fraction>)`,
  `(segment <line> <point> <point>)`, `(segment <line> -full)`,
  `(segment <segment>)`, `(segment-on <line> <point> <point>)`,
  `(add-range <segment> <count>)`,
  `(points-between <line> <point> <point>)`, `(pairs <function> <list>)`,
  `(canvas fuse-crossings true|false)`,
  `(draw-triangle <p> <p> <p>)`, `(ls [-points|-lines])`, `(range <from>
  <to> <step>)`, `(help)`.
- **Numbers are values**, not only element names: `(list …)` gathers them,
  `(define tilt 30)` names one, and `(range <from> <to> <step>)` builds a
  list of them — which is what `(map …)` had no way to walk when the thing
  varying is a *position* rather than a point
  (`(map (lambda (d) (add point 3/10 d)) (range 2/10 9/10 1/10))`). Three
  things this touched: `_as_number()` reads fractions where `_as_float()`
  can't (`float("1/10")` raises); `_surviving()` must not prune numbers out
  of a named list, since `_on_canvas()` calls `.scene()` on them; and
  `_number_text()` (`:g`) keeps 0.30000000000000004 out of the echo.
  `(range …)` includes **both ends** (tolerance 1e-9 on the count, or 9/10
  by tenths from 2/10 stops one short), ignores the step's sign, walks
  either direction, and caps at `RANGE_LIMIT` (200).
- **A pair is a value, not a list of two, and that is forced.** Lists here
  are flat — `(list …)` and `(map …)` both flatten, which is what lets forms
  compose without anyone thinking about depth — so `(list (list P1 P2) (list
  P3 P4))` gives `(P1 P2 P3 P4)` and there is no nested list to hold a
  correspondence in. `Pair` therefore sits beside `Segment` as a value, and a
  list of pairs stays as flat as every other list. Making lists nest instead
  was never on: it would change a documented rule the whole language leans on.
- **`_flatten()._opened()` is the only place a pair opens.** A pair reads as
  its two elements wherever elements are wanted, so `(format <pairs> …)`,
  `(map join <pairs>)` and the rest work without knowing what a pair is. A
  matching branch in `_as_list()` was written and deleted: no form can be
  handed a *bare* pair (the only thing that makes pairs makes a list of
  them), so it was a second mechanism for one rule — and the fault injection
  that removed it changed nothing, which is how it was found.
- **`(pairs …)` is `(map …)` keeping the question beside the answer.** `(map
  …)` drops the inputs, which is right when the outputs are the drawing;
  a correspondence is the other case, since *which* point goes to which is
  the whole content of a projectivity. It demands one answer per element —
  a function drawing several lines per point is sent to `(map …)`. It is
  **not** in `NON_RECORDING`: calling a projectivity draws joins and takes
  crossings, so it builds.
- **`_surviving()`'s list branch now goes through `_still_held()`**, which
  drops a pair when **either** half leaves the canvas — half a correspondence
  is not one. `ElementsPanel._describe_value` recurses for list items rather
  than calling `element_id` on each, so a pair inside a named list prints as
  `(P2 P7)` instead of `(? ?)`.
- **Segments: `(segment …)` draws, `(segment-on …)` names.** The two words
  differ by `-on` because they are the same part of the same line — the
  drawing of it, and the thing itself. `Segment` is a value class beside
  `Perspectivity`/`Projectivity`, holding the **points** rather than their
  positions, so it follows its ends as they move; `(define s (segment-on …))`
  names it, `(segment s)` draws it, `_as_segment()` also accepts a line whose
  drawing is already cut down (`segment_ends()`), so `(add-range L1 10)` works
  after `(segment L1 P1 P2)`. Reusing `(segment …)` itself as the value former
  was rejected: it would force a drawing change on anyone who only wanted to
  name a span, and would change an existing form's return type.
- **A named value must be added in four places or it misbehaves quietly.**
  `Segment` cost edits to `_render`/`_element_name`/`_describe` (so it reads
  back as `(segment-on L1 P1 P2)` rather than a Python repr), `_form_define`
  (so `.name` is set and messages can say "s can't be used"), `_surviving()`
  (**the one that bites**: anything not in that pass-through tuple falls to
  `_on_canvas()`, which calls `shiboken6.isValid()` on a plain Python object)
  and `NON_RECORDING` (it builds nothing, so a script must not keep it as a
  step). `ElementsPanel._describe_value` is a fifth, and `Projectivity` had
  been missing from it — both now render through `described()`.
- **`(add-range <segment> <n>)` places n points *between* the ends**, cutting
  the segment into n+1 equal steps. Not n steps: the ends are already points,
  so including them would stack a duplicate on each — PB-4's complaint,
  arrived at from the other direction. Even spacing is Euclidean along the
  line and the docs say so outright; it is the division
  `(point <line> <fraction>)` already measures in, not a projective claim.
  The placing goes through `CanvasScene.add_points_along()`, which recomputes
  crossings and commits undo **once** at the end, as `add_projectivity()`
  does: the sweep is over every pair of lines, so doing it per point is what
  made a long range slow, and per-point `commit_undo` would make one range
  twenty things to undo.
- **Two guards were written and then deleted for being unreachable.** A
  `start is end` check in `_segment_of` (`_flatten` keeps each element once,
  so `(segment-on L1 P1 P1)` arrives as *one* point and is turned away for
  being one rather than two) and a `len(placed) != count` check in
  `_form_add_range` (the fractions have just been measured, so
  `add_points_along` cannot come back short). Both were caught by the
  harness, not by reading. Two *distinct* points in the same place is the
  real case, and it is refused where it matters, in `(add-range …)`.
- **`(points-between …)` reads a range off a segment; `(add-range …)`
  writes one.** The same argument shapes, the same order (from the end named
  first), and the same rule about the ends — they are not in the list, which
  is what *between* says. It is a **question about the figure**, not a replay
  of the command that placed them: a crossing that arrived between the ends is
  in the list, and a point that has gone is not. Incidence is the same test
  `(points-on …)` applies, now factored out as `_lies_on()` so the three forms
  cannot drift; strictly-between is a `low < f < high` on the fraction along
  the line, which excludes the ends *and* anything stacked on one, so no
  explicit `is` check on the ends is wanted (one was not written, rather than
  written and deleted). The sort is stable, so two points in the same place
  keep canvas order.
- **`_segment_named_by(args, usage)` is how a segment is read off arguments**,
  shared by `(segment-on …)` and `(points-between …)`: one argument is a
  segment already (or a line drawn as one), two or more are a line and the two
  points that bound the part, and each form passes its own usage line. It made
  `(segment-on s)` give back `s`, which matches `(segment s)` accepting one
  whole and is the reason the helper is worth having over two copies of four
  lines.
- **`_as_count()` now takes `noun` and `limit`**, so the pencil and the range
  share it; `ADD_RANGE_LIMIT` is 200, as `(range …)`'s is.
- **`_angle_or_none()` must not evaluate its argument.** `(add-line …)`
  picks its form from the first argument, and the points branch evaluates
  that argument again — so evaluating it to test for a number would place
  two points for `(add-line (add point 1/2 1/2) …)`. It therefore only
  reads a literal number or a `_lookup()` of a bare word; a nested form
  yielding a number is deliberately not an angle.
- **Lists and names** (first step of triangle support): `(list …)` gathers
  elements into a Python list and **flattens** nested lists so they compose;
  `(define <name> <value>)` binds it in `CommandInterpreter._variables`.
  `_value()` resolves a bare word to a variable **before** falling through to
  labels/ids, so a defined name shadows a label of the same text. `_each()`
  applies a form to one element or to every element of a list — `rm`, `hide`,
  `show` and `label` use it (`label` numbers them: `V1 V2 V3`). `(rm <list>)`
  reads every name **before** removing anything, since ids are positional and
  would otherwise all print as `P1`.
  Variables are **in-memory only** — they don't survive a restart, while the
  canvas does. A script that defines what it needs is the durable form.
  A name outlives the elements it holds (clear the canvas, or `rm` a point),
  so `_surviving()` drops anything no longer on the canvas when the name is
  used, and says so plainly if nothing is left — otherwise the user sees
  `Internal C++ object (PointItem) already deleted`. `_on_canvas()` checks
  `shiboken6.isValid` **before** touching the wrapper at all.
- **`(add-line …)` always takes lists.** It replaced `(add line …)` outright
  — hyphenated, a form of its own rather than a kind of `add`, since `add`'s
  other subforms take numbers and this one takes elements. One-element lists
  are the plain case; longer ones draw the **cross product**, every point of
  the first list joined to every point of the second, which is how a net grows
  a round at a time. Bare points still work (`_flatten` treats one as a list of
  one), and the canvas menus emit the explicit list form so a recorded script
  teaches the shape. It reuses an existing side via `_join()`, skips a point
  paired with itself, and refuses above `JOIN_LIMIT` pairs.
  **`_existing_side()` is the dual of `lines-through`**: any line both points
  are *recorded* as lying on is their join, not just one bound to both (a line
  bound to both still wins). Two distinct points determine one line, so this is
  geometry, not a heuristic — and it needs no tolerance, since the relation is
  recorded rather than measured. The payoff is that the cross product needs no
  iteration form: `(add-line (points-on L1) (points-off L1 tri))` draws exactly
  the cevians, because each crossing is already joined to the two vertices of
  the side that made it. `add-line` and `(join …)` both **dedupe** their
  result, since one line can now answer for several pairs. `_only()` returns
  the bare line when just one came of it, so a single join prints and composes
  as it always did. `(add line …)` is kept **only** as an error that says where
  it went.
- **Functions** (`Lambda`, `(lambda …)`, `(map …)`): the language grows in
  itself rather than in Python. `_eval` evaluates a **list head** (inline
  application) and falls back to a *named* `Lambda` when the head isn't a
  built-in form — built-ins win, so the language can't be shadowed. Nothing
  needed adding to the reader: `_eval` never pre-evaluated arguments, so every
  form was already a special form and a lambda body is just the raw
  s-expressions kept for later.
  `_scope` is a stack of parameter frames; `_lookup()` walks it innermost-first
  then `_variables`, so parameters shadow defines which shadow labels. A
  `Lambda` captures `list(self._scope)` at creation and `_apply` **replaces**
  the stack with `callee.scope + [frame]` — lexical, not dynamic. That is why
  depth needs its own counter (`_depth` / `CALL_LIMIT`): the scope stack never
  grows for a function that calls itself, so counting frames would never catch
  runaway recursion (it dies inside Python instead).
  `_apply` also accepts a **built-in form's name**, so `(map hide …)` works;
  `map` flattens results and, when they are all strings, joins them as a
  message the way `_each` does. A `Lambda` is not a canvas item, so
  `_surviving()` must return it untouched — `shiboken6.isValid` on a non-Qt
  object is meaningless — and the Elements panel lists functions under their
  own **Functions** heading.
- `(clear)` empties the canvas but **keeps defined names and functions** — a
  list prunes itself through `_surviving()` on next use, and a `Lambda` never
  touched the canvas, so a script can clear and rebuild. The toolbar's Clear
  goes through `run_as_command("(clear)")` like the canvas menus, so it is
  written to the console; `clear_all()` already commits undo, so it is
  reversible.
- `(draw-triangle …)` takes three points **or a list of three** and joins
  them pairwise, returning the sides as a list. `_join()` **reuses an existing
  side** (a line bound to both points) rather than drawing a second one —
  triangles in a net share edges constantly. Collinear points and a repeated
  point are refused: in the projective sense three points on a line bound no
  triangle.
- The canvas inspector moved from `(list)` to **`(ls)`** so `(list …)` could
  be the constructor. `(list)` and `(list -points)` now explain the move
  rather than failing oddly. Nothing in saved scripts breaks: inspection
  commands were always in `NON_RECORDING`.
- `(label …)` delegates to `CanvasScene.label_element` / `auto_label` /
  `clear_labels`; the scene owns the convention (points upright, lines italic).
  `auto_label` and `clear_labels` now `commit_undo()` themselves — they didn't,
  so labelling from the canvas's right-click menu wasn't undoable and the next
  Ctrl+Z quietly rolled back a *real* action instead.
- `(rm <element>)` resolves points *or* lines (`resolve_element`) and delegates
  to `CanvasScene.remove_element`, which shares `_remove_geometry` with the
  Delete key: references come free rather than cascading. Intersection points
  are refused — they'd be recreated by the next recompute.
- Elements referenced by **label** (`A`, case-insensitive) or **`list` id**
  (`P1`, `L1`). Fractions accept `1/3` or `0.5`. Angles are **degrees clockwise
  from horizontal**. Canvas fractions: 0 = top/left, 1 = bottom/right, of the
  *reference frame*.
- **Scripts**: the console's **>>** button appends the session's *building*
  commands to the ScriptsPanel editor, which runs them.
  Opening, saving and the default folder are the **File menu**'s (see **The
  File menu (scripts)**; `prism/settings.py`, `PRISM_SCRIPTS_DIR` overrides;
  `.prism` text files).
  `prism/settings.py` also holds the book path/page (see **Panels → Book**) and
  the window layout.

## Projectivities, Coxeter's sense (`(perspectivity …)`, `(projectivity …)`)

- **The word is overloaded in this app, and that is unresolved.** The canvas
  menu's **Add Projectivity…** makes a *pencil* — lines through a point — which
  is not what Coxeter means. The console forms use the book's meaning: a
  correspondence between the points of one line and the points of another. The
  guide says so in a warning box rather than hiding it. Renaming the menu item
  to **Add Pencil…** would fix it and is a user-visible change, so it waits for
  Daniel.
- `(perspectivity <centre> <from> <to>)` is one perspectivity; `(projectivity
  <persp> …)` is their product, and the line between two steps is the **axis**
  (Coxeter's "intermediary line", §1.6 printed page 11; the axis theorem 4.31
  at §4.3, printed page 37). A perspectivity *is* a projectivity, so one class
  `Projectivity` holds a list of `Perspectivity` steps and a one-step chain is
  not a special case.
- **Which centre comes first is the thing people get wrong**, so it is checked
  rather than documented. To carry `l` to `n` by way of `m` with centres `A` on
  `l` and `C` on `n`, the *first* step is `(perspectivity C l m)`: each centre
  lies on the line the **other** step touches. A centre on its own source or
  target line is refused, because every join from a point on a line is that
  line again and the whole range would collapse to one point. The refusal
  explains the product rule, which is the only place a user meets it.
- **Steps chain on the line they share, not on an order written down.**
  `_chained()` turns a piece to meet the one before it — `reversed()` is the
  same centre with the lines swapped, the same joins, the same correspondence
  — so `(projectivity (perspectivity P1 L2 L4) (perspectivity P2 L3 L2))`
  builds the chain L4-L2-L3 instead of being refused for not joining up
  tail-to-head. It reads back written the way it was made, which is how you
  see which chain you got. Demanding `steps[-1].target is next.source` was
  reading "from" and "to" as a direction, when `Perspectivity` itself says
  they only name the lines.
- **Where both orientations would join up, what was written wins.** A piece
  already pointing the way the chain runs is left alone (`piece.target() is
  end and piece.source() is not end` — the second half is for a chain that
  comes *back* to the line it left, where both ends are the chain's end), and
  the first piece is turned only when the second asks it to and leaving it
  alone would not have joined up at all. So every chain that built before
  builds identically; this is purely additive.
- **Either line, either way.** Calling one on a point of the line it *ends*
  on runs it backwards — `(phi C)` is `A` when `(phi A)` is `C`. The
  correspondence has no direction; only the way it was written does.
  `Perspectivity.reversed()` swaps the two lines and keeps the centre (the
  join that carries a point one way carries it back), and
  `Projectivity.reversed()` reverses each step *and* their order — the product
  of the inverses in the opposite order. `_facing` reads the direction off the
  point rather than taking it as an argument, which is what lets `(map …)`,
  `(define …)` and a bare call all stay as they were.
  The one ambiguous case is a point on **both** end lines, which is where they
  cross. For a single perspectivity that is no ambiguity at all — the crossing
  corresponds to itself, both readings agree — and that is checked. For a
  longer chain the two readings differ, and **the written order wins**; the
  remedy for wanting the other is to write the product the other way round,
  which the guide shows. A refusal would have been the other option; it was
  rejected because the natural reading of a named map is the direction it was
  written in, and a refusal with a remedy the user must type anyway is just a
  slower way of getting there.
- **A projectivity is a value, which is why there is so little code.**
  `(define …)`, calling by name, and `(map …)` all came free: the only wiring
  was adding `Projectivity` beside `Lambda` in `_eval` and `_apply`. Both forms
  are in `NON_RECORDING` exactly as `lambda` is — they build nothing until
  called — while `(define …)` and a call are recorded.
- **Built from incidence, not coordinates.** A step draws the join
  (`_join`, which reuses an existing line) and takes `scene.meet_of(join,
  target)`. So the image is a real crossing and the whole correspondence holds
  when the figure is dragged — and mapping over a range doesn't stack lines.
  The price is that a step can fail where arithmetic would not, and those
  failures are reported rather than approximated.
- **`meet_of` was blind to a point already standing at the crossing**, and that
  was a pre-existing bug, not just an obstacle here: `(point L1 L2)` answered
  "they don't meet on the canvas — they cross off it" when the crossing was a
  labelled point, which is simply false. The sweep leaves such a point alone
  rather than stacking a marker on it. Fixed by also looking for a point that
  is **both** recorded on the two lines *and* standing where they cross.
  Either half alone is wrong: recorded relations alone admit a point that only
  anchors a line's visible range, which is *projected* onto the line rather
  than on it, and nearness alone admits a point that happens to sit at the
  crossing with the figure saying nothing of the sort. The place comes from a
  new `_crossing_place`, split out of `_intersection_of` — that one answers
  None for precisely this case, deliberately, to stop the sweep stacking a
  marker on a point already there, so it could not be the gate. Without all
  of this `phi(A)` cannot return `C`, which is the one pair the two centres
  are.
- **Crossing markers are not an exact oracle.** `_gather_meeting_places`
  coalesces places within `snap_radius` (12px) — that is what makes three
  concurrent lines meet once rather than three times — and a coalesced marker
  takes the *first* place found, with the extra lines appended to its anchor.
  Where a construction's own crossings come that close, the image is pulled
  onto its neighbour's place and is **no longer on the line it should be on**.
  Measured over a range of 19 points: 2 images came back up to **10.8px wrong,
  silently**. Now `MEET_DRIFT = 0.5` measures the image's distance from its
  target line and refuses, naming the fusion and the distance. 5 of the 19 are
  refused for a different and honest reason — the crossing lies outside the
  ±2000 scene rect. Every answered point is exact.
- The harness (`check_projectivity.py`, 55 checks) tests the **mathematics**,
  not the mechanics: `phi(A)` is `C`, and the cross-joins of two corresponding
  pairs meet on the axis (Coxeter 4.31) — computed from the returned points,
  to machine precision, because a marker's own position carries the coalescing
  error. It also asserts the standing property: over a range, **every answer
  is exact or refused, never quietly wrong**. Two fault injections confirmed
  it bites — removing the drift check fails "every answer is exact", and
  blinding `meet_of` fails both `phi(A) is C` and `(point L1 L2)`.
- Harness lesson worth keeping: **the sweep's crossing points take ids too**,
  so `P1` is whichever point the canvas numbers first — in a figure with two
  lines that is their crossing, not the point just added. A first version of
  this harness built its axis through `l·n` by accident and the cross-axis
  check read 6px off. Label points and refer to the labels.

## The File menu (scripts)

- **File** is the first menu, and every command in it acts on the **open
  script** — Prism's only documents are scripts, since the canvas keeps itself
  (see **The drawing, between sessions**). New Script / Open Prism Script… /
  Open Recent / Save Script / Save Script As… / Set Default Script Folder… /
  Use Current Script's Folder, on the standard `QKeySequence` shortcuts.
- **The menu settles itself in `aboutToShow`** (`_sync_file_menu`). What it
  offers depends on the open script's path, its dirty flag and what is on
  disk, none of which announces itself; reading those as the menu opens beats
  keeping four actions in step from afar. Open Recent is rebuilt there too.
- **The default scripts folder is a starting point, not a fence.**
  `settings.scripts_dir()` is where **Save Script As…** starts and where
  **Open** looks first; opening a script elsewhere changes nothing. Two ways to move
  it, both under File: a folder dialog, or **Use Current Script's Folder**,
  enabled only when the open script is somewhere else. It moved out of the
  Settings menu — one setting in two menus is only ever a question of which
  one is stale. `PRISM_SCRIPTS_DIR` still overrides, and
  `scripts_dir_is_fixed()` greys both commands out when it does (mirrors
  `shelf_is_fixed`).
- **Recent scripts** live in `settings.recent_scripts()` as a JSON list under
  `scripts/recent`, capped at `RECENT_LIMIT` (8). The getter **filters to
  files that still exist**, and `remember_script` writes that filtered list
  back, so a deleted script leaves for good rather than lingering. Menu text
  is the bare name, qualified with the parent folder only when two entries
  share one (`_recent_label`) — once scripts come from anywhere, two called
  `net` is ordinary.
- **The console's button is `>>`, and it appends to the buffer** rather than
  writing a file. `ConsolePanel.append_to_script()` hands `_recorded` to the
  handler `MainWindow` set with `set_append_handler` (a callable, not a
  signal, because the console needs the answer back — the script's name, or
  None); `ScriptsPanel.append_commands` puts the lines at the end of the
  editor, a blank line clear of what was there, and leaves the script
  **modified rather than written**. So a session can be read, tidied and
  thrown away before it reaches disk. `_recorded` is **cleared** on success,
  which is what makes a second press append only what came since.
  It replaced "Save Script…", which prompted for a name and wrote a file; the
  File menu does that now, and it did it better. With it went
  `ConsolePanel.scriptSaved` and `settings.save_script` / `script_path` /
  `safe_script_name` — the whole name-to-filename chain, since every script
  Prism writes now comes from the file it was read from or from a Save As
  dialog, and there is no name left to mangle.
- `settings.list_scripts()` is **gone** — nothing lists a folder any more.

## Canvas properties

- **`(canvas <property> <value>)`** is the one form for every property of the
  canvas itself; `(canvas)` lists them, `(canvas <property>)` reports one.
  One form rather than a `canvas-*` family, so the next property costs a name
  in `CANVAS_PROPERTIES` instead of a command. `(canvas-auto-intersect …)`
  and `(add auto-intersect …)` are both kept as errors saying where it went.
  `style` is **listed but not settable** here — it has `(style …)`, which
  reads the script and applies it.
- **`auto-intersect`** (`scene._auto_intersect`, persisted) decides whether
  `_apply_meets` **creates** a marker for a place no existing marker claims.
  Off, it skips creation and nothing else: markers already there are still
  claimed, updated and followed as their lines move, so what you asked for
  stays live.
- **`fuse-crossings`** (`scene._fuse_crossings`, persisted) decides what
  counts as **one place**. On, two crossings within `snap_radius()` are the
  one point, which is what makes three lines dragged to concur meet once; off,
  only `CONCURRENT_EPS` (1e-6 px) apart does. `crossing_tolerance()` is the
  one accessor, used by `_gather_meeting_places` (grouping crossings with each
  other) and by `_intersection_of` (a crossing landing on a point that was
  *placed*). Both are the same question — is this the same place — and both
  were asking it with the snap distance.
- **The snap distance was the wrong unit for it.** `snap_radius()` is
  `SNAP_PX / view scale`, so it is a distance **on screen**: zoom out and
  crossings that were distinct fuse, which made how many points a figure has
  depend on the zoom. That is a UI affordance being used as the geometric
  identity of a point.
- **The epsilon is set by measurement, not by taste.** Concurrence computes to
  ~1e-12 px, measured across cevians through a shared point, the diagonal
  triangle of a complete quadrangle, and a pencil of twelve — and a theorem's
  concurrence is as exact as a construction's, since both come out of the same
  doubles. The nearest genuinely distinct crossings in those same figures were
  25px apart. 1e-6 sits a million-fold clear of both.
- **Fusing made `(map phi r)` silently wrong**, which is what prompted the
  switch. The images of an evenly spaced range bunch towards a limit — the
  content of the subject — so sixteen points came back with four images
  between them. The `MEET_DRIFT` refusal in `_carry` catches only the part of
  that where the fused point also leaves the target line; below half a pixel
  it just answers wrongly. The refusal now names the switch.
- **It is a switch, not a new default.** Fusing stays on: a figure built by
  dragging wants three lines that *look* concurrent to meet once, and
  tightening it for everyone would take that away. Daniel chose the switch
  over tightening it globally and over tracking which lines a command built.
- **`(canvas auto-intersect false)` is its companion** for this kind of work.
  Each step of a chain draws a join and every join crosses every line, so a
  range of twelve carried across leaves 190 points with auto-intersect on and
  40 with it off — the same twelve images either way.
- **`_meet_is_spoken_for()`** is the keep-rule, pulled out of `_apply_meets`
  and now used by both it and the sweep: depended on, bounds a segment,
  labelled, hidden, **or asked for by name**. Switching auto-intersect off
  clears everything else (`_clear_unasked_meets`), so the clearing loses no
  work and switching back on restores the rest with their labels.
- **`PointItem._asked_for`** is the new reason, set by `_mark_meet_of()`,
  which `meet_of` falls through to when auto-intersect is off. It finds the
  place the same way the sweep does, so a third line already concurrent there
  joins the same point rather than a second appearing on top of it.
- **It is persisted on the crossing record, and restore has to *make* the
  marker.** With auto-intersect off the recompute marks nothing, so
  `_restore_crossing_labels` — which used to only decorate markers the
  recompute had built — now calls `scene.meet_of(...)` for a recorded
  crossing it can't find. Without that, reloading lost every crossing you had
  named. `capture` keeps a crossing that is labelled, hidden **or asked for**.
  `scene._auto_intersect` is restored *before* `recompute_intersections()`,
  which is what reads it.
- This is **"Next steps" item 3** (intersection-marker visibility control)
  done, for the case that matters: a dense net can now be built without
  hundreds of dots that say nothing about the construction.

## The canvas's style

- **A style is an ordinary `.prism` script of `(format …)` commands**, and
  the canvas keeps its **path**, not its contents (`scene._style_path`,
  persisted under `"style"`). That is the whole of what makes it reusable:
  several drawings share one script, and editing the script reaches them
  all. Nothing new to open, save or manage — it is a script, so the File
  menu, the Scripts panel and the scripts folder already handle it.
- **It is a default, not a one-off.** `settle_style()` runs from the top of
  `commit_undo()`, *before* the snapshot, so what an action drew is already
  dressed when the state is captured and undo steps between states that each
  look right. The guard that keeps this cheap is `_styled_mark` against
  `_seq_counter`: nothing has been **created** since the style last ran, so
  there is nothing to dress — which is why a drag, a relabel or a format
  doesn't set a sweep running. Measured at ~8% on a 77-element build.
- **A style pass takes no undo steps.** `_form_format` commits one per
  command, so `commit_undo()` returns early while `_styling_depth` is
  non-zero; the action that set the pass going takes the one snapshot.
- **Style commands run through the scene's own `CommandInterpreter`**, made
  on first use, *not* the console's. Through the console they would be
  echoed on every action and recorded into the next script saved. It also
  keeps a style self-contained: it cannot see the console's `(define …)`
  names, and the scene stays usable headless.
- **Formatting by hand wins, and keeps winning.** `PointItem.set_display`
  and `LineItem.set_style` each ask `scene.applying_default_style()`: if a
  style is being applied and the item `is_styled_by_hand()`, they **return
  without doing anything**; if it is *not* being applied, they set that flag.
  One rule in one place per kind, so it catches the command, both display
  dialogs and anything added later. `(format <element> -default)` →
  `reset_display()` / `reset_style()` hands it back.
  `_styling_depth` is a **count, not a flag**: a creation default applied
  inside a style pass would otherwise clear it on the way out.
- **Persisted per element** as `own_style`, defaulting to **False** when
  absent — a drawing written before styles was drawn plain, and reading its
  elements as "the user's own" would leave a newly attached style with
  nothing it was allowed to touch.
- `restore_style()` puts the attachment back **without running it**: a
  snapshot already holds every element's look, so re-reading the file once
  per undo step would buy nothing. `MainWindow.__init__` calls
  `apply_style()` once after `_restore_drawing()`, since the script may have
  been edited since the drawing was saved.
- **This closes the "a crossing's formatting does not persist" gap** for
  anything a style covers: markers are recomputed and then dressed afresh
  every time. A crossing formatted *by hand* still doesn't survive a reload —
  `capture()` stores only points with no anchor — which is unchanged.
- **A style may only say how things are drawn** (`STYLE_FORMS` = `format`,
  `define`). `_read_style` parses each line and drops anything else,
  returning `(commands, refused)`. This is not tidiness: **a style runs on
  every action**, so a building command in one adds another copy of what it
  makes each time — measured before it was shut, one `(add point …)` in a
  style turned a single action into two new points. Attaching names what it
  skipped and why; a later change to the file is reported only when the set
  of refusals *changes*, since a standing complaint on every action is noise.
  An unparseable line is skipped the same way and the rest still runs.
- Known wart, older than styles and now more visible: `(define <name>
  <colour>)` fails — `_form_define` reads its value as an element or a
  number, and `#bbbbbb` is neither, so it reports "No element named". Numbers
  bind fine. Fixing it means letting `_form_define` bind a literal that
  `QColor` accepts, which would make palettes-in-a-style work.
- **Planes come free.** A style is whatever `(format …)` accepts, so it
  governs exactly the kinds that command knows. When planes land, extending
  `_form_format` (and adding a `(planes)` enumerator) reaches styles with no
  change here.
- The older `scene._point_style` ("apply to all" in the point dialog, a
  default for points made later) still works and is applied *as a default*,
  so it does not mark a new point as the user's own. A style asserted
  afterwards wins over it.

## Exporting (`prism/svg_export.py`)

- **File → Export as SVG…** (Ctrl+Shift+E) writes **what the view shows** —
  same pan, same zoom, lines clipped at the same edges. Fit to Frame first
  for the reference frame. `QSvgGenerator`, from PySide6's own QtSvg, so no
  new dependency.
- **It renders the scene, not the view.** `view.render()` would bring
  `drawForeground` with it, and the off-screen point markers are a way of
  finding points, not part of the drawing.
- **It must paint the background itself.** `setBackgroundBrush` is on the
  *view*, so `scene.render()` leaves it out — and a point's glow is a disc
  **in the background colour**, drawn over the lines to cut them away behind
  the dot. Without the fill those discs are grey blobs on transparency.
  Checked by rendering the file back with `QSvgRenderer` and reading the
  corner pixel.
- **It lifts the selection** for the duration and puts it back in a
  `finally`. Selected items paint highlighted, and nobody wants orange in an
  exported figure.
- `QSvgGenerator` writes `width`/`height` in **millimetres**; the `viewBox`
  carries the pixel coordinate system. A test that pins the size should pin
  the viewBox.
- No console form, and that is the rule rather than an omission: exporting
  does not *build* anything, so it belongs with `(ls)` rather than with the
  commands a script replays. If one is ever added it goes in
  `NON_RECORDING`.
- The folder is remembered (`settings.export_dir`), since a drawing you
  export is one you export again.

## The Assistant (`prism/agent/`, `prism/agent_panel.py`)

- **It writes scripts; it does not touch the canvas.** A reply's fenced
  `prism` block goes to the **Scripts panel** through the same
  `append_commands` path the console's `>>` uses, and the user reads it and
  runs it. That is the whole safety story — no tools, no approval dialogs,
  nothing happening to a drawing unreviewed — and it is why this was worth
  building before a tool-using agent.
- **The command reference is read off the interpreter** (`(help)`), not
  written out in the prompt. A hand-copied reference goes stale the first
  time a form is added, and a stale one is worse than none: the model writes
  commands that don't exist, confidently. `ConsolePanel.interpreter()` exists
  for this.
- **Canvas state goes in the user turn, not the system prompt**
  (`canvas_context` → `(ls)`). The system prompt carries one
  `cache_control: ephemeral` breakpoint, and caching is a prefix match — put
  the canvas in there and every turn throws the cache away.
- **Threading**: `AgentWorker` is a `QThread` that owns the request and hands
  text back through signals, which Qt delivers on the GUI thread. Nothing in
  `prism/agent/` touches a widget or the scene. Mode A has no tools, so there
  is no marshalling the other way — that is the thing to get right if tools
  are ever added (a tool handler must hop to the GUI thread with
  `BlockingQueuedConnection`, and the GUI thread must then never block on the
  worker, or the two deadlock).
- **A turn that fails or is stopped is taken back out of the history.**
  Leaving the question in would send it again, unanswered, stacked on the
  next one; a half-streamed reply would be sent back as though finished.
- **Two backends, picked in the panel**: `OllamaBackend` (local, no account,
  stdlib `urllib` so no dependency) and `ClaudeBackend`. The picker re-asks
  Ollama's `/api/tags` **each time it is opened** — Ollama gets started and
  pulled from while Prism runs, so a list built at launch is wrong as often
  as not. Ollama is listed first and defaults, which is right for someone
  with no API key. The choice is remembered as `provider:model` (split on
  the *first* colon — Ollama names contain one).
- **Ollama needs `num_ctx` set explicitly** (`CONTEXT_TOKENS`, 8192). Its
  default context is small enough to cut off the command reference, which
  leaves the model guessing at a language it was never shown. It takes the
  system prompt as the first *message*, not a field.
- **`check_script()` reads a script against the real command table before it
  is offered**, and the panel says what won't run. This earns its keep: a 3B
  model writes `(add-horizon 1/3)` and a confident paragraph explaining it,
  and no amount of prompt text reliably stops it — measured over several
  rounds of tuning. Only **top-level heads** and parse errors are checked;
  nested heads would also flag a lambda's parameter list, and a check with
  false positives is one people learn to ignore. Said, never blocked.
- The prompt earns its length: the `add`-with-a-space versus hyphenated
  split, "parentheses mean a command" (a small model writes
  `(point L1 (2/3))`), and worked examples of building from an empty canvas
  (it reaches for `(point …)` where it needs `(add point …)`). Each of those
  came from a real failure against llama3.2, not from guessing.
- **The transcript is plain text in two faces.** Prose in a book serif
  (`PROSE_FAMILIES`: Charter where it exists — Anthropic's own Tiempos Text
  is licensed and on nobody's machine, and Charter is the closest thing that
  ships with macOS), scripts in `CODE_FAMILIES`. A `QSyntaxHighlighter`
  tracks the ``` fences with a block state and sets the face per line, so
  the document never stops being plain text and `toPlainText()` is still
  exactly what came back. Speaker lines are their own line and bold, because
  the old column padding (`f"{who:<7}"`) only lined up in a monospace font.
- **The question is on the right in a bubble, the reply on the left**, as in
  the Claude desktop app, in its warm palette (`PAPER`, `BUBBLE`, `CARD`,
  `INK`, light only). Which side a line falls on is a **property of its
  block format** (`ROLE_PROPERTY` → `ASKED` / `ANSWERED` / `NOTE`), so the
  document is still plain text — the block *state* was already taken by the
  highlighter's fences, and the two sit side by side without either knowing
  about the other. The "You" label went with the bubble: the side it is on
  says whose words they are, and a label as well says it twice. The reply
  keeps its name, since it may have come from Claude or from a local model.
- **A bubble is painted, not laid out.** No text block can have a corner
  radius, so `_TranscriptView.paintEvent` draws the rounded rect behind the
  glyphs, from runs gathered in `_cards()`. Only the **left** edge hugs the
  text; the right is the column's own edge, so a question long enough to
  wrap is a rectangle rather than a shape with a ragged right side. A script
  gets the same treatment as a card, which is what `END_SCRIPT` is for — the
  closing fence needs a state of its own so the card can include it while
  the line after it still reads "not in a script".
- **Flush left inside a bubble that is flush right** is the one thing a
  single block alignment cannot give: `AlignRight` hugs the bubble but
  leaves every line ragged down its left edge. So the lines are set
  `AlignLeft` and the **left margin** puts the bubble on the right —
  `_fit_bubbles()` measures each question at full bubble width and then
  gives it the margin that leaves room for its widest line and no more.
  Widening can't make a block wrap, so one pass settles it; it runs when a
  question lands and on every resize, behind a `_fitting` guard.
- `PAGE_MARGIN` is the document margin, and it is what a card is padded
  *into*: a script's lines are laid out by the document, so the only room
  its card has to breathe is the page's own margin.
- **The speaker line names the provider**, not "Claude" — saying Claude over
  a local model's reply is a plain lie about where the words came from.
  `SPEAKERS` must list any name `_speaker_name()` can return, or the
  highlighter won't bold it.
- **The API key is never Prism's.** The SDK reads it from the environment
  (`ANTHROPIC_API_KEY`, or an `ant auth login` profile). QSettings is a
  plaintext plist — nothing of the user's goes in it. `looks_configured()`
  only decides whether to show a hint; it never blocks a send, since a
  profile works with no environment variable at all.
- Model `claude-opus-5-5`, adaptive thinking with `display: "summarized"`
  (without it a long think is a silent pause that reads as a hang — the
  summary goes to the status line, not the transcript), `effort: medium`,
  streaming.
- `anthropic>=2.0` is the first dependency beyond PySide6. The panel degrades
  to a message if it is missing; Prism still runs.
- **A system prompt is a role plus the reference, and only the role is the
  user's.** `system_prompt(interpreter, role=None)` puts whichever role is
  in force in front of the help text; `ROLE` in `prism/agent/prompt.py` is
  the one Prism ships. The reference is not offered for editing at all — a
  model shown none invents forms, and one shown a stale copy invents them
  with a citation, which is the whole reason it is read off `(help)`.
- **The built-in role is never stored.** `assistant_prompts()` holds only
  what the user wrote, and `assistant_prompt_text()` returns **None** for
  the built-in rather than a copy of it, so a stored prompt cannot drift
  from the code it was copied out of. The choice is kept **by name**, and a
  name that is no longer there reads back as `""` — the built-in — so
  deleting the prompt in force needs no repair pass anywhere.
  An **empty** role is a legitimate thing to write (the reference alone), so
  the None/`""` distinction has to survive the whole path.
- **`PromptDialog`'s New copies what is shown, rather than opening blank.**
  The panel needs a reply in a particular shape — prose, then at most one
  fenced `prism` block, which is what `extract_script` looks for — and the
  surest way to keep that is to start from text that already says so. The
  dialog writes nothing: it hands back the whole set and the choice, so
  Cancel means what it says.
- **Changing instructions applies from the next turn, and says so in the
  transcript** when there is a conversation to say it about. The replies
  already there were given under the old ones; that is a fact of the
  conversation, not a fault in it. It also throws away Claude's prompt
  cache — the system prompt *is* the cached prefix — so switching mid-chat
  costs a full uncached turn.
- **Measured, worth remembering**: llama3.2 is sensitive to prompt edits out
  of all proportion. Prism's own role plus **one** inserted bullet (write
  remarks in Latin) made it invent a form on three runs in four —
  `(add-horizon …)` twice, `(add-point …)` once — where the role as shipped
  wrote a runnable script; and it ignored the Latin anyway. `check_script`
  caught every one and the canvas stayed empty. This is the
  evidence for "said, never blocked" and for the dialog's note about
  keeping the fenced-block ask.
- **The backlog is the second thing a reply can carry.** A fenced block
  tagged `issue` is a report of something wrong with Prism itself;
  `extract_issue` finds it and **Log to Backlog** writes it to
  `BACKLOG.md`. Same bargain as a script: the model writes words, Prism
  writes files, the person reads them in between. A reply carries a script
  or a report, never both, and unlike a script there is **no untagged
  fallback** — a script that lost its tag is still recognisably a script,
  but a paragraph in a fence is just a paragraph, and filing one as a bug
  report would be making things up.
- **The offer to log sits on the thing it would log.** A drafted report
  gets a `→` (`_LogMark`, parented to the transcript's **viewport** so it
  scrolls with its card) in the corner of its card, and the bottom button
  hides — with `setRetainSizeWhenHidden(True)`, so the row does not
  shuffle. This was not a preference: the very first report drafted in
  anger went unlogged because the button was at the bottom of the panel,
  where it read as being about the panel. The button at rest has a ring
  and ink-dark glyph rather than a bare grey arrow, for the same reason.
  Telling a report's card from a script's needs the **fence tag**, so the
  highlighter carries `IN_ISSUE`/`END_ISSUE` beside `IN_SCRIPT`/
  `END_SCRIPT` and `_kind_of` turns those into the `REPORTED` card kind.
- **Three things the offer can log, in order**: the drafted report, what
  is typed in the box, or `_last_asked` — the last question, word for word.
  The third is not a nicety. Sending empties the box, so a model that
  answers a bug report in prose leaves nothing to log, and retyping a bug
  you have just described is how a backlog stops being kept. After a
  successful log all three are cleared, so a second press cannot file the
  same words twice.
- **A drafted entry also carries `> Reported as:` — the words actually
  said.** Measured against llama3.2: of two live runs, one wrote no fenced
  block at all and one wrote a block whose title named the wrong panel
  entirely (it had blended the report with the example in the prompt). The
  plumbing was right both times; the prose was not. A 3B model drafts a
  report about as well as it writes a script, which is to say read it
  before you press the button — and whatever it writes, the sentence you
  actually typed is in the file underneath it.
- **The example in the prompt must not be a bug that actually exists**, or
  a small model's parroting is indistinguishable from its understanding.
  That is how the first version of this was mis-measured.
- `prism/backlog.py` is plain file handling, no Qt: appended to and never
  rewritten, because the file is one a coding session is likely to have
  open and be editing statuses in, and an append is the one write that
  cannot lose somebody else's. `head_commit()` reads `.git` **directly**
  rather than shelling out to git — an app that runs a subprocess on a
  button press is an app that hangs when the subprocess does.
- **The assistant can look things up in the books, and turn the reader.**
  Two more fences: a ```` ```find ```` block is a search (Prism runs it and
  puts the results back as the **next turn**), and a ```` ```book ```` block
  naming a book and a printed page turns the Book panel there. See **The
  books, searchable** for the index behind them.
- **Fences rather than tool calling, deliberately.** A 3B local model cannot
  keep to a JSON tool protocol — measured repeatedly on llama3.2, which
  mangles even the single `issue` block — but it can write a fenced block,
  because that is the only thing the panel has ever asked of it. The round
  trip is the same mechanism as a first question: `_start_worker` was lifted
  out of `send` so a looked-up answer is delivered by exactly the same path.
- **Turning a page is the one thing the assistant may simply do.** Reading a
  book is not an action anybody needs protecting from, and it is undone by
  turning back — so unlike a script, it needs no button. It still goes
  through the console's own `(book …)` form, so the assistant turning a page
  is the same act as typing it, and the interpreter stays the only thing
  holding the panel.
- **`SEARCH_ROUNDS` is 2**: one search and one chance to narrow it. Without
  a cap, a model that cannot find a thing searches for it until the context
  runs out; after the cap the status says it searched twice and is answering
  from what it has.
- **A search goes two places on purpose** — into the next turn, which the
  model reads, and into the transcript as a note, which is what makes the
  answer checkable. An assistant that quotes a page nobody saw it find is
  one you have to take on trust.
- **Known wrinkle, not yet decided**: the books section lives in the
  **role**, as the `issue` instructions do, so a custom prompt written
  before this (or from scratch) will not know the two fences exist — the
  mechanism still works, but nothing tells the model to use it. The command
  reference avoids this by being appended rather than written; whether
  Prism's *protocols* should be appended the same way is the open question.
- **This is "Mode A"** of the design we settled on: conversational, no tools.
  Mode B — the model driving the canvas through `run_prism_command`, with a
  `look_at_canvas` screenshot tool — is the next step, and `backends.py`'s
  seam is the **turn**, so a local model slots in by implementing
  `stream_turn` alone.

## The books, searchable (`prism/library.py`)

- **The shelf is searchable by content**, because the question a reader has
  is "where does Coxeter prove the fundamental theorem", not "what is on
  page 95". Both books carry a text layer — they are scans, but OCR'd ones
  — so `QPdfDocument.getAllText` is enough and **nothing new is installed**.
  Whicher is 296 pages and 480k characters, Coxeter 175 and 301k.
- **The text is extracted once into plain Python data, and that is the
  decision the rest hangs on.** Searching then touches no Qt at all, so the
  Assistant's worker thread can answer a search without marshalling
  anything back to the GUI thread — the deadlock CLAUDE.md warns about
  under **The Assistant** simply does not arise for the read-only half.
  Only `Library.load` goes near `QPdfDocument`. Checked from a bare
  `threading.Thread`.
- **Ranking is BM25 over pages** — no embeddings, no store, no dependency.
  At 471 pages that is the right size of tool.
- **BM25 wants one corpus, and the shelf is the corpus.** Scoring each book
  against its own statistics looked reasonable and ranked disastrously:
  Coxeter says "projective" on nearly every page, so the term reads as
  uninformative *within Coxeter* while Whicher's rarer usage scores high,
  and a shelf-wide search for "the fundamental theorem of projective
  geometry" returned **five Whicher pages and no Coxeter** though Coxeter
  states the theorem verbatim. `Library._corpus` is therefore shelf-wide
  and memoised by the set of books searched.
- **`STOP_WORDS` was measured, not assumed.** "where does Coxeter prove the
  fundamental theorem" put an exercises page at rank 1 and the real chapter
  at rank 4; dropping the query's own filler puts Coxeter printed page 38
  at rank 1 with all four hits in the right book. A query of nothing but
  filler keeps its words (`query_tokens`), since answering "the one" badly
  beats answering it not at all.
- **Known and left alone, with the evidence**: rank 1 is sometimes the
  *contents* page (`Desargues theorem` → Coxeter's table of contents), and
  a bare phrase query can still favour the wrong book
  ("the fundamental theorem of projective geometry" → Whicher at 1,
  Coxeter's statement at 3). Two fixes were considered and not made: a
  phrase-proximity bonus would help the second case but makes contents
  pages win *more*, since a contents line has the query's words adjacent;
  and down-weighting front matter would hurt the assistant, for which
  Coxeter's own index is the best concept-to-page map in the building. The
  design answer is that the assistant **reads the candidates** before
  answering, which is why the top five matters and rank 1 does not.
- **A printed page number is not the PDF page index**, and a printed page is
  a *label*, a string. Coxeter runs a constant offset of 11; Whicher prints
  chapter-relative labels like `IV/116`. An offset is believed only when a
  fifth of the book agrees (`_OFFSET_CONFIDENCE`) — one stray footer number
  means nothing — and front matter prints nothing and says so rather than
  guessing.
- **The OCR is dirty** (`CORRELAnONS`, `dis` for `d is`), which is why
  scoring is tokenised and why a "find this sentence verbatim" feature
  would disappoint.
- Indexes cache under the app-data directory against the file's size and
  mtime: **0.61s to build Coxeter, 0.008s to read it back**. A cache that is
  stale, of another version, or unreadable is ignored rather than trusted —
  it is a saving, never a reason to fail. `PRISM_LIBRARY_CACHE` overrides
  the location.
- `library.shelf()` is the app's one `Library`, so indexes built for one
  question are still in memory for the next; the harnesses make their own
  with an explicit shelf instead.
- **`match_book` is the one rule for naming a book**, shared by the library,
  `settings.find_book` and the console: a case-insensitive substring of the
  display name, then of the filename. **Several matches is no match** —
  "geometry" is in both titles on this shelf, and turning to one of them
  arbitrarily would be worse than saying so.

### `(find …)` and `(book …)`

- **`(find <words…>)`** searches the shelf, `(find -in <book> <words…>)` one
  book. Inspection, so both are in `NON_RECORDING`: a script that replays a
  construction should not flip your book.
- **`(book)`** says what is open and where. **`(book <book> [<printed>])`**
  turns to a book and to the page it **prints** as that number — what a
  reader and the book's own index both quote — and `(book <book> -pdf <n>)`
  turns to a PDF page index, for front matter and anywhere the printed
  numbering can't be read. A page the book doesn't print is refused *with
  the remedy* rather than silently clamped.
- **The interpreter never holds a widget.** `set_book_handler` is the same
  bargain as `set_command_runner`: it asks for something and is told whether
  it happened, so `(find …)` still works with no window and `(book …)` says
  "there is no Book panel open to turn" instead of failing oddly.
  `MainWindow._show_book_place` raises the dock before turning it, since a
  page turned behind the Scripts tab is a page nobody sees.

## Panels

- **Console** (bottom).
- **Elements** (`prism/elements_panel.py`; left): a `QTreeWidget` of the whole
  canvas — Points, Lines, Groups, and the names bound with `(define …)` (read
  through `ConsolePanel.variables()`). Rows carry the console's own names, and
  selection syncs **both ways** (a `_syncing` flag breaks the feedback loop).
  Rebuilt on a 120ms single-shot timer off `scene.changed`, since that signal
  fires per repaint and a drag is a flood of them.
  **A row stores a *key*, never the item.** Qt keeps item data as a raw
  pointer, so a row holding a scene item outlives it when the canvas is
  cleared — and merely reading that data back reconstructs a wrapper around
  freed memory, which **segfaults**, before any `shiboken6.isValid` check can
  run. The key is `f"{kind}{_seq}"` (the creation number, stamped once and
  stable, unlike positional ids), resolved against the live scene when
  needed. Clearing with something selected used to kill the app this way. A section that has not
  been shown before opens expanded; one shown before keeps its state
  (`_seen_sections`). Its **objectName is still `SelectionPanel`**, which is
  what Qt saves dock layouts against — renaming it would strand saved
  layouts, so it stays. It replaced the old selection-only panel.
- **Scripts** (right, tabbed with the Book): an editor over **one script at a
  time**. It used to list the scripts folder above the editor; the list is
  gone and **the File menu opens a script instead** — a script is an ordinary
  file that may live anywhere, so a list of one folder could only ever show
  some of them. The panel keeps the editing concerns (the open path, the
  dirty flag, reading and writing); `MainWindow` owns the commands and the
  dialogs. Saving an untitled script needs a dialog, so the panel's own Save
  button calls back through `set_save_handler(…)` — the same bargain as
  `CanvasScene.set_command_runner`, and it falls back to `save()` when no
  handler is set so the panel stays usable headless. The editor is
  `prism/script_editor.py`'s **`ScriptEditor`** — a `QPlainTextEdit` with a
  line-number gutter (`_LineNumbers`, a plain child widget so it doesn't
  scroll horizontally with the text). Numbers are drawn at `NUMBER_SCALE`
  (0.75) of the text's size with a `NUMBER_MIN_PT` floor, which at the default
  9pt means 7pt. Width is remeasured on `blockCountChanged` and whenever the
  font changes — `setFont` is overridden for it, guarded with `getattr` since
  Qt may call it before `_numbers` exists. The **current line's number is
  bold and darker** (`CURRENT_NUMBER_COLOR`; bold alone is too quiet at 7pt),
  repainted off `cursorPositionChanged` (the line losing currency
  needs redrawing as much as the one gaining it, so the whole strip is
  repainted). Width is measured with the **bold** font, the wider of the two,
  so the gutter doesn't jostle as the cursor moves.
  **Parentheses are coloured by depth** (`RainbowParens`, a
  `QSyntaxHighlighter` on the editor's document), and the pair at the cursor
  gets a band behind it (`mark_matching_paren`, through `setExtraSelections`).
  The scanner, **`sexpr.scan_parens`** (written here, moved to the reader
  when the console turned out to need it too — see below), keeps the reader's
  own rules: `;` to the end of the line, `"quoted text"` taken whole, a `;`
  inside a quote ordinary text. A paren the reader would not see must not be
  coloured or counted, or the editor would be pairing brackets the
  interpreter never pairs. One scanner serves the highlighter (a block at a
  time, state carried), the band (the whole document) and the script runner,
  so none of them can disagree.
  Depth and "a quote is still open" are carried between lines in the **block
  state**, packed into Qt's one int as `(depth << 1) | in_string`
  (`_packed`/`_unpacked`). That packing is also what makes the colours keep
  up as you type: Qt rehighlights the following blocks when a block's state
  changes, which is exactly when a paren is added or removed. Quoted text may
  span lines — `sexpr.tokenize` looks for the closing quote without caring
  where it is — so `in_string` has to be carried too, and an unclosed quote
  visibly stops the colouring, which is the truth about the text.
  Five colours, cycling; **no red in the cycle**, because red means a `)`
  that closes nothing, which is marked where it stands rather than left for
  the console to complain about after a run.
  The band is a **background only** — the depth colour still shows through,
  and changing the weight would be the one thing that could shift the text
  under the caret as it moves. It is recomputed from a whole-document scan
  rather than an index kept across edits, which would have to be right about
  every edit to be worth anything: measured at **0.15ms for 100 lines, 1.6ms
  for 1000, 8ms for 5000**. Both `cursorPositionChanged` and `textChanged`
  are connected (typing covers most of it, but not a script arriving whole,
  and a stale band is worse than none); `_banded_for` holds the document
  revision and the cursor position, so the second signal of a keystroke
  returns without rescanning.
  **A script is cut into commands by `sexpr.split_commands`, not by lines.**
  It used to be `for raw in text.splitlines(): run_command(raw)`, so a form
  written across lines ran as two broken halves: `(define phi (projectivity …`
  gave "missing ')'", the line finishing it gave "unexpected ')'", and the
  call after it said the name was unknown — reported by Daniel on 2026-11-30,
  against the two-line form the guide itself prints. A line is still a
  command; a form left open at the end of one takes in the lines that finish
  it, and a blank line or a whole-line remark is skipped between commands but
  kept inside an unfinished form. A form still open at the end of the script
  is handed to the reader as it stands, because the reader's complaint names
  what is wrong and silence would not.
  The scanner this needs, **`sexpr.scan_parens`, lives with the reader**: it
  was written for the editor's bracket colours, and when the console turned
  out to need the same knowledge it moved rather than being copied — the
  editor must pair exactly the brackets the reader pairs, and two
  implementations of that could only ever drift apart.
  **Run** executes the
  *editor's* text, not the file, so an edit can be tried before it's kept;
  Save / Revert alongside (Refresh went with the list). Unsaved edits mark the
  script *modified* and prompt (Save / Discard / Cancel) before New, Open, and
  **on `closeEvent`** — the canvas keeps itself between sessions, but a script
  is a file, so Cancel there `event.ignore()`s the close. Saving goes through
  `settings.write_script(path, text)`,
  which writes the **exact path** the script was read from: deriving it from
  the display name would send a hand-named script like `net(1).prism` to
  `net1.prism` and leave the original behind.
- **Book** (`prism/book_panel.py`; right, tabbed with Scripts): a
  `QPdfView` reader over a **shelf** of PDFs — Whicher's *Projective
  Geometry*, Coxeter's — with a dropdown at the top to pick between them and
  a **…** button for Add / Rename / Remove. Added from **Settings → Add
  Book…**; `PRISM_BOOK_PATH` stands in for the whole shelf (one book, nothing
  to add or remove — `settings.shelf_is_fixed()` greys the menu out).
  Continuous pages, fit-to-width by default. Uses PySide6's **QtPdf /
  QtPdfWidgets** — part of PySide6, so no new dependency.
  The shelf lives in `settings.books()` as JSON under `books/shelf`, each
  entry `{name, path, page}`, with `books/current` the index. **Each book
  keeps its own page**, so turning to the other and back returns to where you
  were. A shelf that was never written is built from the old single
  `paths/book_path` + `book/last_page`, so an upgrade opens where it left off.
  Display names come off the filename (`book_name_for`): drop `.pdf`, cut at
  the first ` -- ` (which is what tames an Anna's-Archive download), truncate
  to `BOOK_NAME_LIMIT`. The full path is the dropdown's tooltip.
  **The reader's place is held across a rescale** (`_hold_page` /
  `_release_page`, PB-1). Fit-to-width rescales on every width change and a
  zoom step rescales on purpose; either way the continuous layout's total
  height changes while the scroll bar keeps its **pixel** value, so the same
  offset is now a different page. `QPdfPageNavigator` reports that as an
  ordinary page change, so before the fix it was written to the settings as
  the place to come back to — which is why the reading position was lost
  across a restart as well, and why the two reports of it were one fault.
  `_page` is authoritative, `_holding` makes the panel disbelieve the
  navigator while a rescale settles, and a 0ms single-shot puts the reader
  back once the new layout exists (`currentLocation()` is restored too, so
  it is the place within the page and not merely the page number).
  **The capture must happen in an event filter on the view, not in the
  dock's `resizeEvent`.** Measured: the reflow runs *inside*
  `QWidget::resize` — scroll-bar range, then `currentPageChanged`, then the
  dock's own handler — so by the time the dock hears about the resize the
  place is already the wrong one. A widget's event filter runs *before* the
  widget handles the event, which is the last moment at which the current
  page is still the page the reader was reading. That wrong version looks
  right and fixes nothing, which is what `scratchpad/inject_late_hold.py`
  puts back. Scrolling is deliberately **not** held — that is the reader
  moving, and a fix that pinned the page by refusing to turn it would be no
  fix.
  Gotchas: `QPdfView.zoomFactor()` stays at its last *custom* value while
  fit-to-width is on, so a zoom step reconstructs the fitted scale from the page
  width (`_fitted_zoom`); `QPdfPageNavigator.jump()` to the page it's already on
  emits nothing, so the controls are synced by hand after a load; closing a
  document **re-emits a page change**, which would record the outgoing page
  against the incoming book — hence `_loading`, and reading the target page
  before the close. The combo uses `activated`, not `currentIndexChanged`, so
  only a choice the user made turns a page. The shelf row lives *outside* the
  placeholder/reader stack, so a book that has gone missing still leaves the
  dropdown there to switch away from it.
  Testing gotcha: **`QPdfView`'s viewport does not paint into an offscreen
  `QWidget.render()`** — only the chrome does, so a pixel count over the
  panel measures buttons and borders and passes on a blank page. Check the
  page at the document instead (`QPdfDocument.render(page, size)`), which
  also distinguishes two books by their content rather than their page count.
  Page rendering is **asynchronous**, so either way needs an event-pumping
  wait.

## The drawing, between sessions

- `MainWindow` writes the canvas to `settings.drawing_path()` on close
  (`canvas.json` in the app-data dir; `PRISM_DRAWING` overrides, as the tests
  use) and reads it back in `__init__` **before `init_history()`**, so undo
  starts from the restored drawing rather than from an empty canvas.
- It is `scene_state.capture()`/`restore()` wrapped with `DRAWING_VERSION`; a
  file from a different version, or one that is missing, unreadable or
  malformed, is ignored and Prism opens empty. A bad file must never stop the
  app opening.
- Saved **on close only**, so a crash loses the session. Fine for a
  convenience; a real save/load to a file of the user's choosing is still open
  (next steps).

## Window layout

- `MainWindow` saves `saveGeometry()`/`saveState()` to QSettings on close and
  restores them at the end of `__init__` (after the docks exist), so window
  size and the dock layout — including the right tab group's width and which
  tab is raised — persist between sessions. Keys live in `prism/settings.py`.
- `saveState()` silently skips anything without an `objectName`; every dock has
  one and the toolbar is `ToolsToolbar`. **A new dock must set one** or it
  won't be restored.
- `LAYOUT_VERSION` guards the state: bump it when the set of docks changes and
  Qt will ignore older saved layouts rather than restoring them badly.
- **Settings → Reset Window Layout** restores `_default_geometry`/
  `_default_state`, snapshotted in `__init__` *before* any saved layout is
  applied, and clears the stored keys.
- Testing gotcha: in a tabbed dock group **only the raised tab reports the
  group's width** — a hidden tab keeps a stale one, which reads as a layout bug
  that isn't there. Measure the dock whose `visibleRegion()` is non-empty. The
  offscreen platform's screen is 800x800 and Qt fits restored windows to the
  screen, so pass `offscreen:configfile=<json>` with a bigger screen when
  testing anything at realistic window sizes.
- Qt fits a restored window to the screen it reopens on, so a layout saved on a
  big display comes back usable on a small one (and headless tests see the
  offscreen 800x800 virtual screen clamp anything larger).

## Canvas behavior

- Opens **fully zoomed out** to a **reference frame** (`REFERENCE_SIZE = 1200`,
  separate from the 4000-unit scene rect so infinite-line ends stay off-screen);
  can zoom in but **not out** past it.
- **The view can still be panned off the frame** — the scene rect is 4000 units
  and scrolling isn't clamped — and with no grid, a drifted view looks exactly
  like an empty canvas. Console commands place geometry by fraction *of the
  frame*, so a successful `(add horizon 1/3)` can land off-screen and read as
  "nothing happened". Two ways back: `CanvasView.recenter_if_lost()` (a wheel
  notch out at the zoom floor) and **View → Fit to Frame** (Ctrl+0,
  `fit_reference_frame`). Suspect this first for any "it ran but I see
  nothing" report.
- **Right-click never changes the selection** (swallowed in
  `CanvasScene.mousePressEvent`) so selection-based menus survive.
- **Hit-test through the view transform**: `CanvasScene.items_at()` passes the
  viewport transform to `items()`. Points carry `ItemIgnoresTransformations`,
  so their clickable radius is in *screen pixels*; without the transform Qt
  reads it as scene units, shrinking the target as you zoom out. A point was
  winning a right-click only within ~1px at the default zoom (and ~4px zoomed
  in), so clicks meant for a point landed on the line under it. `PointItem`
  also has `HIT_PX = 6` — the drawn dot is radius 1, far too small to aim at.
- **Context menus are routed by hand**, so `CanvasScene.contextMenuEvent` must
  `event.setPos(target.mapFromScene(event.scenePos()))` before calling an
  item's handler. Qt fills `pos()` in only when *it* delivers the event; routed
  by hand it stays `(0, 0)`, which reads as "the click landed on the item's own
  origin". That silently broke **Add Point to Line** on every line except one
  passing through its item origin — a horizon at 1/2 worked, every other height
  failed. Tests that build a `QGraphicsSceneContextMenuEvent` and call the
  handler directly will not catch this: they set `pos()` themselves. Drive a
  real `QContextMenuEvent` at `view.viewport()` instead
  (`scratchpad/real_path_check.py` pattern).
- **Off-screen points are marked at the edge** (`CanvasView.drawForeground`
  → `_draw_offscreen_points`): an arrow plus the point's name, drawn in
  *device* coordinates (`setWorldMatrixEnabled(False)`) so it keeps its size.
  Placed where the point's defining line leaves the view
  (`_edge_towards` → `_rect_crossings`), falling back to straight out from the
  middle for a point on no line; `_defining_lines()[:1]` picks **one** line
  arbitrarily for a meet — refining that is open. Everything is drawn inside
  the viewport (a tip past the edge is just clipped) and nudged aside from the
  line so it doesn't sit on top of it. Hidden and undefined points get
  nothing.
- **A marker is clickable, and selects its point.** It is painted chrome, not
  a scene item, so Qt's hit-testing knows nothing about it: `drawForeground`
  records `(viewport rect, point)` per marker in `_offscreen_hits` (cleared at
  the top of every `_draw_offscreen_points`, including the early return), and
  `CanvasView.mousePressEvent` tests the click against that list before
  handing on. The press is **accepted** and its release swallowed
  (`_marker_press`), so no rubber band starts under the click and Qt doesn't
  warn about an unpaired release. Only with the Select tool — the view now
  tracks the tool in `_tool` — and Ctrl/Shift toggles rather than replaces. A
  selected marker is drawn in the items' own selection orange
  (`OFFSCREEN_SELECTED_COLOR`), and the cursor becomes a pointing hand over
  one. The hit list is only as fresh as the last repaint, so a point may be
  gone by the time it is clicked: `point_at_marker()` checks
  `shiboken6.isValid` before returning one, since reading a dead wrapper
  segfaults.
- The view uses `FullViewportUpdate`, because an edge marker can change from
  a scene change anywhere; the default partial updates left stale chrome.
- Multi-select: **Ctrl-click** or **rubber-band** (plain clicks replace).
- Delete/Backspace deletes; Ctrl+G/Ctrl+Shift+G group/ungroup; Ctrl+Z /
  Ctrl+Shift+Z undo/redo.

## Hard-won bugs / lessons

- **Init order**: set attributes read by `boundingRect()`/`itemChange()`
  **before** `super().__init__`/`setFlag`/`setPos` — Qt calls those overrides
  during construction and Shiboken *swallows* the resulting Python exception, so
  the item ends up silently broken (bit us on `LabelItem._offset` and point
  glow/anchor state).
- **Verify rendering with pixels, not just state.** A label that stored its text
  correctly still didn't paint (hit-testing/paint-offset mismatch). Render to a
  `QImage` and check pixels for visual features (glow masking lines, infinite
  lines spanning the view, etc.).
- QGraphicsItemGroup **clears/loses child registration** on ungroup — remove &
  re-add children so the scene re-registers them in its selection index.
- Enum access differs by PySide version: `QLineF.IntersectionType.Bounded…`.
- **A harness waits for a condition, never for a duration.** The drag
  harness (`scratchpad/horizon_point.py`) used `qWait(30)` after `show()` and
  `qWait(8)` between synthetic mouse moves, and failed twice in sweeps while
  passing on either side — which reads as a regression in the one path that
  has actually crashed the app, and isn't one. Its waits are conditions now:
  `qWaitForWindowExposed`, then a predicate pumped to a ceiling that **exits
  saying the harness couldn't set its scene up**, rather than failing a
  behaviour check. The gesture is aimed from `centerOn(point)` instead of
  from whatever scroll offset the view settled at, and every synthetic event
  is flushed before the next is sent — which is also what makes the move
  count exact, since Qt compresses mouse moves only while one is still
  pending. With the slide pinned to the pixels dragged (108px across is
  108/zoom scene units along a horizontal line), the whole outcome is a
  number, so there is nothing left for the machine's mood to change.
- **"The moves stopped arriving" means the grabber went invisible.** Qt
  releases the mouse grab when the grabbing item stops being visible, so a
  point that goes undefined or hidden mid-drag takes the rest of the gesture
  with it: no further `drag_items`, no release, `_drag_items` left full and
  nothing moved. That is exactly the signature the flaky sweeps recorded —
  three checks failing but **not** "Qt's raw-pointer loop never ran", so
  `returns` was empty rather than holding a `False` — and injecting
  `set_shown(False)` part-way through a gesture reproduces it line for line.
  The harness therefore watches `set_shown` / `set_position_undefined` on the
  dragged point for the length of the gesture and prints the **stack that
  made the change**. If it recurs with a stack inside Prism it is a real
  defect — a drag that dies silently — not harness timing.
- Keep a fault injection beside a harness that guards a crash
  (`scratchpad/inject_hidden.py`, `inject_qt_loop.py`: the same file with the
  bug put back). A harness that always passes is indistinguishable from one
  that tests nothing, and these two are what prove the checks still bite.

## Next steps (deferred to future sessions)

1. **Propagation engine** — let geometry stay attached to *live intersection
   points* (lines through intersections that update): the real harmonic-net
   enabler. **Steps 1 and 2a of 4 are done.** (1) `prism/dependencies.py` reads
   the graph out of the scene (`DependencyGraph`: `dependencies`/`dependents`,
   `affected_by`, `update_order`, `cycles`, `would_cycle`). (2a)
   `CanvasScene.propagate_from()` now drives updates from `update_order` — the
   fixed sweep and `_sync_anchored_points` are gone, and `on_point_moved` /
   `on_line_changed` both funnel through it; `_replace()` re-places one item
   from its dependencies. Verified behaviour-identical against the old sweep
   (same coordinates, every relationship kind).
   (2b) `prism/items/definable.py` adds an **undefined** state (the `Definable`
   mixin on both item types): an item whose definition fails keeps its identity
   and relationships but is hidden, so Qt also drops it from hit-testing.
   `CanvasScene._set_defined` decides it and cascades (anything computed from
   something undefined is undefined too); `settle_definitions()` re-decides
   scene-wide after `recompute_intersections` and after a snapshot restore.
   A marker whose crossing is gone is now **kept** (undefined) when anything
   depends on it — dropping it would strand them. Undefined-ness is derived,
   never stored.
   (3) `CanvasScene.would_cycle()` guards the three places an existing item
   gains a dependency: `pin_lines_through`, `anchor_points_to_line` and
   endpoint-drag binding in `LineItem`. Making *new* geometry never needs the
   check — nothing can depend on it yet. (4) Guards lifted in `resolve_point`,
   `_as_point`, `selected_points`, `snap_target` and the point context menu.
   **This item is done.** What is left is polish, not plumbing: marker
   visibility control for dense nets, and deciding whether a crossing's label
   should outlive the crossing.
   Why it's blocked today, measured: a crossing marker is repositioned by
   `recompute_intersections` **last** and its movement notifies nobody, so a
   line force-bound to a crossing never moves at all (not even one update
   late). Decide before step 2: a crossing only exists where the *clipped*
   display segments meet (`_intersection_of` uses `BoundedIntersection`), so
   near-parallel lines meeting off-canvas have no marker — what should a line
   depending on a vanished crossing do?
2. **Higher-order console forms** — **done as enumerators**: `(points)`,
   `(lines)`, `(meets <lines>)`, `(join <points>)`, `(diff …)`,
   `(take n …)`, `(last n …)`, `(repeat n <form>)`, `(intersect …)`,
   `(lines-through <point>)` (→ `CanvasScene.lines_through`, the dual of
   `meets`), and its own dual pair `(points-on <line> [<points>])` /
   `(points-off …)`, which filter a list (or the whole canvas) by the same
   recorded-relation rule, so the three forms always agree.
   `_as_point`/`_as_line`/`_as_element` **unwrap a one-element list**
   (`_one()`), so a filter returning a single element composes where that
   element is wanted — `(point (take 1 (lines)) 1/2)`. Several or none
   is reported with the elements named; `_describe()` keeps a raw Python
   repr out of every message. `repeat` is a *special
   form*: it keeps its argument unevaluated and re-evaluates it each round, so
   `(points)` inside sees what the last round made. `(last …)` is the one that
   grows a net — points come in creation order, so the tail is what the
   previous step produced, while `(take …)` re-joins the seed and stalls.
   `(intersect a b)` is the exact dual of `(diff …)` — same shape, matching on
   `id()` — so the two **partition** the first list and
   `(list (intersect a b) (diff a b))` rebuilds it. Neither dedupes, since
   both filter the first list; `(list …)` concatenating without deduping is a
   separate open question. There is still no `union`, and `join` is geometric,
   not set-theoretic. **`(without …)` was renamed `(diff …)`** so the set
   forms read as a family; the old name is kept only as an error saying where
   it went, as `(add line …)` is.
   `join` reuses an existing side (shared `_join` with `draw-triangle`) and
   refuses above `JOIN_LIMIT` (300) lines, since n points pairwise is
   n(n-1)/2 and their crossings multiply again; `repeat` caps at
   `REPEAT_LIMIT` (100).
   `lines_through` reports **recorded relations** (meet, binding, pivot,
   range anchor, segment end, line anchor), not geometry — the user's call. Consequence
   worth knowing: two lines crossing exactly at a *placed* point report
   nothing, because `_intersection_of` skips making a meet where a point
   already sits, so no relation exists to find. Building *through* a point
   (pin or bind) records one.
   `(draw-cevians <triangle> <line>)` is the first net step: for each
   crossing of the line with a side, join it to the vertex *not* on that side
   (the one with no edge to it). Reuses existing edges via `_existing_side`,
   and refuses clearly when a side is parallel to the line or the triangle
   isn't drawn. The three cevians are **not** concurrent — they form a second
   triangle, which is the point of the construction.
   Still open: a form for the harmonic step itself
   (three collinear points → the fourth harmonic), which is what makes a net
   *disciplined* rather than merely dense.
3. Intersection-marker **visibility control** (dense nets get busy).
   **Done** as `(canvas auto-intersect false)` — see **Canvas
   properties**. What is left is finer grain than all-or-nothing:
   marking crossings of a chosen set of lines, say.
4. Save/load a drawing to a file (scene_state is most of the way there).
5. Possibly: promote/detach UX, snapping toggles, coordinate readout.

## Removed features

- **The Library panel and templates are gone** (`library_panel.py`,
  `templates.py`, `template_store.py`, and the view's drag-and-drop). The
  console does the job better: a template was a frozen figure you dropped on
  the canvas, while a script is one you can read, edit, parameterise and
  replay, and **clicking already writes the script**. The built-ins it
  carried all have console forms — `(draw-triangle …)`, `(add-line …)` for a
  quadrilateral, `(add-pencil …)` for a projectivity.
- `LAYOUT_VERSION` went to **2** for it: the right-hand tab group was
  anchored on the Library and is anchored on Scripts now, so a layout saved
  against the old group would restore with a tab that is not there.
- A user's saved templates are left on disk at
  `user_templates.json` in the app-data directory (the old
  `PRISM_TEMPLATE_STORE` override pointed at it). Nothing reads it; it is
  theirs to delete.

## Branch history (merged PRs → main)

canvas scaffold → canvas refinement → composability (groups, pivots) → library
tab → harmonic-nets groundwork (infinite lines, visible range, no grid, console
`list`, projectivity command) → docs (MkDocs site) → display properties
(point radius/color/glow, point↔line anchor, zoom cap, undo/redo) → expand CLI
(S-expressions, add horizon/line/point, scripts, settings) → refine canvas
behavior (default point style, line-through-two-points + CLI, selectable
intersections, Selection panel, **point/anchor unification**) → recenter a
drifted canvas (Fit to Frame, zoom-out rescue) → console `(rm <element>)` →
book viewer (QtPdf Book panel + Settings → Book (PDF)…).
