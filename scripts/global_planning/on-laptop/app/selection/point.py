from tkinter import ttk

from app import config
from app.errors import InputError
from app.geo import distance_m, radius_area_km2
from app.registry import selections
from app.selection.base import BuildRequest, SelectionMode
from app.widgets import button_row, labeled_combo, labeled_entry, note, to_float


@selections.register
class PointSelection(SelectionMode):
    label = "Coordinates + range"
    order = 30
    drag_enabled = True

    def build_panel(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        note(f, "Click the map to set the centre, or press and drag to draw the range as a circle "
                "(hold Shift and drag to move the map). You can also type the values.")
        self.lat = labeled_entry(f, "Latitude")
        self.lon = labeled_entry(f, "Longitude")
        self.dist = labeled_entry(f, "Range (m)", "1000")
        self.dist_type = labeled_combo(f, "Range type", config.DIST_TYPES)
        button_row(f, ("Preview", self.preview))
        return f

    def on_map_click(self, coords):
        self.lat.set(f"{coords[0]:.6f}")
        self.lon.set(f"{coords[1]:.6f}")
        self.preview(quiet=True)

    def on_drag_start(self, coords):
        self._center = coords
        self.lat.set(f"{coords[0]:.6f}")
        self.lon.set(f"{coords[1]:.6f}")

    def on_drag(self, coords):
        radius = max(1.0, distance_m(self._center, coords))
        self.dist.set(f"{radius:.0f}")
        self.show_radius(*self._center, radius, self.dist_type.get())

    def _read(self):
        return (to_float(self.lat, "Latitude", -90, 90), to_float(self.lon, "Longitude", -180, 180),
                to_float(self.dist, "Range", positive=True), self.dist_type.get())

    def prepare(self):
        lat, lon, dist, dt = self._read()
        return BuildRequest(lambda bld, nt: bld.build_from_point((lat, lon), dist, nt, dt),
                            f"point {lat:.5f}, {lon:.5f} (+{dist:g} m)", radius_area_km2(dist))

    def preview(self, quiet=False):
        try:
            lat, lon, dist, dt = self._read()
        except InputError as e:
            if not quiet:
                self.ctx.warn(str(e))
            return
        self.show_radius(lat, lon, dist, dt)
