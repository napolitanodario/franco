from pathlib import Path
from tkinter import filedialog, ttk
import tkinter as tk

from app import config, graph_io
from app.geo import bbox_corners, graph_bounds
from app.registry import features
from app.features.base import Feature
from app.widgets import labeled_combo, note


@features.register
class GraphInfo(Feature):
    label = "Graph"
    order = 10

    def build_panel(self, parent):
        f = ttk.Frame(parent, padding=10)
        f.columnconfigure(1, weight=1)
        self._overlays = []
        self.summary = tk.StringVar(value="No graph yet.\nBuild one from the 'Area' tab or load a file.")
        ttk.Label(f, textvariable=self.summary, justify="left").grid(columnspan=2, sticky="w", pady=(0, 8))
        row = ttk.Frame(f)
        row.grid(columnspan=2, sticky="w")
        ttk.Button(row, text="Show on map", command=self.show_on_map).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Hide", command=self.hide).pack(side="left")
        ttk.Separator(f).grid(columnspan=2, sticky="ew", pady=12)
        self.fmt = labeled_combo(f, "Save as", config.SAVE_FORMATS)
        note(f, "'xml' needs 'Simplify graph' turned off before building.")
        row = ttk.Frame(f)
        row.grid(columnspan=2, sticky="w")
        ttk.Button(row, text="Save...", command=self.save).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Load file...", command=self.load).pack(side="left")
        return f

    def on_graph_loaded(self, graph):
        self.hide()
        l, b, r, t = graph_bounds(graph)
        self.summary.set(f"{graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges\n"
                         f"source: {self.ctx.graph_source}\n"
                         f"bbox: {l:.4f}, {b:.4f}, {r:.4f}, {t:.4f}")

    # ---- map drawing
    def hide(self):
        for o in self._overlays:
            try:
                o.delete()
            except Exception:  # noqa: BLE001
                pass
        self._overlays.clear()

    def show_on_map(self):
        g = self.ctx.graph
        if g is None:
            return
        self.hide()
        m = self.ctx.map
        self._overlays.append(m.set_polygon(bbox_corners(*graph_bounds(g)),
                                            outline_color=config.COLOR_GRAPH, border_width=2))
        pairs = {frozenset(e) for e in g.edges() if e[0] != e[1]}
        if len(pairs) > config.MAX_DRAWN_EDGES:
            self.ctx.set_status(f"Too many edges to draw ({len(pairs)}); showing the bounding box only")
            return
        for pair in pairs:
            u, v = tuple(pair)
            self._overlays.append(m.set_path([(g.nodes[u]["y"], g.nodes[u]["x"]),
                                              (g.nodes[v]["y"], g.nodes[v]["x"])],
                                             color=config.COLOR_GRAPH, width=2))

    # ---- files
    def save(self):
        if self.ctx.graph is None:
            return self.ctx.warn("Nothing to save: build or load a graph first")
        fmt = self.fmt.get()
        config.DATA_DIR.mkdir(exist_ok=True)
        chosen = filedialog.asksaveasfilename(title="Save graph", initialdir=config.DATA_DIR,
                                              initialfile="area")
        if not chosen:
            return
        base = Path(chosen)
        if base.suffix.lower().lstrip(".") in config.SAVE_FORMATS:
            base = base.with_suffix("")
        graph_io.save_graph(self.ctx, fmt, base)

    def load(self):
        chosen = filedialog.askopenfilename(
            title="Load graph", initialdir=config.DATA_DIR if config.DATA_DIR.exists() else None,
            filetypes=[("Graph files", "*.graphml *.gpkg *.parquet *.xml *.osm"), ("All files", "*.*")])
        if not chosen:
            return
        self.ctx.run_async(lambda: self.ctx.get_builder().load_graph(chosen),
                           lambda g: self.ctx.set_graph(g, Path(chosen).name, files=[Path(chosen)]),
                           busy="Loading graph...")
