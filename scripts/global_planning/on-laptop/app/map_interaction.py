"""DragLayer: lets a selection mode draw shapes by pressing and dragging on the map.

TkinterMapView pans the map with a left-button drag. This layer takes over the three left-button
bindings of the map canvas:
  * no target set            -> everything is forwarded to the map (normal panning / clicks)
  * target set (drag mode)   -> plain left drag draws; a click without moving is forwarded to
                                target.on_map_click(); Shift + drag still pans the map.

A target is any object with on_map_click(coords), on_drag_start(coords), on_drag(coords),
on_drag_end(coords); coords are (lat, lon).
"""
import math
import time

SHIFT = 0x0001
THRESHOLD_PX = 5        # movement below this is a click, not a drag
MIN_INTERVAL_S = 0.04   # throttle for on_drag (redrawing overlays is expensive)


class DragLayer:
    def __init__(self, map_widget):
        self.map = map_widget
        self.canvas = map_widget.canvas
        self.target = None
        self._mode = None            # "draw" | "pan" | None
        self._dragging = False
        self._last_call = 0.0
        self._in_call = False        # True while a target callback runs (it may pump Tk events)
        self._origin_px = (0, 0)
        self._origin = (0.0, 0.0)
        # original handlers of the map, used for panning
        self._pan_press = map_widget.mouse_click
        self._pan_move = map_widget.mouse_move
        self._pan_release = map_widget.mouse_release
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._release)

    def set_target(self, target):
        self.target = target
        self.canvas.configure(cursor="crosshair" if target else "")

    def _coords(self, event):
        return self.map.convert_canvas_coords_to_decimal_coords(event.x, event.y)

    def _press(self, event):
        if self.target and not event.state & SHIFT:
            self._mode, self._dragging = "draw", False
            self._origin_px = (event.x, event.y)
            self._origin = self._coords(event)
        else:
            self._mode = "pan"
            self._pan_press(event)

    def _move(self, event):
        if self._mode == "pan":
            return self._pan_move(event)
        if self._mode != "draw" or not self.target:
            return
        if not self._dragging:
            if math.hypot(event.x - self._origin_px[0], event.y - self._origin_px[1]) < THRESHOLD_PX:
                return
            self._dragging = True
            self.target.on_drag_start(self._origin)
        now = time.monotonic()
        if not self._in_call and now - self._last_call >= MIN_INTERVAL_S:
            self._last_call = now
            self._call(self.target.on_drag, self._coords(event))

    def _call(self, fn, *args):
        self._in_call = True
        try:
            fn(*args)
        finally:
            self._in_call = False

    def _release(self, event):
        if self._in_call:                      # arrived in the middle of a redraw: handle it right after
            self.canvas.after(20, lambda: self._release(event))
            return
        mode, self._mode = self._mode, None
        if mode == "pan":
            return self._pan_release(event)
        if mode != "draw" or not self.target:
            return
        if self._dragging:
            self._dragging = False
            self._call(self.target.on_drag_end, self._coords(event))
        else:
            self._call(self.target.on_map_click, self._origin)
