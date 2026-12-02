"""The drawing scene: turns mouse interaction into geometry items.

Beyond raw drawing, the scene coordinates dependent geometry:
  * line endpoints snap onto (and bind to) existing points, and
  * a derived point is maintained wherever two lines cross.
When a point or line moves, the scene propagates the change so bound
endpoints follow and intersections recompute.
"""

import math
import os
from typing import Callable

import shiboken6
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPen, QTransform
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QMenu,
)

from prism.anchors import InfinityAnchor, MeetAnchor
from prism.dependencies import (
    Changed,
    DependencyGraph,
    Geometry,
    dependencies_of,
)
from prism.items import GroupItem, LineItem, PointItem
from prism.items.label import LabelItem
from prism.tools import Tool


def _movable_ancestor_selected(item: QGraphicsItem) -> bool:
    """Whether something above ``item`` is selected and will carry it along.

    Qt's rule, kept so Prism's own drag moves exactly what Qt's would: an
    item inside a selected, movable parent must not be moved again on its own
    account.

    Args:
        item: The item to look above.

    Returns:
        Whether a movable ancestor of it is selected.
    """
    parent = item.parentItem()
    while parent is not None:
        if parent.isSelected() and parent.flags() & QGraphicsItem.ItemIsMovable:
            return True
        parent = parent.parentItem()
    return False


def _closest_on_segment(p: QPointF, seg: QLineF) -> QPointF:
    """The point on segment ``seg`` nearest to ``p``."""
    a, b = seg.p1(), seg.p2()
    abx, aby = b.x() - a.x(), b.y() - a.y()
    denom = abx * abx + aby * aby
    if denom == 0:
        return QPointF(a)
    t = ((p.x() - a.x()) * abx + (p.y() - a.y()) * aby) / denom
    t = max(0.0, min(1.0, t))
    return QPointF(a.x() + t * abx, a.y() + t * aby)


