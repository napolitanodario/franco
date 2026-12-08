from tkinter import ttk

from app import config
from app.errors import InputError
from app.geo import radius_area_km2
from app.registry import selections
from app.selection.base import BuildRequest, SelectionMode
from app.widgets import button_row, labeled_combo, labeled_entry, note, to_float


@selections.register
class AddressSelection(SelectionMode):
    label = "Address + range"
    order = 20

    def build_panel(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        self.address = labeled_entry(f, "Address", "Piazza del Duomo, Milano, Italy")
        self.dist = labeled_entry(f, "Range (m)", "1000")
        self.dist_type = labeled_combo(f, "Range type", config.DIST_TYPES)
        note(f, "bbox: square of side 2 x range. network: distance along the streets.")
        button_row(f, ("Preview", self.preview))
        return f

    def _read(self):
        address = self.address.get().strip()
        if not address:
            raise InputError("Type an address")
        return address, to_float(self.dist, "Range", positive=True), self.dist_type.get()

    def prepare(self):
        address, dist, dt = self._read()
        return BuildRequest(lambda bld, nt: bld.build_from_address(address, dist, nt, dt),
                            f"address: {address} (+{dist:g} m)", radius_area_km2(dist))

    def preview(self):
        try:
            address, dist, dt = self._read()
        except InputError as e:
            return self.ctx.warn(str(e))

        def work():
            import osmnx as ox
            return ox.geocode(address)          # (lat, lon)

        def done(point):
            self.show_radius(point[0], point[1], dist, dt, fit=True)
            self.ctx.set_status(f"Address found at {point[0]:.5f}, {point[1]:.5f}")

        self.ctx.run_async(work, done, busy="Looking up address...")
