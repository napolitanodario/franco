from tkinter import ttk

from app.errors import InputError
from app.geo import bbox_area_km2, bbox_corners
from app.registry import selections
from app.selection.base import BuildRequest, SelectionMode
from app.widgets import button_row, labeled_entry, note, to_float


@selections.register
class BBoxSelection(SelectionMode):
    label = "Bounding box"
    order = 40
    drag_enabled = True

    def build_panel(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        note(f, "Press on a corner and drag to draw the rectangle (hold Shift and drag to move the map). "
                "You can also click two opposite corners, or type the values.")
        self.left = labeled_entry(f, "Left (lon min)")
        self.bottom = labeled_entry(f, "Bottom (lat min)")
        self.right = labeled_entry(f, "Right (lon max)")
        self.top = labeled_entry(f, "Top (lat max)")
        button_row(f, ("Preview", self.preview), ("Clear", self.clear))
        self._corner = None
        return f

    def deactivate(self):
        self._corner = None
        super().deactivate()

    def on_map_click(self, coords):
        lat, lon = coords
        if self._corner is None:                       # first corner
            self._corner = coords
            self.clear_overlays()
            self.add_marker(lat, lon, "corner 1")
            return
        c0, self._corner = self._corner, None          # second corner
        self._set_corners(c0, coords)
        self.preview(quiet=True)

    def _set_corners(self, c0, c1):
        for var, val in ((self.left, min(c0[1], c1[1])), (self.right, max(c0[1], c1[1])),
                         (self.bottom, min(c0[0], c1[0])), (self.top, max(c0[0], c1[0]))):
            var.set(f"{val:.6f}")

    def on_drag_start(self, coords):
        self._corner = None
        self._anchor = coords
        self.clear_overlays()

    def on_drag(self, coords):
        self._set_corners(self._anchor, coords)
        self.preview(quiet=True)

    def clear(self):
        self._corner = None
        for var in (self.left, self.bottom, self.right, self.top):
            var.set("")
        self.clear_overlays()

    def _read(self):
        l = to_float(self.left, "Left", -180, 180)
        b = to_float(self.bottom, "Bottom", -90, 90)
        r = to_float(self.right, "Right", -180, 180)
        t = to_float(self.top, "Top", -90, 90)
        if not (l < r and b < t):
            raise InputError("Need left < right and bottom < top")
        return l, b, r, t

    def prepare(self):
        box = self._read()
        return BuildRequest(lambda bld, nt: bld.build_from_bbox(box, nt),
                            "bbox " + ", ".join(f"{v:.4f}" for v in box), bbox_area_km2(*box))

    def preview(self, quiet=False):
        try:
            box = self._read()
        except InputError as e:
            if not quiet:
                self.ctx.warn(str(e))
            return
        self.clear_overlays()
        self.add_polygon(bbox_corners(*box))