def _number(value: float) -> str:
    """A float as a command would be typed: short, but still exact enough."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def _letters(index: int) -> str:
    """Spreadsheet-style lowercase name for a 0-based index: a, b, .. z, aa .."""
    name = ""
    n = index
    while True:
        name = chr(ord("a") + n % 26) + name
        n = n // 26 - 1
        if n < 0:
            break
    return name


class CanvasScene(QGraphicsScene):
    """A QGraphicsScene that draws points and lines based on the active tool."""

    #: Emitted with a short hint for the status bar.
    statusMessage = Signal(str)
    #: Emitted when the undo/redo stacks change (args: can_undo, can_redo).
    historyChanged = Signal(bool, bool)

    #: On-screen pixel radius within which an endpoint snaps to a point.
    SNAP_PX = 12.0

    #: How near a *selected* line a right-click on blank canvas may land and
    #: still offer to put a point on it, in screen pixels. Deliberately far
    #: more generous than the line's own clickable band: you have already said
    #: which line you mean by selecting it, so aim is not the point.
    NEAR_LINE_PX = 40.0

    #: Side length of the reference frame: the working area the canvas shows
    #: when fully zoomed out. Deliberately much smaller than the scene rect,
    #: which only needs to be big enough that infinite lines always run past
    #: the viewport (so their clipped ends are never visible).
    REFERENCE_SIZE = 1200.0

    #: How far apart two crossings may be and still be the one place, in
    #: scene units, once crossings are no longer fused. Concurrence computes
    #: to about 1e-12 px here — measured across cevians through a shared
    #: point, the diagonal triangle of a complete quadrangle, and a pencil of
    #: twelve, and the same either way, since a concurrence that is a theorem
    #: comes out of the same arithmetic as one that is a construction. A
    #: millionth of a pixel is a million times that error, and a millionth of
    #: anything anyone can see.
    CONCURRENT_EPS = 1e-6

    #: What a new point at infinity is called. Omega is the usual name for an
    #: ideal point; a second one becomes Omega2, and so on.
    INFINITY_LABEL = "Ω"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSceneRect(-2000, -2000, 4000, 4000)

        self._tool = Tool.SELECT
        self._line_start: QPointF | None = None
        self._line_start_point: PointItem | None = None
        self._preview_line: LineItem | None = None

        # Intersection points (plain points with an MeetAnchor), keyed
        # by the (ordered id) line pair.
        # Points where lines meet. One per place, however many lines concur
        # there; the lines are held by each point's MeetAnchor.
        self._meets: list[PointItem] = []
        self._snap_indicator: QGraphicsEllipseItem | None = None
        self._updating = False
        self._syncing_anchors = False
        # How deep Qt is in handing a mouse event to the items. Nothing may
        # leave the scene while that is non-zero, nor while a drag is in
        # flight — see :meth:`_retire_point`.
        self._delivery_depth = 0
        self._retired_meets: list[PointItem] = []
        # What a press picked up, as (item, position when the press began).
        # Prism moves these itself; see :meth:`drag_items`.
        self._drag_items: list = []
        self._seq_counter = 0

        # Undo/redo: snapshots of the whole scene, newest last.
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._restoring = False
        # Display properties applied to points created from now on (None = use
        # each item's own defaults). Set via apply_point_style_to_all().
        self._point_style: dict | None = None
        # Set by MainWindow: lets canvas actions run as console commands.
        self._run_command = None
        # The canvas's style: a script of (format …) commands, kept by path
        # so several drawings can share one and editing it reaches them all.
        self._style_path: str | None = None
        self._style_commands: list = []
        # Whether a point is kept wherever lines cross. Off, the canvas marks
        # only the crossings you ask for — a dense net is unreadable with
        # every one of them dotted in.
        self._auto_intersect = True
        # Whether crossings closer together than the snap distance count as
        # the one place. On, which is how a figure built by hand wants it:
        # three lines dragged to concur meet once. Off, only lines that
        # actually concur do — see :meth:`crossing_tolerance`.
        self._fuse_crossings = True
        # Lines the style holds that a style may not say; see STYLE_FORMS.
        self._style_refused: list = []
        # How many style passes are running. A count rather than a flag, so a
        # nested pass (a default applied to a new point inside one) can't
        # clear it on the way out.
        self._styling_depth = 0
        # The creation number the style was last asserted at; nothing new has
        # been drawn while it still matches, so there is nothing to dress.
        self._styled_mark = -1
        # Made on first use; a style's commands run through this, not the
        # console's, so they are neither echoed nor recorded into a script.
        self._style_interpreter = None

    # -- Undo / redo -------------------------------------------------------

    #: Most snapshots kept; older history is discarded.
    UNDO_LIMIT = 100

    def _begin_delivery(self) -> None:
        """Qt is about to hand a mouse event to the items.

        Paired with :meth:`_end_delivery`. It counts rather than flags, so a
        delivery that somehow arrives inside another one doesn't declare the
        outer one over.
        """
        self._delivery_depth += 1

    def _end_delivery(self) -> None:
        """Qt has finished with the event; take away what was waiting to go."""
        self._delivery_depth = max(0, self._delivery_depth - 1)
        self._sweep_retired_meets()

    def _mid_gesture(self) -> bool:
        """Whether Qt is holding on to the items right now.

        True while an event is being delivered, and for the whole of a drag:
        Qt keeps hold of the item it handed the press to until the release,
        and of a raw list of what it is moving while each move is delivered.
        """
        return self._delivery_depth > 0 or self.mouseGrabberItem() is not None

    def _retire_point(self, point: PointItem) -> None:
        """Take away a point the geometry no longer puts anywhere.

        A marker whose lines no longer meet there, or a point at infinity whose
        last line has gone. **Every** such removal goes through here.

        Normally that is simply removing it. Mid-gesture it is not: Qt is
        holding the items being dragged, and `recompute_intersections` runs
        from a dragged point's own ``itemChange``. Free a point from in there
        and the ``setPos`` that called it carries on reading it — a segfault,
        not an exception, and one that takes the app with it. So the point is
        hidden now, held as a reference so nothing can free it, and removed
        once the gesture is over.

        Args:
            point: The point to take away.
        """
        if not self._mid_gesture():
            self.removeItem(point)
            return
        point.setVisible(False)
        if not any(other is point for other in self._retired_meets):
            self._retired_meets.append(point)

    def _sweep_retired_meets(self) -> None:
        """Remove the markers that were only hidden, once that is safe."""
        if not self._retired_meets or self._mid_gesture():
            return
        retired, self._retired_meets = self._retired_meets, []
        for point in retired:
            if point.scene() is self:
                self.removeItem(point)

    def init_history(self) -> None:
        """Record the starting state; call once the scene is set up."""
        from prism.scene_state import capture

        self._undo_stack = [capture(self)]
        self._redo_stack.clear()
        self._emit_history()

    def commit_undo(self) -> None:
        """Record the current state as a new undo step (call after an action).

        The canvas's style is asserted **first**, so what the action drew is
        already dressed when the snapshot is taken — undo then steps between
        states that each look right, rather than flickering through a pass of
        restyling.
        """
        if self._restoring:
            return
        if self._styling_depth:
            # A style pass is not an action. Its (format …) commands each
            # ask for an undo step; the action that set the pass running
            # takes one snapshot afterwards, which is the right granularity.
            return
        self.settle_style()
        from prism.scene_state import capture

        state = capture(self)
        if self._undo_stack and state == self._undo_stack[-1]:
            return  # nothing actually changed
        self._undo_stack.append(state)
        if len(self._undo_stack) > self.UNDO_LIMIT:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._emit_history()

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 1

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> bool:
        """Step back to the previous state. Returns whether anything happened."""
        if not self.can_undo():
            return False
        self._redo_stack.append(self._undo_stack.pop())
        self._apply_state(self._undo_stack[-1])
        return True

    def redo(self) -> bool:
        """Step forward again. Returns whether anything happened."""
        if not self.can_redo():
            return False
        state = self._redo_stack.pop()
        self._undo_stack.append(state)
        self._apply_state(state)
        return True

    def _apply_state(self, state: dict) -> None:
        from prism.scene_state import restore

        self._restoring = True
        try:
            restore(self, state)
        finally:
            self._restoring = False
        self._emit_history()

    def _emit_history(self) -> None:
        self.historyChanged.emit(self.can_undo(), self.can_redo())

    # -- Tool management ---------------------------------------------------

    def set_tool(self, tool: Tool) -> None:
        """Switch the active tool, cancelling any in-progress drawing."""
        self._cancel_line()
        self.hide_snap_indicator()
        self._tool = tool
        self.clearSelection()
        self._emit_hint()

    def tool(self) -> Tool:
        return self._tool

    def _emit_hint(self) -> None:
        hints = {
            Tool.SELECT: "Select: click to select, drag to move.",
            Tool.POINT: "Point: click on the canvas to place a point.",
            Tool.LINE: "Line: click a start point, then an end point.",
        }
        self.statusMessage.emit(hints[self._tool])

    # -- Snapping ----------------------------------------------------------

    def reference_rect(self) -> QRectF:
        """The working area shown when the canvas is fully zoomed out."""
        half = self.REFERENCE_SIZE / 2
        return QRectF(-half, -half, self.REFERENCE_SIZE, self.REFERENCE_SIZE)

    def nearest_selected_line(self, scene_pos: QPointF) -> LineItem | None:
        """The selected line nearest ``scene_pos``, if one is within reach.

        "Within reach" is :attr:`NEAR_LINE_PX` on screen, so it means the same
        distance however far you are zoomed out.

        Args:
            scene_pos: A position in scene coordinates, e.g. a click.

        Returns:
            The nearest selected line, or None if none is close enough.
        """
        views = self.views()
        scale = abs(views[0].transform().m11()) if views else 1.0
        limit = self.NEAR_LINE_PX / (scale or 1.0)
        best = None
        for line in self._lines():
            if not line.isSelected():
                continue
            offset = QLineF(scene_pos, line.closest_scene_point(scene_pos)).length()
            if offset <= limit:
                limit = offset
                best = line
        return best

    def snap_radius(self) -> float:
        """Snap threshold in scene units (constant on screen across zoom)."""
        views = self.views()
        scale = abs(views[0].transform().m11()) if views else 1.0
        return self.SNAP_PX / (scale or 1.0)

    def snap_target(self, scene_pos: QPointF, exclude=()) -> PointItem | None:
        """The nearest point a line endpoint may bind to, or None.

        Crossings count: updates now run in dependency order, so a line bound
        to a computed point follows it. Points with no current position are
        skipped — there is nothing there to snap to.
        """
        radius = self.snap_radius()
        best = None
        best_d = radius
        for item in self.items():
            if (
                isinstance(item, PointItem)
                and not item.position_undefined()
                and item not in exclude
            ):
                d = QLineF(scene_pos, item.center()).length()
                if d <= best_d:
                    best_d = d
                    best = item
        return best

    def snap_position(self, scene_pos: QPointF, exclude=None) -> QPointF | None:
        """Snap position for a point: onto a nearby point, else onto a line.

        Other user points take priority over lines. ``exclude`` is the point
        being placed/moved, so it never snaps to itself or to a line it is
        bound to. Returns the snapped position, or None if nothing is near.
        """
        radius = self.snap_radius()

        # 1) Nearest other point wins (any point - they're all the same).
        best = None
        best_d = radius
        for item in self.items():
            if isinstance(item, PointItem) and item is not exclude:
                d = QLineF(scene_pos, item.center()).length()
                if d <= best_d:
                    best_d = d
                    best = item.center()
        if best is not None:
            return best

        # 2) Otherwise, the nearest point on a line (skipping lines the moved
        #    point is bound to, which would just snap it to itself). Project
        #    onto the *visible* extent, so a point snaps anywhere along an
        #    infinite line - not just near its two defining endpoints.
        best = None
        best_d = radius
        for line in self._lines():
            if exclude is not None and (
                line.bound_point(1) is exclude or line.bound_point(2) is exclude
            ):
                continue
            proj = _closest_on_segment(scene_pos, line.display_line())
            d = QLineF(scene_pos, proj).length()
            if d <= best_d:
                best_d = d
                best = proj
        return best

    def show_snap_indicator(self, center: QPointF) -> None:
        if self._snap_indicator is None:
            r = 9.0
            ring = QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
            ring.setPen(QPen(QColor("#ff7f0e"), 2))
            ring.setBrush(Qt.NoBrush)
            ring.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            ring.setZValue(50)
            self.addItem(ring)
            self._snap_indicator = ring
        self._snap_indicator.setPos(center)
        self._snap_indicator.setVisible(True)

    def hide_snap_indicator(self) -> None:
        if self._snap_indicator is not None:
            self._snap_indicator.setVisible(False)

    # -- Mouse handling ----------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            # A right-click opens a context menu; don't let it change the
            # selection (otherwise a two-point selection collapses to the one
            # clicked, and selection-based menu items disappear).
            event.accept()
            return
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return

        pos = event.scenePos()

        if self._tool == Tool.POINT:
            snapped = self.snap_position(pos)
            self.add_point(snapped if snapped is not None else pos)
            self.hide_snap_indicator()
            self.commit_undo()
            event.accept()
            return

        if self._tool == Tool.LINE:
            self._handle_line_click(pos)
            event.accept()
            return

        self._begin_delivery()
        try:
            super().mousePressEvent(event)
        finally:
            self._end_delivery()

    def mouseMoveEvent(self, event):
        if self._tool == Tool.LINE:
            pos = event.scenePos()
            exclude = (
                (self._line_start_point,) if self._line_start_point else ()
            )
            snap = self.snap_target(pos, exclude=exclude)
            target = snap.center() if snap else pos
            if snap:
                self.show_snap_indicator(snap.center())
            else:
                self.hide_snap_indicator()
            if self._preview_line is not None:
                self._preview_line.setLine(
                    self._line_start.x(),
                    self._line_start.y(),
                    target.x(),
                    target.y(),
                )
        elif self._tool == Tool.POINT:
            snapped = self.snap_position(event.scenePos())
            if snapped is not None:
                self.show_snap_indicator(snapped)
            else:
                self.hide_snap_indicator()
        self._begin_delivery()
        try:
            super().mouseMoveEvent(event)
        finally:
            self._end_delivery()

    def mouseReleaseEvent(self, event):
        self._begin_delivery()
        try:
            super().mouseReleaseEvent(event)
        finally:
            self._end_delivery()

    # -- Dragging the selection --------------------------------------------

    def begin_item_drag(self, item: QGraphicsItem) -> None:
        """Note what a press picked up, ready to move it.

        Call it once the base class has had the press, by which time the
        selection has settled.

        Args:
            item: The item the press went to.
        """
        picked = list(self.selectedItems())
        if not any(other is item for other in picked):
            picked.append(item)
        self._drag_items = [
            (it, it.pos())
            for it in picked
            if it.flags() & QGraphicsItem.ItemIsMovable
            and not _movable_ancestor_selected(it)
        ]

    def drag_items(self, event: QGraphicsSceneMouseEvent) -> bool:
        """Move everything the press picked up.

        Qt would do this for us, and that is the trouble: its
        ``QGraphicsItem.mouseMoveEvent`` walks a **raw pointer list** of the
        selected items, taken before it hands control to any ``itemChange``.
        Ours rebuilds the figure from there, which can take a crossing marker
        off the canvas — and the next pointer in Qt's list then names freed
        memory. The app dies on the spot, with no traceback to say why.

        So Prism walks the list itself. The items are held as Python
        references for the whole drag, so nothing can be freed part-way
        through, and one that has left the canvas is skipped rather than
        written to.

        Args:
            event: The mouse-move event, as the item received it.

        Returns:
            Whether the drag was handled, so Qt should not also move things.
        """
        if not self._drag_items or not (event.buttons() & Qt.LeftButton):
            return False
        for item, start in self._drag_items:
            if not shiboken6.isValid(item) or item.scene() is not self:
                continue  # it went away mid-drag
            delta = self._drag_delta(item, event)
            if delta is not None:
                item.setPos(start + delta)
        return True

    def end_item_drag(self) -> None:
        """The gesture is over: write down what it did, and forget it."""
        dragged = self._drag_items
        # Cleared first, so nothing the logged command sets off can find a
        # drag still apparently in flight.
        self._drag_items = []
        self._log_drag(dragged)

    def _log_drag(self, dragged: list) -> None:
        """Write a finished drag to the console as the command that repeats it.

        Clicking writes the script (see **Canvas actions should run as
        console commands**), and dragging was the one way of working that
        left nothing to replay: you could noodle your way into a figure and
        save it, but not rebuild it. Each item that actually moved is
        therefore expressed as the command that would put it there.

        **Only a point that slides along a line so far.** Its position is a
        single number — the fraction along its line — which is exactly what
        ``(move-snapped-point …)`` takes. The rest of the drag vocabulary (a
        free point, a label's offset, a group) has no command to its name
        yet, and an item without one is passed over rather than guessed at.

        Args:
            dragged: ``(item, position when the press began)`` pairs, as
                :meth:`begin_item_drag` collected them.
        """
        for item, start in dragged:
            if not shiboken6.isValid(item) or item.scene() is not self:
                continue  # it went away mid-drag
            if item.pos() == start:
                continue  # picked up and put down again
            if not isinstance(item, PointItem):
                continue
            line = item.slides_on_line()
            if line is None:
                continue
            fraction = self.fraction_along_line(line, item.center())
            if fraction is not None:
                self.run_as_command(
                    f"(move-snapped-point {self.point_id(item)} "
                    f"{_number(fraction)})"
                )

    @staticmethod
    def _drag_delta(
        item: QGraphicsItem, event: QGraphicsSceneMouseEvent
    ) -> QPointF | None:
        """How far the cursor has moved, in the terms ``setPos`` wants.

        A position is in the parent's coordinates, which for a point is the
        scene. A label's parent is the point it belongs to, and a point
        carries ``ItemIgnoresTransformations`` — its coordinates are screen
        pixels — so that case has to go through the view, as Qt's own does.

        Args:
            item: The item being moved.
            event: The mouse-move event.

        Returns:
            What to add to where the item was when the press began, or None
                if the view can't say.
        """
        down = event.buttonDownScenePos(Qt.LeftButton)
        parent = item.parentItem()
        if parent is None:
            return event.scenePos() - down
        widget = event.widget()
        view = widget.parentWidget() if widget is not None else None
        if view is not None and hasattr(view, "viewportTransform"):
            to_parent, invertible = parent.deviceTransform(
                view.viewportTransform()
            ).inverted()
            if invertible:
                here = to_parent.map(
                    QPointF(view.mapFromGlobal(event.screenPos()))
                )
                began = to_parent.map(
                    QPointF(
                        view.mapFromGlobal(
                            event.buttonDownScreenPos(Qt.LeftButton)
                        )
                    )
                )
                return here - began
        return parent.mapFromScene(event.scenePos()) - parent.mapFromScene(down)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._cancel_line()
            self.hide_snap_indicator()
        super().keyPressEvent(event)

    # -- Drawing helpers ---------------------------------------------------

    def add_point(self, pos: QPointF) -> PointItem:
        point = PointItem(pos)
        self._apply_default_point_style(point)
        self._tag(point)
        self.addItem(point)
        return point

    def _apply_default_point_style(self, point: PointItem) -> None:
        """Give a newly created point the scene's display defaults, if set.

        Applied *as a default*, so the point is not thereby marked as
        formatted by hand — it has not been; nobody has looked at it yet.
        """
        if self._point_style:
            self._styling_depth += 1
            try:
                point.set_display(**self._point_style)
            finally:
                self._styling_depth -= 1

    def apply_point_style_to_all(self, style: dict) -> int:
        """Apply display properties to every point, and to points created later.

        Args:
            style: Keyword arguments accepted by :meth:`PointItem.set_display`.

        Returns:
            The number of points updated.
        """
        self._point_style = dict(style)
        count = 0
        for item in self.items():
            if isinstance(item, PointItem):
                item.set_display(**style)
                count += 1
        self.commit_undo()
        return count

    def add_line(self, start: QPointF, end: QPointF) -> LineItem:
        line = LineItem(start, end)
        self._tag(line)
        self.addItem(line)
        return line

    def add_point_at(self, across: float, down: float) -> PointItem:
        """Add a point placed by fractions of the reference frame.

        Args:
            across: 0 at the canvas's left edge, 1 at its right.
            down: 0 at the canvas's top, 1 at its bottom.

        Returns:
            The new point.
        """
        rect = self.reference_rect()
        point = self.add_point(
            QPointF(
                rect.left() + across * rect.width(),
                rect.top() + down * rect.height(),
            )
        )
        self.commit_undo()
        return point

    def add_point_on_line(self, line: LineItem, fraction: float) -> PointItem | None:
        """Add a point a fraction of the way across a line.

        The span is measured where the line crosses the reference frame (the
        fully zoomed-out canvas): 0 is its left-hand end, 1 its right-hand end
        (top and bottom for a vertical line). The point is anchored to the
        line, so it stays on it.

        Args:
            line: The line to place the point on.
            fraction: Position along the span, measured as
                :meth:`position_along_line` does. Outside 0-1 is allowed and
                places the point **past that end** — a line is infinite, so
                the frame bounds the ruler, not the line.

        Returns:
            The new point, or None if the line doesn't cross the canvas.
        """
        position = self.position_along_line(line, fraction)
        if position is None:
            return None
        point = self.add_point(position)
        point.set_anchor_line(line)
        self.recompute_intersections()
        self.commit_undo()
        return point

    def add_points_along(self, line: LineItem, fractions: list) -> list:
        """Add a point at each of several fractions along a line.

        What :meth:`add_point_on_line` does, done for a whole range at once.
        The crossings are recomputed and the undo step taken **once** at the
        end rather than per point, so a range of twenty points is one action
        to undo and one sweep of the canvas rather than twenty of each; the
        sweep is over every pair of lines, so doing it per point is what
        makes a long range slow.

        Args:
            line: The line to place them on.
            fractions: Positions along the line's span, measured as
                :meth:`position_along_line` does.

        Returns:
            The new points, in the order the fractions were given, each
                anchored to the line; empty if the line doesn't cross the
                frame, since there is then no span to measure along.
        """
        if self.position_along_line(line, 0.0) is None:
            return []  # no span across the frame, so no fraction means a place
        placed = []
        for fraction in fractions:
            point = self.add_point(self.position_along_line(line, fraction))
            point.set_anchor_line(line)
            placed.append(point)
        if placed:
            self.recompute_intersections()
            self.commit_undo()
        return placed

    def position_along_line(
        self, line: LineItem, fraction: float
    ) -> QPointF | None:
        """Where a fraction along a line's visible span falls.

        The exact inverse of :meth:`fraction_along_line`, and what both
        :meth:`add_point_on_line` and :meth:`slide_point_to` place by, so a
        position read off the canvas and a position named in a command mean
        the same thing.

        Args:
            line: The line to measure along.
            fraction: 0 is the span's left-hand end, 1 its right-hand end
                (top and bottom when the line is upright). Outside 0-1 is
                allowed — the canvas is bigger than the frame.

        Returns:
            The scene position, or None if the line doesn't cross the frame.
        """
        span = line.span_in_rect(self.reference_rect())
        if span is None:
            return None
        start, end = span
        return QPointF(
            start.x() + (end.x() - start.x()) * fraction,
            start.y() + (end.y() - start.y()) * fraction,
        )

    def slide_point_to(self, point: PointItem, fraction: float) -> bool:
        """Slide a point along the line it is snapped to.

        The point keeps its anchor — this is the drag a user does with the
        mouse, written as an instruction. What moves is the anchor's
        parameter; the point then follows it, and everything computed from
        the point follows in turn.

        Args:
            point: A point snapped to a line.
            fraction: Where along the line's span to put it, measured as
                :meth:`position_along_line` does.

        Returns:
            Whether it moved; False when the point slides on nothing, when it
                is **locked** to its line, or when that line doesn't cross
                the frame to measure a fraction along.
        """
        line = point.slides_on_line()
        if line is None or point.anchor().locked:
            # Locking says "hold it here"; a command that moved it anyway
            # would make the lock a suggestion.
            return False
        position = self.position_along_line(line, fraction)
        if position is None:
            return False
        point.anchor().t = line.param_of(position)
        point.sync_to_anchor()
        self.commit_undo()
        return True

    # -- Points at infinity ------------------------------------------------

    def ideal_points(self) -> list:
        """Every point at infinity currently on the canvas."""
        return [
            it
            for it in self.items()
            if isinstance(it, PointItem) and it.is_at_infinity()
        ]

    def point_at_infinity_of(self, line: LineItem) -> PointItem | None:
        """The point at infinity ``line`` runs to, if it is already on canvas.

        Found by *direction*, not by line: a point at infinity already
        carrying a line parallel to this one **is** this line's point at
        infinity, whether or not this line has been added to it yet.

        Args:
            line: The line to look up.

        Returns:
            The shared point, or None if that direction has none yet.
        """
        for point in self.ideal_points():
            anchor = point.anchor()
            if anchor.references_line(line):
                return point
            if any(line.is_parallel_to(other) for other in anchor.live_lines()):
                return point
        return None

    def add_point_at_infinity(self, line: LineItem) -> PointItem | None:
        """Surface the point at infinity that ``line`` runs to.

        Parallel lines share it. If one of them already has it, ``line`` joins
        that point rather than a second one appearing for the same direction —
        which is the whole content of "parallel lines meet at infinity". The
        point then carries them all, and reports as their meet.

        Args:
            line: The line whose ideal point is wanted.

        Returns:
            The point, or None if the line has no direction, or doesn't cross
                the reference frame and so has no edge to be drawn at.
        """
        if line.ideal_direction() is None:
            return None
        existing = self.point_at_infinity_of(line)
        if existing is not None:
            changed = existing.anchor().add_line(line)
            if changed:
                existing.sync_to_anchor()
            if not existing.label_text():
                # Nameless: either from a drawing saved before these points
                # came named, or because the label was taken off. Arrowheads
                # alone don't say which point they run to, so give it one.
                existing.set_label(self._next_infinity_label())
                self._set_label_italic(existing, False)
                changed = True
            # Asking for a hidden point is reason enough to draw it again.
            if existing.set_shown(True) or changed:
                self.settle_definitions()
                self.commit_undo()
            return existing
        where = line.frame_exit()
        if where is None:
            return None
        point = self.add_point(where)
        point.set_anchor(InfinityAnchor([line]))
        point.set_label(self._next_infinity_label())
        self._set_label_italic(point, False)
        self.recompute_intersections()
        self.commit_undo()
        return point

    def _next_infinity_label(self) -> str:
        """A free name for a new point at infinity.

        Points at infinity come labelled, because an arrowhead on its own says
        which way but not which point — and a figure usually has more than one
        direction in it. Omega is the usual name for an ideal point; further
        ones are numbered.

        Returns:
            A label not already in use anywhere on the canvas.
        """
        taken = {
            item.label_text()
            for item in self.items()
            if hasattr(item, "label_text") and item.label_text()
        }
        if self.INFINITY_LABEL not in taken:
            return self.INFINITY_LABEL
        number = 2
        while f"{self.INFINITY_LABEL}{number}" in taken:
            number += 1
        return f"{self.INFINITY_LABEL}{number}"

    def settle_ideal_points(self) -> None:
        """Re-decide which lines still run to each point at infinity.

        A line rotated out of a pencil of parallels keeps its own ideal point
        and stops running to the shared one. A point left with no lines at all
        has no direction to be the ideal point of, so it goes — through
        :meth:`_retire_point`, since this runs while geometry is moving.
        """
        for point in self.ideal_points():
            anchor = point.anchor()
            anchor.prune()
            if anchor.live_lines():
                point.sync_to_anchor()
            else:
                self._retire_point(point)

    def _drop_line_from_ideal_points(self, line: LineItem) -> None:
        """Take ``line`` off any point at infinity it ran to.

        The point belongs to a direction, not to the one line that happened to
        surface it, so it stays as long as another parallel line still runs to
        it. Once the last of them has gone there is no direction left to be the
        ideal point of, and the point goes too.

        Args:
            line: The line being removed from the scene.
        """
        for point in self.ideal_points():
            anchor = point.anchor()
            if not anchor.references_line(line):
                continue
            anchor.drop_line(line)
            if anchor.live_lines():
                point.sync_to_anchor()
            else:
                self._retire_point(point)

    def add_free_point(self, scene_pos: QPointF) -> PointItem:
        """Add a point at a position on the canvas, attached to nothing.

        The counterpart to :meth:`add_point_on_line_at`: the point is free to
        be dragged anywhere, rather than anchored to a line.

        Args:
            scene_pos: Where to put it, in scene coordinates.

        Returns:
            The new point.
        """
        point = self.add_point(scene_pos)
        self.recompute_intersections()
        self.commit_undo()
        return point

    def point_on_line_command(self, line: LineItem, scene_pos: QPointF) -> None:
        """Put a point on a line at a click, as the console command for it.

        Falls back to doing it directly when the console isn't available or
        the line doesn't cross the frame, which is what the fraction in the
        command is measured against.

        Args:
            line: The line to put the point on.
            scene_pos: Where the user clicked.
        """
        fraction = self.fraction_along_line(line, scene_pos)
        if fraction is not None and self.run_as_command(
            f"(point {self.line_id(line)} {_number(fraction)})"
        ):
            return
        self.add_point_on_line_at(line, scene_pos)

    def add_point_on_line_at(
        self, line: LineItem, scene_pos: QPointF
    ) -> PointItem:
        """Add a point on a line, where a click lands on it.

        The click is projected onto the line, so the point sits exactly on it
        rather than merely near it, and is anchored there — dragging it slides
        it along, as with :meth:`add_point_on_line`. Unlike that method this
        takes a position rather than a fraction, so it works anywhere along an
        infinite line, including outside the reference frame.

        Args:
            line: The line to place the point on.
            scene_pos: Where the user clicked, in scene coordinates.

        Returns:
            The new point.
        """
        point = self.add_point(line.closest_scene_point(scene_pos))
        point.set_anchor_line(line)
        self.recompute_intersections()
        self.commit_undo()
        return point

    def add_line_between(self, a: PointItem, b: PointItem) -> LineItem | None:
        """Add an infinite line through two points, bound to both.

        Each endpoint is bound to a point, so the line stays through them as
        they move.

        Joining a point to a **point at infinity** is the parallel through it:
        see :meth:`add_parallel_through`. Two points at infinity both lie on
        the line at infinity, which is not a line that can be drawn.

        Args:
            a: One point.
            b: The other.

        Returns:
            The new line, or None if the two coincide or are both at infinity.
        """
        if a is b:
            return None
        if a.is_at_infinity() and b.is_at_infinity():
            return None
        if a.is_at_infinity() or b.is_at_infinity():
            ideal, finite = (a, b) if a.is_at_infinity() else (b, a)
            return self.add_parallel_through(finite, ideal)
        if a.center() == b.center():
            return None
        line = self.add_line(a.center(), b.center())
        line.bind_endpoint(1, a)
        line.bind_endpoint(2, b)
        self.on_line_changed(line)
        self.commit_undo()
        return line

    def add_parallel_through(
        self, point: PointItem, ideal: PointItem
    ) -> LineItem | None:
        """Add the line through ``point`` that runs to ``ideal``.

        The join of a point and a point at infinity is the **parallel**: the
        one line through the point in that direction. Prism builds it as just
        that — pinned to the point, so it follows it, and orientation-locked
        (see :meth:`~prism.items.line_item.LineItem.set_orientation_locked`),
        because a determined line has no freedom left to be dragged out of.
        Unlock it if you want it to turn.

        The new line joins the ideal point as well, so the whole pencil of
        parallels is carried there and ``lines_through`` reports it.

        Args:
            point: The point the line runs through.
            ideal: The point at infinity giving its direction.

        Returns:
            The new line, or None if the ideal point has no direction left.
        """
        direction = ideal.anchor().direction()
        if direction is None:
            return None
        centre = point.center()
        half = 60.0  # defining half-length; rendering is infinite
        line = self.add_line(
            QPointF(
                centre.x() - direction.x() * half,
                centre.y() - direction.y() * half,
            ),
            QPointF(
                centre.x() + direction.x() * half,
                centre.y() + direction.y() * half,
            ),
        )
        line.set_pivot(point)
        line.set_orientation_locked(True)
        ideal.anchor().add_line(line)
        self.on_line_changed(line)
        self.commit_undo()
        return line

    def selected_points(self):
        """Selected points a line can be built on, in order.

        Crossings included: a line can now be bound to a computed point, and
        joining two crossings is a staple of projective construction.
        """
        return sorted(
            (it for it in self.selectedItems() if isinstance(it, PointItem)),
            key=lambda it: getattr(it, "_seq", 0),
        )

    def add_line_through(
        self, point: PointItem, angle_degrees: float
    ) -> LineItem | None:
        """Add one infinite line through ``point`` at a given angle.

        Args:
            point: The point the line runs through; the line is pinned to it.
            angle_degrees: Direction, in degrees clockwise from horizontal.

        Returns:
            The new line, or None for a point at infinity, which has no pencil
                of angles — see :meth:`add_projectivity`.
        """
        created = self.add_projectivity(point, [angle_degrees])
        return created[0] if created else None

    def add_horizon(self, fraction: float) -> LineItem:
        """Add a horizontal, orientation-locked line across the canvas.

        Args:
            fraction: Where to place it down the reference frame, from 0 (the
                top of the canvas) to 1 (the bottom).

        Returns:
            The new line.
        """
        rect = self.reference_rect()
        return self._add_horizon_at_y(rect.top() + fraction * rect.height())

    def add_vertical(self, fraction: float) -> LineItem:
        """Add a vertical, orientation-locked line down the canvas.

        The horizon turned a quarter turn, and locked for the same reason:
        a direction worth settling before the rest of the figure hangs off
        it.

        Args:
            fraction: Where to place it across the reference frame, from 0
                (the left of the canvas) to 1 (the right).

        Returns:
            The new line.
        """
        rect = self.reference_rect()
        return self._add_vertical_at_x(rect.left() + fraction * rect.width())

    # -- Canvas properties -------------------------------------------------

    def auto_intersect(self) -> bool:
        """Whether a point is kept wherever lines cross."""
        return self._auto_intersect

    def fuse_crossings(self) -> bool:
        """Whether crossings near each other count as the one place."""
        return self._fuse_crossings

    def set_fuse_crossings(self, on: bool) -> bool:
        """Fuse crossings that are merely near, or only ones that concur.

        Args:
            on: Whether to fuse by nearness.

        Returns:
            Whether the setting changed.
        """
        on = bool(on)
        if on == self._fuse_crossings:
            return False
        self._fuse_crossings = on
        self.recompute_intersections()
        self.settle_definitions()
        return True

    def crossing_tolerance(self) -> float:
        """How far apart two crossings may be and still be the one point.

        The snap distance while crossings are fused, which is what makes
        three lines dragged to concur meet once rather than three times —
        but it is a distance **on screen**, so it is a distance in scene
        units that changes with the zoom, and with it the number of points
        a figure has. :data:`CONCURRENT_EPS` otherwise, which is far below
        anything drawn and far above the error in computing a crossing, so
        lines are the one place when they concur and not when they merely
        come close.

        Returns:
            The tolerance, in scene units.
        """
        if self._fuse_crossings:
            return self.snap_radius()
        return self.CONCURRENT_EPS

    def set_auto_intersect(self, on: bool) -> bool:
        """Turn automatic crossing points on or off.

        Switching it **on** brings every crossing back on the next recompute.
        Switching it **off** clears the markers nothing asks for — see
        :meth:`_meet_is_spoken_for` for what that spares, which is everything
        you have labelled, hidden, built on, bounded a segment with, or asked
        for by name. So the clearing loses no work, and turning it on again
        puts the rest back with their labels intact.

        Args:
            on: Whether to mark crossings automatically.

        Returns:
            Whether the setting changed.
        """
        on = bool(on)
        if on == self._auto_intersect:
            return False
        self._auto_intersect = on
        if on:
            self.recompute_intersections()
        else:
            self._clear_unasked_meets()
        self.settle_definitions()
        return True

    def _clear_unasked_meets(self) -> None:
        """Take away the crossing markers nothing asks for."""
        for point in list(self._meets):
            if self._meet_is_spoken_for(point):
                continue
            self._meets.remove(point)
            self._retire_point(point)

    # -- The canvas's style ------------------------------------------------

    def applying_default_style(self) -> bool:
        """Whether a style (or a creation default) is being applied just now.

        Items ask this before deciding that being formatted makes them the
        user's own. A style dressing the canvas is not somebody choosing how
        one element should look.
        """
        return self._styling_depth > 0

    def style_path(self) -> str | None:
        """The script this canvas takes its look from, or None."""
        return self._style_path

    def style_refusals(self) -> list:
        """Notes about lines in the style that a style may not say."""
        return list(self._style_refused)

    def style_commands(self) -> list:
        """The style's commands as last read, for reporting and persistence."""
        return list(self._style_commands)

    def attach_style(self, path: str) -> int:
        """Take this canvas's default look from a script of ``(format …)``.

        The **path** is kept, not the contents: edit the script and every
        drawing that points at it follows. Re-read whenever the style is
        asserted, so a change shows up without re-attaching.

        Args:
            path: The style script.

        Returns:
            How many commands it holds.

        Raises:
            OSError: If the script can't be read.
        """
        commands, refused = self._read_style(path)
        self._style_path = os.path.abspath(path)
        self._style_commands = commands
        self._style_refused = []
        self._styled_mark = -1
        self.apply_style()
        return len(commands)

    def detach_style(self) -> bool:
        """Stop taking a default look from a script.

        What is already drawn keeps the look it has — a style is how things
        are dressed, not a costume whipped away. Only what comes next is
        untouched by it.

        Returns:
            Whether there had been one.
        """
        had = self._style_path is not None
        self._style_path = None
        self._style_commands = []
        self._style_refused = []
        self._styled_mark = -1
        return had

    def restore_style(self, path: str | None) -> None:
        """Put the attachment back from a snapshot, **without running it**.

        A snapshot already holds every element's look, so replaying it is
        enough to make the canvas right: running the style again would read
        a file once per undo step for no gain. The mark is set to the
        current creation count so :meth:`settle_style` agrees nothing is
        owed until something new is drawn.

        Args:
            path: The style script, or None for no style.
        """
        self._style_path = path or None
        self._style_commands = []  # re-read whenever it is next asserted
        self._style_refused = []
        self._styled_mark = self._seq_counter

    #: What a style is allowed to say. A style describes how things are
    #: *drawn*; a command that **builds** would run again on every pass,
    #: adding another copy of whatever it makes each time anything was drawn
    #: — measured, before this was shut: one (add point …) in a style turned
    #: a single action into two new points.
    STYLE_FORMS = ("format", "define")

    @classmethod
    def _read_style(cls, path: str) -> tuple:
        """Read a style script, keeping only what a style may say.

        Args:
            path: The script to read.

        Returns:
            ``(commands, refused)`` — the lines that will run, in order, and
                a plain-English note about each line that won't.
        """
        from prism.sexpr import SexprError, parse

        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        commands, refused = [], []
        for number, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            if not line or line.startswith(";"):
                continue
            try:
                forms = parse(line)
            except SexprError as exc:
                refused.append(f"line {number}: {exc}")
                continue
            names = [
                form[0].lower()
                for form in forms
                if isinstance(form, list) and form and isinstance(form[0], str)
            ]
            stray = [name for name in names if name not in cls.STYLE_FORMS]
            if not names:
                refused.append(f"line {number}: not a command")
            elif stray:
                refused.append(
                    f"line {number}: ({stray[0]} …) doesn't say how "
                    "something is drawn, and a style runs every time you draw"
                )
            else:
                commands.append(line)
        return commands, refused

    def apply_style(self) -> bool:
        """Run the style over the canvas, dressing anything not spoken for.

        The script is **re-read** each time, so editing it and drawing
        anything is enough to see the change. An element formatted by hand is
        passed over — :meth:`applying_default_style` is how it knows.

        Commands run through an interpreter of the canvas's own, not the
        console's: a style is self-contained, and running it through the
        console would echo it and record it into the next script you saved.

        Returns:
            Whether a style ran.
        """
        if self._style_path is None:
            return False
        try:
            self._style_commands, refused = self._read_style(self._style_path)
        except OSError as exc:
            self.statusMessage.emit(
                f"Couldn't read the style {self._style_path}: {exc}"
            )
            return False
        # Said when it starts being true and not again, since a style is
        # asserted on every action and a standing complaint would be noise.
        if refused != self._style_refused:
            self._style_refused = refused
            for note in refused:
                self.statusMessage.emit(f"Style: {note}")
        if self._style_interpreter is None:
            from prism.commands import CommandInterpreter

            self._style_interpreter = CommandInterpreter(self)
        self._styling_depth += 1
        try:
            for command in self._style_commands:
                output, good = self._style_interpreter.run(command)
                if not good:
                    self.statusMessage.emit(f"Style: {output}")
        finally:
            self._styling_depth -= 1
        self._styled_mark = self._seq_counter
        return True

    def settle_style(self) -> None:
        """Re-assert the style if anything has been drawn since it last ran.

        Called as an action finishes, which is often; the creation counter is
        what keeps that cheap. A drag, a relabelling, a format — none of them
        make anything, so none of them set the style running over the whole
        canvas again.
        """
        if self._style_path is None or self._styling_depth:
            return
        if self._seq_counter != self._styled_mark:
            self.apply_style()

    def set_command_runner(self, runner: Callable | None) -> None:
        """Let canvas actions go through the console.

        Given a ``run_command(text)`` callable, a canvas action that has a
        console equivalent is performed *as* that command — echoed in the
        console and recorded into the next script saved, so a figure built by
        clicking can be replayed as one built by typing.

        Args:
            runner: Callable taking one command line, or None to go direct.
        """
        self._run_command = runner

    def run_as_command(self, text: str) -> bool:
        """Run a console command on the canvas's behalf, if one can be run.

        Args:
            text: The command line, e.g. ``(add horizon 1/3)``.

        Returns:
            Whether it went through the console; False means the caller should
                do the work itself.
        """
        if self._run_command is None:
            return False
        self._run_command(text)
        return True

    def horizon_fraction_at(self, y: float) -> float:
        """Where a height sits down the reference frame, as a fraction.

        The inverse of what :meth:`add_horizon` does with its argument. Values
        outside 0-1 mean above or below the frame, which is allowed — the
        canvas is bigger than the frame.

        Args:
            y: A height in scene coordinates.

        Returns:
            The fraction.
        """
        rect = self.reference_rect()
        return (y - rect.top()) / rect.height()

    def vertical_fraction_at(self, x: float) -> float:
        """Where a width sits across the reference frame, as a fraction.

        What :meth:`horizon_fraction_at` does for a height. Values outside
        0-1 mean left or right of the frame, which is allowed.

        Args:
            x: A width in scene coordinates.

        Returns:
            The fraction.
        """
        rect = self.reference_rect()
        return (x - rect.left()) / rect.width()

    def add_horizon_at(self, scene_pos: QPointF) -> LineItem:
        """Add a horizon through a position on the canvas.

        The same thing :meth:`add_horizon` makes, placed where you clicked
        rather than at a fraction of the reference frame — so it can be put
        against the geometry already on the canvas instead of measured out.

        Args:
            scene_pos: Where to put it, in scene coordinates; only the height
                matters, since the line is horizontal.

        Returns:
            The new line.
        """
        return self._add_horizon_at_y(scene_pos.y())

    def add_vertical_at(self, scene_pos: QPointF) -> LineItem:
        """Add a vertical through a position on the canvas.

        What :meth:`add_horizon_at` is to :meth:`add_horizon`.

        Args:
            scene_pos: Where to put it, in scene coordinates; only the
                width matters, since the line is vertical.

        Returns:
            The new line.
        """
        return self._add_vertical_at_x(scene_pos.x())

    def _add_horizon_at_y(self, y: float) -> LineItem:
        rect = self.reference_rect()
        return self._add_locked_line(
            QPointF(rect.left(), y), QPointF(rect.right(), y)
        )

    def _add_vertical_at_x(self, x: float) -> LineItem:
        rect = self.reference_rect()
        return self._add_locked_line(
            QPointF(x, rect.top()), QPointF(x, rect.bottom())
        )

    def _add_locked_line(self, start: QPointF, end: QPointF) -> LineItem:
        """An orientation-locked line spanning the frame, as one undo step.

        Args:
            start: One end of the span; the line itself is infinite, so
                the two only fix its direction and its handles.
            end: The other end.

        Returns:
            The new line.
        """
        line = self.add_line(start, end)
        line.set_orientation_locked(True)
        self.on_line_changed(line)
        self.commit_undo()
        return line

    def _tag(self, item) -> None:
        """Stamp a creation sequence number for stable auto-label ordering."""
        self._seq_counter += 1
        item._seq = self._seq_counter

    def _handle_line_click(self, pos: QPointF) -> None:
        if self._line_start is None:
            snap = self.snap_target(pos)
            start = snap.center() if snap else pos
            self._line_start = start
            self._line_start_point = snap
            self._preview_line = LineItem(start, start)
            preview_pen = QPen(QColor("#999999"), 1, Qt.DashLine)
            preview_pen.setCosmetic(True)
            self._preview_line.setPen(preview_pen)
            self.addItem(self._preview_line)
            self.statusMessage.emit("Line: click the end point (Esc to cancel).")
        else:
            snap = self.snap_target(pos, exclude=self._start_exclude())
            end = snap.center() if snap else pos
            start = self._line_start
            start_point = self._line_start_point
            self._cancel_line()
            if start != end:
                line = self.add_line(start, end)
                if start_point is not None:
                    line.bind_endpoint(1, start_point)
                if snap is not None:
                    line.bind_endpoint(2, snap)
                self.on_line_changed(line)
            self.hide_snap_indicator()
            self._emit_hint()
            self.commit_undo()

    def _start_exclude(self):
        return (self._line_start_point,) if self._line_start_point else ()

    def _cancel_line(self) -> None:
        if self._preview_line is not None:
            self.removeItem(self._preview_line)
            self._preview_line = None
        self._line_start = None
        self._line_start_point = None

    # -- Dependency propagation -------------------------------------------

    def on_point_moved(self, point: PointItem) -> None:
        """A point moved: bring everything computed from it up to date."""
        self.propagate_from(point)

    def propagate_from(self, changed: Changed) -> None:
        """Re-place everything downstream of ``changed``, in dependency order.

        The order comes from :class:`~prism.dependencies.DependencyGraph`, so
        each item is re-placed only once everything it is computed from has
        been. That replaces the old fixed sweep (points drive lines, lines
        drive anchored points, crossings last), which could only ever leave
        crossings as leaves.

        Args:
            changed: The item that moved, or several of them.
        """
        if self._syncing_anchors:
            return
        self._syncing_anchors = True
        try:
            graph = DependencyGraph(self)
            for item in graph.update_order(changed):
                self._replace(item, graph)
        finally:
            self._syncing_anchors = False
        self.settle_ideal_points()
        self.recompute_intersections()
        self.settle_definitions()

    def would_cycle(self, dependent: Geometry, dependency: Geometry) -> bool:
        """Whether computing ``dependent`` from ``dependency`` would be circular.

        Ask before creating a dependency on something that already exists —
        binding an endpoint, pinning, anchoring. Making new geometry is always
        safe, since nothing can depend on it yet.

        Args:
            dependent: The item that would be computed from the other.
            dependency: The item it would be computed from.

        Returns:
            Whether the relationship would define a position in terms of
                itself.
        """
        return DependencyGraph(self).would_cycle(dependent, dependency)

    def settle_definitions(self) -> None:
        """Re-decide across the whole scene what currently has a position.

        The targeted walk in :meth:`propagate_from` settles everything
        downstream of a move; this catches the rest — markers created, revived
        or retired by :meth:`recompute_intersections` afterwards, and the state
        of a scene just rebuilt from a snapshot.
        """
        graph = DependencyGraph(self)
        for item in graph.full_order():
            self._set_defined(item, graph)

    def _set_defined(self, item, graph: DependencyGraph) -> bool:
        """Decide whether ``item`` still has a position, and mark it.

        Undefined-ness cascades: whatever is computed from something that has
        no position has none either.

        Args:
            item: The point or line to judge.
            graph: The dependency graph it belongs to.

        Returns:
            Whether the item is defined.
        """
        undefined = any(
            dependency.position_undefined()
            for dependency in graph.dependencies(item)
        )
        if not undefined and isinstance(item, PointItem) and item.has_anchor():
            undefined = item.anchor().position() is None
        item.set_position_undefined(undefined)
        return not undefined

    def _replace(self, item, graph: DependencyGraph) -> None:
        """Put one item back where its dependencies now say it belongs."""
        if not self._set_defined(item, graph):
            return  # nowhere to put it; it is hidden until its definition holds
        if isinstance(item, LineItem):
            for end in (1, 2):
                bound = item.bound_point(end)
                if bound is not None:
                    item.sync_from_point(bound)
            if item.pivot() is not None:
                item.sync_from_pivot()
            if item.range_anchor() is not None:
                item.prepareGeometryChange()
                item.update()
        elif isinstance(item, PointItem) and item.has_anchor():
            item.sync_to_anchor()

    def on_point_detached(self, point: PointItem) -> None:
        """A point's anchor released (e.g. an intersection point was dragged).

        Drop it from the managed intersection set so it becomes a free point;
        the crossing gets a fresh marker on the next recompute.
        """
        if point in self._meets:
            self._meets.remove(point)

    # -- Pencils (pinning lines through a point) --------------------------

    def pin_lines_through(self, point: PointItem) -> int:
        """Pin every unpinned line passing through ``point`` to pivot on it.

        Returns the number of lines newly pinned.
        """
        radius = self.snap_radius()
        count = 0
        skipped = 0
        for line in self._lines():
            if line.has_pivot():
                continue
            # Use the visible extent so any line drawn through the point
            # qualifies, not just one whose defining endpoints straddle it.
            proj = _closest_on_segment(point.center(), line.display_line())
            if QLineF(point.center(), proj).length() <= radius:
                if self.would_cycle(line, point):
                    skipped += 1
                    continue
                line.set_pivot(point)
                count += 1
        if skipped:
            self.statusMessage.emit(
                f"Skipped {skipped} line(s): the point is computed from them, "
                "so pinning them to it would be circular."
            )
        return count

    def unpin_lines_through(self, point: PointItem) -> int:
        count = 0
        for line in self._lines():
            if line.pivot() is point:
                line.clear_pivot()
                count += 1
        return count

    # -- Anchoring points to lines ----------------------------------------

    def selected_point_line_pair(self) -> tuple:
        """The selected points and the single selected line, if that's the mix.

        Returns:
            A ``(points, line)`` tuple, or ``(None, None)`` when the selection
                isn't exactly one line plus at least one point.
        """
        # A point the lines already pin completely has no freedom to give to
        # another line, so it isn't offered — not because of what kind of point
        # it is, but because of how it is constrained.
        points = [
            it
            for it in self.selectedItems()
            if isinstance(it, PointItem) and not it.is_determined()
        ]
        lines = [it for it in self.selectedItems() if isinstance(it, LineItem)]
        if points and len(lines) == 1:
            return points, lines[0]
        return None, None

    def anchor_points_to_line(self, points, line: LineItem) -> int:
        """Constrain each point to lie on ``line``. Returns how many anchored."""
        anchored = 0
        skipped = 0
        ideal = 0
        for point in points:
            if point.is_at_infinity():
                # It has no position to slide along a line: it is a direction.
                # Anchoring would quietly replace it with an ordinary point
                # parked on the frame edge, which is not what was asked for.
                ideal += 1
                continue
            if self.would_cycle(point, line):
                skipped += 1
                continue
            point.set_anchor_line(line)
            anchored += 1
        if skipped:
            self.statusMessage.emit(
                f"Skipped {skipped} point(s): that line is computed from them, "
                "so anchoring them to it would be circular."
            )
        if ideal:
            self.statusMessage.emit(
                f"Skipped {ideal} point(s) at infinity: a point at infinity is "
                "a direction, so there is nothing to slide along a line."
            )
        self.recompute_intersections()
        self.settle_definitions()
        self.commit_undo()
        return anchored

    def _points_anchored_to(self, line: LineItem):
        # Line-anchored points only. Intersection markers are cleaned up by
        # the recompute when a line goes away, and a point at infinity by
        # _drop_line_from_ideal_points — it belongs to a direction, not to the
        # one line that surfaced it, so freeing it here would be wrong.
        return [
            it
            for it in self.items()
            if isinstance(it, PointItem)
            and not it.is_meet()
            and not it.is_at_infinity()
            and it.anchor_references_line(line)
        ]

    def add_projectivity(self, point: PointItem, angles: list) -> list:
        """Create a pencil of lines through ``point`` at the given angles.

        Angles are degrees clockwise from horizontal. Each line is infinite and
        pinned to ``point`` (so the pencil rotates about it).

        A **point at infinity** has no pencil of this kind: every line through
        it runs in its one direction, so they differ by position rather than
        angle. Nothing is drawn for one.

        Args:
            point: The centre of the pencil.
            angles: The angles to draw, in degrees clockwise from horizontal.

        Returns:
            The lines created, which is empty for a point at infinity.
        """
        if point.is_at_infinity():
            self.statusMessage.emit(
                "A point at infinity has no pencil of angles: every line "
                "through it runs the same way. Join it to a point instead, "
                "for the parallel through that point."
            )
            return []
        center = point.center()
        half = 60.0  # defining half-length; rendering is infinite
        created = []
        for angle in angles:
            r = math.radians(angle)
            dx, dy = half * math.cos(r), half * math.sin(r)
            line = self.add_line(
                QPointF(center.x() - dx, center.y() - dy),
                QPointF(center.x() + dx, center.y() + dy),
            )
            line.set_pivot(point)
            created.append(line)
        self.recompute_intersections()
        self.commit_undo()
        return created

    def add_pencil(self, point: PointItem, count: int) -> list:
        """Draw ``count`` lines through a point, evenly spaced.

        **The spacing is 180°/count, not 360°/count**, and that is geometry
        rather than a saving. A line has no direction to it: the line at 10°
        through a point and the line at 190° through it are *the same line*.
        The directions through a point therefore fill half a turn, not a
        whole one, and dividing 360 would draw every line twice over for an
        even count — ten lines asked for, five drawn, each with a twin
        stacked exactly on it.

        What you see is still a fan filling the circle. Each line runs both
        ways from the point, so ``count`` lines make ``2 × count`` rays,
        evenly spaced right round — which is what "evenly spaced around the
        point" looks like on the canvas.

        The first line is horizontal; the rest follow clockwise from it.

        Args:
            point: The centre of the pencil.
            count: How many lines; one or more.

        Returns:
            The lines created, empty for a point at infinity (which has no
                pencil of angles — see :meth:`add_projectivity`).
        """
        if count < 1:
            return []
        step = 180.0 / count
        return self.add_projectivity(point, [i * step for i in range(count)])

    def lines_through_both(self, first: PointItem, second: PointItem) -> list:
        """Every line both points lie on, in creation order.

        Measured with :meth:`~prism.items.line_item.LineItem.passes_through`,
        so a recorded relation counts outright and anything else has to look
        like it is on the line.

        Args:
            first: One point.
            second: The other.

        Returns:
            The lines through both, which may be none.
        """
        if first is second:
            return []
        return [
            line
            for line in self.ordered_lines()
            if line.passes_through(first) and line.passes_through(second)
        ]

    def segment_between(
        self, line: LineItem, first: PointItem, second: PointItem
    ) -> bool:
        """Draw only the part of ``line`` between two points on it.

        Args:
            line: The line to cut down.
            first: One bounding point.
            second: The other.

        Returns:
            Whether anything changed.
        """
        if first is second:
            return False
        line.set_segment_ends(first, second)
        self.on_line_changed(line)
        self.recompute_intersections()
        self.settle_definitions()
        self.commit_undo()
        return True

    def show_full_line(self, line: LineItem) -> None:
        """Draw the whole of ``line`` again, however it was cut down.

        An anchor point that **Define Visible Range…** made to hold the
        extents goes with it: it was never part of the figure, only of the
        range. The two points bounding a segment are the figure, and stay.

        Args:
            line: The line to restore.
        """
        anchor = line.range_anchor()
        line.clear_visible_range()
        if anchor is not None:
            self._remove_geometry(anchor)
        self.on_line_changed(line)
        self.recompute_intersections()
        self.settle_definitions()
        self.commit_undo()

    def on_line_changed(self, line: LineItem) -> None:
        """A line's geometry changed: bring everything computed from it up to date."""
        self.propagate_from(line)

    def _lines(self):
        return [
            it
            for it in self.items()
            if isinstance(it, LineItem) and it is not self._preview_line
        ]

    # -- Naming (shared with the console) ----------------------------------

    def ordered_points(self):
        """All points, in the id order used for names (P1, P2, ...)."""
        return sorted(
            (it for it in self.items() if isinstance(it, PointItem)),
            key=lambda p: getattr(p, "_seq", 0),
        )

    def ordered_lines(self):
        """All lines, in the id order used for names (L1, L2, ...)."""
        return sorted(self._lines(), key=lambda ln: getattr(ln, "_seq", 0))

    def element_name(self, item) -> str:
        """A stable-ish display name: label if set, else a P#/L# id."""
        label = item.label_text() if hasattr(item, "label_text") else ""
        if isinstance(item, PointItem):
            base = f"P{self.ordered_points().index(item) + 1}" if item in self.ordered_points() else "P?"
        elif isinstance(item, LineItem):
            base = f"L{self.ordered_lines().index(item) + 1}" if item in self.ordered_lines() else "L?"
        else:
            return type(item).__name__
        return f'{base} "{label}"' if label else base

    def recompute_intersections(self) -> None:
        """Maintain one point wherever lines meet.

        Crossings are gathered first and then **grouped by place**: lines that
        concur give a single point carrying all of them, not one point per
        pair stacked on top of each other. A point keeps its identity — and so
        its label, selection and anything built on it — while at least two of
        its lines still meet there.
        """
        if self._updating:
            return
        self._updating = True
        try:
            self._apply_meets(self._gather_meeting_places())
        finally:
            self._updating = False

    def _gather_meeting_places(self) -> list:
        """Where lines currently meet, and which lines meet at each place.

        Returns:
            ``[[position, [lines…]], …]``, one entry per place.
        """
        # An undefined line has no position, so it crosses nothing.
        lines = [ln for ln in self._lines() if not ln.position_undefined()]
        tolerance = self.crossing_tolerance()
        places: list = []
        for first in range(len(lines)):
            for second in range(first + 1, len(lines)):
                a, b = lines[first], lines[second]
                where = self._intersection_of(a, b)
                if where is None:
                    continue
                place = None
                for candidate in places:
                    if QLineF(candidate[0], where).length() <= tolerance:
                        place = candidate
                        break
                if place is None:
                    places.append([where, [a, b]])
                else:
                    for line in (a, b):
                        if not any(other is line for other in place[1]):
                            place[1].append(line)
        return places

    def _apply_meets(self, places: list) -> None:
        """Bring the scene's meet points into line with ``places``."""
        spare = list(self._meets)
        for where, lines in places:
            point = self._claim_meet(spare, lines)
            if point is None:
                if not self._auto_intersect:
                    continue  # nobody asked for this crossing
                self._new_meet(where, lines)
            else:
                spare.remove(point)
                point.anchor().set_lines(lines)
                point.set_position_undefined(False)
                point.sync_to_anchor()
        for point in spare:
            if point.anchor() is None or point.anchor().kind != "meet":
                # Released (its anchor was removed): an ordinary point now, and
                # not the scene's to manage.
                self._meets.remove(point)
                continue
            if self._meet_is_spoken_for(point):
                # Something is built on this meet, or you have said something
                # about it, so it outlives the crossing: undefined, ready to
                # come back when the lines meet again.
                point.set_position_undefined(True)
            else:
                self._meets.remove(point)
                self._retire_point(point)

    def _meet_is_spoken_for(self, point: PointItem) -> bool:
        """Whether a crossing marker is wanted apart from the lines crossing.

        The reasons a marker outlives its crossing, and the same reasons it
        survives ``auto-intersect`` being switched off: something is built on
        it, it bounds a drawn segment, you have named it, you have hidden it
        (so the scene is remembering that choice), or you asked for it by
        name in the first place.

        Args:
            point: The marker to judge.

        Returns:
            Whether to keep it.
        """
        return bool(
            self._is_depended_on(point)
            or self._bounds_a_segment(point)
            or point.label_text()
            or not point.is_shown()
            or point.was_asked_for()
        )

    def _new_meet(self, where: QPointF, lines: list) -> PointItem:
        """Put a marker at a crossing and take it into the scene's keeping.

        Args:
            where: The scene position.
            lines: The lines meeting there.

        Returns:
            The new marker.
        """
        point = PointItem(where)
        point.set_anchor(MeetAnchor(lines))
        self._apply_default_point_style(point)
        self._tag(point)
        self.addItem(point)
        self._meets.append(point)
        return point

    @staticmethod
    def _claim_meet(candidates: list, lines: list):
        """The existing meet point that belongs to ``lines``, if any.

        Identity follows the lines: a point is the same point while two of the
        lines meeting there are still the ones that defined it. That keeps a
        label and anything built on it attached as other lines come and go.
        """
        for point in candidates:
            anchor = point.anchor()
            if anchor is None or anchor.kind != "meet":
                continue  # no longer a meet; it will be dropped below
            shared = sum(1 for line in lines if anchor.references_line(line))
            if shared >= 2:
                return point
        return None

    def items_at(self, scene_pos: QPointF) -> list:
        """Items under a scene position, topmost first.

        Hit-tests through the view's transform, which matters for points:
        they carry ``ItemIgnoresTransformations`` so their clickable radius is
        in *screen pixels*. Without the transform Qt reads that radius as scene
        units instead, which shrinks the target as you zoom out — a point was
        winning a click only within about one pixel at the default zoom.

        Args:
            scene_pos: Where to look, in scene coordinates.

        Returns:
            The items there, topmost first.
        """
        views = self.views()
        transform = views[0].viewportTransform() if views else QTransform()
        return self.items(
            scene_pos, Qt.IntersectsItemShape, Qt.DescendingOrder, transform
        )

    def selected_lines(self) -> list:
        """The selected lines, in the order they were created."""
        return sorted(
            (it for it in self.selectedItems() if isinstance(it, LineItem)),
            key=lambda it: getattr(it, "_seq", 0),
        )

    def meet_of(self, a: LineItem, b: LineItem) -> PointItem | None:
        """The point where two lines meet, if they meet on the canvas.

        There is no making one: a point is already kept wherever lines cross,
        so this finds it. It may be hidden — that is a choice about drawing,
        not about whether the point is there.

        It need not be a crossing marker. A point the figure already records
        on both lines **is** where they meet, since two distinct lines have
        only the one common point, and the sweep leaves such a point alone
        rather than stacking a marker on top of it. That is the usual case
        the moment a construction lands somewhere the figure has already
        been: without this, the crossing of two lines through a labelled
        point reads back as no crossing at all.

        Args:
            a: One line.
            b: The other.

        Returns:
            The meet point, or None when the two don't currently cross.
        """
        if a is b:
            return None  # a line meets itself everywhere, so at no one point
        for point in self._meets:
            if point.position_undefined():
                continue
            anchor = point.anchor()
            if anchor.references_line(a) and anchor.references_line(b):
                return point
        # Parallel lines cross nowhere on the canvas, but they do meet — at
        # their shared point at infinity, once it has been surfaced.
        for point in self.ideal_points():
            anchor = point.anchor()
            if anchor.references_line(a) and anchor.references_line(b):
                return point
        # A point the figure records on both lines, crossing marker or not —
        # and standing where they actually cross. Both halves are needed.
        # Recorded relations alone would admit a point that only anchors a
        # line's visible range, which is projected onto the line rather than
        # on it; nearness alone would admit a point that happens to sit at
        # the crossing without the figure saying anything of the sort.
        # _crossing_place, not _intersection_of: that one answers None for
        # exactly this case, to stop the sweep stacking a marker on a point
        # already standing at the crossing. Here that point is the answer.
        where = self._crossing_place(a, b)
        if where is not None:
            tolerance = self.snap_radius()
            for point in self.ordered_points():
                if QLineF(point.center(), where).length() > tolerance:
                    continue
                on = self.lines_through(point)
                if any(ln is a for ln in on) and any(ln is b for ln in on):
                    return point
        if not self._auto_intersect:
            # Nothing was swept up, because the canvas isn't sweeping. Asking
            # for this one is what brings it into being — and marks it as
            # asked for, so it stays.
            return self._mark_meet_of(a, b)
        return None

    def _mark_meet_of(self, a: LineItem, b: LineItem) -> PointItem | None:
        """Put a marker where two lines cross, whether or not they were swept.

        For ``auto-intersect`` off, where the crossing is real but unmarked.
        The place is found the same way the automatic sweep finds it, so a
        third line already concurrent there joins the same point rather than
        a second one appearing on top of it.

        Args:
            a: One line.
            b: The other.

        Returns:
            The marker, or None if the two don't cross on the canvas.
        """
        for where, lines in self._gather_meeting_places():
            if any(ln is a for ln in lines) and any(ln is b for ln in lines):
                point = self._new_meet(where, lines)
                point.set_asked_for(True)
                self.settle_definitions()
                return point
        return None

    def point_id(self, point: PointItem) -> str:
        """The console id for a point (``P1``), as ``(list)`` numbers them."""
        ordered = self.ordered_points()
        return f"P{ordered.index(point) + 1}" if point in ordered else "P?"

    def element_id(self, item) -> str:
        """The console id for a point or line."""
        if isinstance(item, PointItem):
            return self.point_id(item)
        if isinstance(item, LineItem):
            return self.line_id(item)
        return "?"

    def canvas_fractions(self, scene_pos: QPointF) -> tuple:
        """A position as the across/down fractions the console uses.

        The inverse of :meth:`add_point_at`, so a click can be expressed as
        the command that would place a point there.

        Args:
            scene_pos: A position in scene coordinates.

        Returns:
            An ``(across, down)`` pair; outside 0-1 means outside the frame.
        """
        rect = self.reference_rect()
        return (
            (scene_pos.x() - rect.left()) / rect.width(),
            (scene_pos.y() - rect.top()) / rect.height(),
        )

    def fraction_along_line(
        self, line: LineItem, scene_pos: QPointF
    ) -> float | None:
        """How far along a line's visible span a position lies.

        The inverse of :meth:`add_point_on_line`, so a click on a line can be
        expressed as the command that would put a point there.

        Args:
            line: The line.
            scene_pos: A position on (or beside) it.

        Returns:
            The fraction, or None if the line doesn't cross the frame.
        """
        span = line.span_in_rect(self.reference_rect())
        if span is None:
            return None
        start, end = span
        dx, dy = end.x() - start.x(), end.y() - start.y()
        length_squared = dx * dx + dy * dy
        if length_squared == 0:
            return None
        return (
            (scene_pos.x() - start.x()) * dx + (scene_pos.y() - start.y()) * dy
        ) / length_squared

    def lines_through(self, point: PointItem) -> list:
        """Every line this point is recorded as lying on.

        That is: lines whose crossing it is, lines bound to it at an endpoint,
        lines pinned to pivot on it, lines anchoring their visible range to
        it, lines drawn only as far as it, and the line it slides along. A
        line that merely happens to pass through the point, with no relation
        recorded, is **not** included — the relations are what the figure is
        built from.

        Args:
            point: The point to look from.

        Returns:
            The lines, in creation order.
        """
        anchor = point.anchor() if point.has_anchor() else None
        found = [
            line
            for line in self._lines()
            if line.bound_point(1) is point
            or line.bound_point(2) is point
            or line.pivot() is point
            or line.range_anchor() is point
            or line.bounded_by(point)
            or (anchor is not None and anchor.references_line(line))
        ]
        return sorted(found, key=lambda line: getattr(line, "_seq", 0))

    def line_id(self, line: LineItem) -> str:
        """The console id for a line (``L1``), as ``(list)`` numbers them."""
        ordered = self.ordered_lines()
        return f"L{ordered.index(line) + 1}" if line in ordered else "L?"

    def hidden_points(self) -> list:
        """Every point currently hidden by choice."""
        return [
            it
            for it in self.items()
            if isinstance(it, PointItem) and not it.is_shown()
        ]

    def show_all_points(self) -> int:
        """Show every hidden point again.

        Returns:
            How many were shown.
        """
        hidden = self.hidden_points()
        for point in hidden:
            point.set_shown(True)
        if hidden:
            self.commit_undo()
        return len(hidden)

    def _bounds_a_segment(self, point) -> bool:
        """Whether some line is drawn only as far as ``point``.

        Nothing is *computed* from a segment end — the line lies where it lies
        either way — so this is asked separately from
        :meth:`_is_depended_on`. It is still a reason for a crossing to
        outlive its lines meeting: the segment it bounds is the user's, and
        losing the point would quietly undo it.
        """
        return any(line.bounded_by(point) for line in self._lines())

    def _is_depended_on(self, item) -> bool:
        """Whether any geometry in the scene is computed from ``item``."""
        for other in self.items():
            if other is item or not isinstance(other, (PointItem, LineItem)):
                continue
            if any(d is item for d in dependencies_of(other)):
                return True
        return False

    def _crossing_place(self, a: LineItem, b: LineItem) -> QPointF | None:
        """Where two lines cross, as geometry, before any question of markers.

        The *drawn* segments, grown by a hair, so a crossing is where the
        lines are shown to meet and a segment bounded by two points keeps the
        crossings that bound it (:meth:`~prism.items.line_item.LineItem.meeting_line`).
        :meth:`_intersection_of` asks the further question of whether a marker
        belongs here; this asks only for the place.

        Args:
            a: One line.
            b: The other.

        Returns:
            The crossing, or None when the drawn parts don't meet.
        """
        kind, point = a.meeting_line(b).intersects(b.meeting_line(a))
        if kind != QLineF.IntersectionType.BoundedIntersection:
            return None
        return point

    def _intersection_of(self, a: LineItem, b: LineItem) -> QPointF | None:
        point = self._crossing_place(a, b)
        if point is None:
            return None
        # One point per place: if something is already there, that point *is*
        # the meet, and a second one stacked on it would be the same point
        # twice. (N concurrent lines still leave N stacked — see CLAUDE.md.)
        # The same tolerance as grouping crossings with each other, since it
        # is the same question asked of a point that was placed rather than
        # computed.
        radius = self.crossing_tolerance()
        for item in self.items():
            if isinstance(item, PointItem) and not item.is_meet():
                if QLineF(point, item.center()).length() <= radius:
                    return None
        return point

    # -- Context menu / labeling ------------------------------------------

    def contextMenuEvent(self, event):
        # Route to the topmost label / point / line under the cursor; a blank
        # spot shows the scene-level menu.
        target = None
        for item in self.items_at(event.scenePos()):
            if isinstance(item, (LabelItem, PointItem, LineItem)):
                target = item
                break

        if target is not None:
            # Qt fills in pos() only when it delivers the event to an item
            # itself; routing it by hand leaves pos() at (0, 0), which silently
            # told handlers every click landed on the item's own origin.
            event.setPos(target.mapFromScene(event.scenePos()))
            target.contextMenuEvent(event)
            return

        menu = QMenu()
        # A click out here, but near a line you have selected, almost certainly
        # means that line — so offer both and let the menu ask.
        near_line = self.nearest_selected_line(event.scenePos())
        line_point_action = (
            menu.addAction("Add Point to Line") if near_line is not None else None
        )
        # The selected line's ideal point, offered out here for the same
        # reason: a click near a line you have selected means that line.
        infinity_action = (
            menu.addAction("Add Point at Infinity")
            if near_line is not None and near_line.ideal_direction() is not None
            else None
        )
        free_point_action = menu.addAction("Add Free Point")
        horizon_action = menu.addAction("Add Horizon")
        vertical_action = menu.addAction("Add Vertical")
        menu.addSeparator()
        hidden = self.hidden_points()
        show_action = (
            menu.addAction(f"Show {len(hidden)} Hidden Point(s)") if hidden else None
        )
        auto_action = menu.addAction("Auto-label Scene")
        clear_action = menu.addAction("Clear All Labels")
        chosen = menu.exec(event.screenPos())
        if line_point_action is not None and chosen is line_point_action:
            self.point_on_line_command(near_line, event.scenePos())
        elif infinity_action is not None and chosen is infinity_action:
            if not self.run_as_command(
                f"(point {self.line_id(near_line)} infinity)"
            ):
                self.add_point_at_infinity(near_line)
        elif chosen is free_point_action:
            across, down = self.canvas_fractions(event.scenePos())
            if not self.run_as_command(
                f"(add point {_number(across)} {_number(down)})"
            ):
                self.add_free_point(event.scenePos())
        elif chosen is horizon_action:
            fraction = self.horizon_fraction_at(event.scenePos().y())
            if not self.run_as_command(f"(add horizon {_number(fraction)})"):
                self.add_horizon_at(event.scenePos())
        elif chosen is vertical_action:
            fraction = self.vertical_fraction_at(event.scenePos().x())
            if not self.run_as_command(f"(add vertical {_number(fraction)})"):
                self.add_vertical_at(event.scenePos())
        elif show_action is not None and chosen is show_action:
            if not self.run_as_command("(show -all)"):
                self.show_all_points()
        elif chosen is auto_action:
            if not self.run_as_command("(label -auto)"):
                self.auto_label()
        elif chosen is clear_action:
            if not self.run_as_command("(label -clear)"):
                self.clear_labels()
        event.accept()

    def label_element(self, item: PointItem | LineItem, text: str) -> None:
        """Label one point or line, in the scene's convention.

        Points are set upright and lines italic, matching
        :meth:`auto_label`, so a labelled-by-hand element sits beside
        auto-labelled ones without looking out of place.

        Args:
            item: The point or line to label.
            text: The label; an empty string removes it.
        """
        item.set_label(text)
        self._set_label_italic(item, isinstance(item, LineItem))
        self.commit_undo()

    def auto_label(self) -> tuple[int, int]:
        """Label points A, B, C… (upright) and lines a, b, c… (italic).

        Every point is labelled, including the ones that mark where lines
        cross: a crossing is a point of the figure like any other, and in a
        construction it is usually the one you most need to name. An
        intersection marker keeps the same identity as its lines move, so its
        label stays with it.

        Points at infinity are left alone. They arrive named — Omega, and so
        on — and that name says what the point is, which a letter from the
        sequence would only take away. The lettering skips them, so the finite
        points still read A, B, C in order.

        Returns:
            How many points and lines were labelled.
        """
        points = sorted(
            (
                it
                for it in self.items()
                if isinstance(it, PointItem) and not it.is_at_infinity()
            ),
            key=lambda it: getattr(it, "_seq", 0),
        )
        lines = sorted(
            (
                it
                for it in self.items()
                if isinstance(it, LineItem) and it is not self._preview_line
            ),
            key=lambda it: getattr(it, "_seq", 0),
        )
        for i, point in enumerate(points):
            point.set_label(_letters(i).upper())
            self._set_label_italic(point, False)
        for i, line in enumerate(lines):
            line.set_label(_letters(i))
            self._set_label_italic(line, True)
        self.commit_undo()
        return len(points), len(lines)

    def clear_labels(self) -> int:
        """Remove every label on the canvas.

        Returns:
            How many labels were removed.
        """
        cleared = 0
        for item in self.items():
            if isinstance(item, (PointItem, LineItem)) and item.label_text():
                item.set_label("")
                cleared += 1
        self.commit_undo()
        return cleared

    @staticmethod
    def _set_label_italic(item, italic: bool) -> None:
        label = item.label_item()
        if label is None:
            return
        font = label.font()
        font.setItalic(italic)
        label.apply_style(font, label.brush().color())

    # -- Grouping ----------------------------------------------------------

    def group_selected(self) -> GroupItem | None:
        """Group the selected top-level items into a single unit."""
        items = [
            it
            for it in self.selectedItems()
            if isinstance(it, (PointItem, LineItem, GroupItem))
            and it.parentItem() is None
        ]
        if len(items) < 2:
            return None
        group = GroupItem()
        self.addItem(group)
        for it in items:
            group.addToGroup(it)
        self.clearSelection()
        group.setSelected(True)
        self.recompute_intersections()
        self.commit_undo()
        return group

    def ungroup_selected(self) -> int:
        """Break the selected groups back into their members."""
        groups = [it for it in self.selectedItems() if isinstance(it, GroupItem)]
        for group in groups:
            children = list(group.childItems())
            self.destroyItemGroup(group)
            # Reparented children aren't re-registered in the scene's selection
            # index; remove/re-add restores it (positions are preserved).
            for child in children:
                if child.scene() is self:
                    self.removeItem(child)
                    self.addItem(child)
                    child.setSelected(True)
        self.recompute_intersections()
        self.commit_undo()
        return len(groups)

    def on_group_moved(self, group: GroupItem) -> None:
        # Children moved rigidly with the group; re-baseline pivots so a later
        # independent pivot move doesn't double-apply this translation.
        for line in self._lines():
            line.refresh_pivot_reference()
        self.recompute_intersections()

    # -- Editing -----------------------------------------------------------

    def delete_selected(self) -> None:
        for item in list(self.selectedItems()):
            # A crossing can't be removed — the lines still meet there, and the
            # recompute would put it straight back. Hiding it is what deleting
            # one can honestly mean.
            if isinstance(item, PointItem) and item.is_meet():
                item.set_shown(False)
                continue
            self._remove_geometry(item)
        self.recompute_intersections()
        self.commit_undo()

    def remove_element(self, item: PointItem | LineItem | GroupItem) -> None:
        """Remove one item from the canvas, detaching whatever referenced it.

        Lines bound or pinned to a removed point stay on the canvas and simply
        come free — the same thing the Delete key does, so the console and the
        canvas agree.

        Args:
            item: The point, line or group to remove.
        """
        self._remove_geometry(item)
        self.recompute_intersections()
        self.commit_undo()

    def _remove_geometry(self, item) -> None:
        if isinstance(item, GroupItem):
            # Detach references to the group's child points, then remove the
            # group (which removes its children too).
            for child in item.childItems():
                self._detach_point_references(child)
            self.removeItem(item)
            return
        if isinstance(item, PointItem):
            self._detach_point_references(item)
        elif isinstance(item, LineItem):
            # Release any line-anchored points (they become free).
            for point in self._points_anchored_to(item):
                point.clear_anchor()
            self._drop_line_from_ideal_points(item)
        self.removeItem(item)

    def _detach_point_references(self, point) -> None:
        """Unbind/unpin any lines that reference ``point``."""
        if not isinstance(point, PointItem):
            return
        for line in self._lines():
            for end in (1, 2):
                if line.bound_point(end) is point:
                    line.unbind_endpoint(end)
            if line.pivot() is point:
                line.clear_pivot()
            if line.range_anchor() is point or line.bounded_by(point):
                line.clear_visible_range()

    def clear_all(self) -> None:
        self._cancel_line()
        self.clear()
        self._meets.clear()
        # clear() destroyed them; keeping the wrappers would mean touching
        # freed objects on the next sweep, or on the next move of a drag.
        self._retired_meets.clear()
        self._drag_items.clear()
        self._snap_indicator = None
        self.commit_undo()
