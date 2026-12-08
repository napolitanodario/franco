from tkinter import ttk

from app.errors import InputError
from app.geo import geometry_rings
from app.registry import selections
from app.selection.base import BuildRequest, SelectionMode
from app.widgets import button_row, labeled_entry, note


@selections.register
class PlaceSelection(SelectionMode):
    label = "Place name"
    order = 10

    def build_panel(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        self.query = labeled_entry(f, "Place", "Varese, Lombardy, Italy")
        note(f, "Any name Nominatim understands. Separate several places with ';' "
                "to merge them into one area.")
        button_row(f, ("Preview boundary", self.preview))
        return f

    def _places(self):
        places = [p.strip() for p in self.query.get().split(";") if p.strip()]
        if not places:
            raise InputError("Type the name of a place")
        return places

    def prepare(self):
        places = self._places()
        return BuildRequest(lambda bld, nt: bld.build_from_place(places, nt), "place: " + "; ".join(places))

    def preview(self):
        try:
            places = self._places()
        except InputError as e:
            return self.ctx.warn(str(e))

        def work():
            import osmnx as ox
            return ox.geocode_to_gdf(places)

        def done(gdf):
            self.clear_overlays()
            for geom in gdf.geometry:
                for ring in geometry_rings(geom):
                    self.add_polygon(ring)
            self.ctx.fit_bounds(*gdf.total_bounds)
            self.ctx.set_status("Boundary found")

        self.ctx.run_async(work, done, busy="Looking up place...")
