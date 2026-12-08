import tkinter as tk
from tkinter import ttk

from app.errors import InputError
from app.geo import bbox_area_km2, points_bounds
from app.registry import selections
from app.selection.base import BuildRequest, SelectionMode
from app.widgets import button_row, note


@selections.register
class PolygonSelection(SelectionMode):
    label = "Polygon"
    order = 50

    def build_panel(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        self.vertices = []                  # [(lat, lon)]
        self.count = tk.StringVar(value="0 vertices")
        note(f, "Click on the map to add vertices (at least 3, edges must not cross).")
        ttk.Label(f, textvariable=self.count).grid(row=f.grid_size()[1], column=0, columnspan=2, sticky="w")
        button_row(f, ("Undo last", self.undo), ("Clear", self.clear))
        return f

    def deactivate(self):
        self.vertices.clear()
        self.count.set("0 vertices")
        super().deactivate()

    def on_map_click(self, coords):
        self.vertices.append(coords)
        self._redraw()

    def undo(self):
        if self.vertices:
            self.vertices.pop()
            self._redraw()

    def clear(self):
        self.vertices.clear()
        self._redraw()

    def _redraw(self):
        self.clear_overlays()
        pts = self.vertices
        for i, (lat, lon) in enumerate(pts, 1):
            self.add_marker(lat, lon, str(i))
        if len(pts) >= 3:
            self.add_polygon(pts)
        elif len(pts) == 2:
            self.add_path(pts)
        self.count.set(f"{len(pts)} vertices")

    def prepare(self):
        if len(self.vertices) < 3:
            raise InputError("Click at least 3 points on the map")
        coords = [(lon, lat) for lat, lon in self.vertices]      # shapely wants (lon, lat)
        area = bbox_area_km2(*points_bounds(self.vertices))      # upper bound of the real area

        def run(bld, nt):
            from shapely.geometry import Polygon                 # lazy import, thread-safe
            return bld.build_from_polygon(Polygon(coords), nt)

        return BuildRequest(run, f"polygon ({len(coords)} vertices)", area)
