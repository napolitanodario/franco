"""Base class for the area-selection methods.

To add a new method: copy any file of this folder, change `label`/`order`, implement
build_panel() and prepare(). That's all.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from app import config
from app.geo import circle_around, points_bounds, square_around


@dataclass
class BuildRequest:
    """What prepare() returns. `run` is executed in a worker thread, so it must not touch Tk:
    parse every widget value in prepare() and capture the plain values in the closure."""
    run: Callable          # (GraphBuilder, network_type) -> nx.MultiDiGraph
    description: str       # shown in the status bar
    area_km2: float | None = None   # used for the "area too large" confirmation


class SelectionMode(ABC):
    label = "Mode"      # text in the method dropdown
    order = 100         # position in the dropdown
    drag_enabled = False   # True -> press-and-drag on the map calls on_drag_start/on_drag/on_drag_end

    def __init__(self, ctx):
        self.ctx = ctx
        self._overlays = []

    # ---- to implement -------------------------------------------------------
    @abstractmethod
    def build_panel(self, parent):
        """Create and return the Frame with this method's inputs (use app.widgets helpers)."""

    @abstractmethod
    def prepare(self) -> BuildRequest:
        """Read + validate the inputs (raise InputError) and return a BuildRequest."""

    # ---- optional hooks -----------------------------------------------------
    def activate(self):
        """The method was selected."""

    def deactivate(self):
        """The method was left: remove its drawings."""
        self.clear_overlays()

    def on_map_click(self, coords):
        """coords = (lat, lon) of a left click on the map."""

    def on_drag_start(self, coords):
        """(drag_enabled only) the mouse button was pressed at coords and moved."""

    def on_drag(self, coords):
        """(drag_enabled only) the mouse is being dragged, now at coords. Called ~25 times/s."""

    def on_drag_end(self, coords):
        """(drag_enabled only) the button was released at coords."""
        self.on_drag(coords)

    # ---- drawing helpers (everything drawn here is removed by clear_overlays) ----
    def add_marker(self, lat, lon, text=""):
        self._overlays.append(self.ctx.map.set_marker(lat, lon, text=text))

    def add_polygon(self, points, color=None, width=3):
        self._overlays.append(self.ctx.map.set_polygon(
            points, outline_color=color or config.COLOR_SELECTION, border_width=width))

    def add_path(self, points):
        self._overlays.append(self.ctx.map.set_path(points, color=config.COLOR_SELECTION, width=3))

    def clear_overlays(self):
        # detach first: deleting a marker runs canvas.update(), which may re-enter drawing code
        old, self._overlays = self._overlays, []
        for o in old:
            try:
                o.delete()
            except Exception:  # noqa: BLE001
                pass

    def show_radius(self, lat, lon, dist, dist_type, fit=False):
        """Marker + the range circle; with dist_type 'bbox' also the square that is really downloaded."""
        self.clear_overlays()
        self.add_marker(lat, lon)
        circle = circle_around(lat, lon, dist)
        if dist_type == "bbox":
            shape = square_around(lat, lon, dist)
            self.add_polygon(circle, color=config.COLOR_RANGE, width=2)
            self.add_polygon(shape)
        else:
            shape = circle
            self.add_polygon(circle)
        if fit:
            self.ctx.fit_bounds(*points_bounds(shape))
