"""Edit the cost of an edge (a connection between two nodes) and write the graph back to its file.

Pick an edge by clicking on it on the map, or by typing its two node ids. The cost shown/edited is the
edge attribute chosen in "Cost attribute" (config.COST_ATTRIBUTES). The original value of every edited
edge is remembered until the graph is saved, so changes can be reverted.
"""
from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk

from app import config, graph_io
from app.edge_index import EdgeIndex, edge_latlon
from app.errors import InputError
from app.features.base import Feature
from app.geo import meters_per_pixel
from app.registry import features
from app.widgets import to_float

log = logging.getLogger("app")


def _fmt(value) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(value)


@features.register
class EditCosts(Feature):
    label = "Edit costs"
    order = 15

    # ------------------------------------------------------------------ panel
    def build_panel(self, parent):
        self._index = None
        self._orig = {}          # (attr, u, v, k) -> value before the first edit (since last load/save)
        self._sel = None         # (u, v, k)
        self._path = None        # green highlight of the selected edge (one path + one marker, reused)
        self._marker = None
        self._picking = False    # guards against re-entrant map clicks
        self._action_buttons = []

        f = ttk.Frame(parent, padding=10)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Click an edge on the map (tip: Graph > Show on map) or type its nodes.",
                  foreground="gray", wraplength=360, justify="left").grid(columnspan=2, sticky="w", pady=(0, 6))

        self.u, self.v, self.k = tk.StringVar(), tk.StringVar(), tk.StringVar(value="0")
        ids = ttk.Frame(f)
        ids.grid(columnspan=2, sticky="ew")
        for text, var, width in (("From", self.u, 12), ("To", self.v, 12), ("Key", self.k, 4)):
            ttk.Label(ids, text=text).pack(side="left")
            ttk.Entry(ids, textvariable=var, width=width).pack(side="left", padx=(2, 8))
        ttk.Button(ids, text="Find", command=self.find_by_nodes).pack(side="left")

        ttk.Label(f, text="Cost attribute").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.attr = tk.StringVar(value=config.DEFAULT_COST_ATTRIBUTE)
        self.attr_box = ttk.Combobox(f, textvariable=self.attr, state="readonly",
                                     values=[config.DEFAULT_COST_ATTRIBUTE])
        self.attr_box.grid(row=3, column=1, sticky="ew", pady=(8, 0))
        self.attr_box.bind("<<ComboboxSelected>>", lambda _e: self._show_selection())

        self.info = tk.StringVar(value="No edge selected.")
        ttk.Label(f, textvariable=self.info, justify="left", wraplength=360).grid(
            columnspan=2, sticky="w", pady=8)

        ttk.Label(f, text="New cost").grid(row=5, column=0, sticky="w")
        self.new_cost = tk.StringVar()
        entry = ttk.Entry(f, textvariable=self.new_cost)
        entry.grid(row=5, column=1, sticky="ew")
        entry.bind("<Return>", lambda _e: self.apply())
        self.both = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Also change the opposite direction (if it exists)",
                        variable=self.both).grid(columnspan=2, sticky="w", pady=4)
        row = ttk.Frame(f)
        row.grid(columnspan=2, sticky="w")
        self._button(row, "Apply", self.apply)
        self._button(row, "Revert edge", self.revert_edge)

        ttk.Label(f, text="Modified edges (click to select)").grid(columnspan=2, sticky="w", pady=(10, 2))
        box = ttk.Frame(f)
        box.grid(columnspan=2, sticky="nsew")
        f.rowconfigure(box.grid_info()["row"], weight=1)
        cols = ("edge", "attr", "original", "new")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", height=5, selectmode="browse")
        for c, w in zip(cols, (150, 70, 70, 70)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w, anchor="w")
        bar = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        self.file_info = tk.StringVar()
        ttk.Label(f, textvariable=self.file_info, justify="left", wraplength=360).grid(
            columnspan=2, sticky="w", pady=(8, 2))
        row = ttk.Frame(f)
        row.grid(columnspan=2, sticky="w")
        self._button(row, "Overwrite file", lambda: graph_io.overwrite_source(self.ctx))
        self._button(row, "Save as...", lambda: graph_io.save_as(self.ctx))
        self._button(row, "Revert all", self.revert_all)

        self.ctx.events.subscribe("graph_saved", self._on_saved)
        self.ctx.events.subscribe("busy", self._on_busy)
        self._update_file_info()
        return f

    def _button(self, parent, text, cmd):
        b = ttk.Button(parent, text=text, command=cmd)
        b.pack(side="left", padx=(0, 6))
        self._action_buttons.append(b)

    # ------------------------------------------------------------------ events
    def on_graph_loaded(self, graph):
        self._clear_highlight()
        self._index, self._sel = None, None
        self._orig.clear()
        self.tree.delete(*self.tree.get_children())
        present = [a for a in config.COST_ATTRIBUTES if any(a in d for *_, d in graph.edges(data=True))]
        self.attr_box.configure(values=present or [config.DEFAULT_COST_ATTRIBUTE])
        self.attr.set(config.DEFAULT_COST_ATTRIBUTE if config.DEFAULT_COST_ATTRIBUTE in present
                      else (present[0] if present else config.DEFAULT_COST_ATTRIBUTE))
        self.info.set("No edge selected.")
        self._update_file_info()

    def _on_saved(self, _paths):
        self._orig.clear()                       # what is on disk is the new reference
        self.tree.delete(*self.tree.get_children())
        self._update_file_info()
        self._show_selection()

    def _on_busy(self, busy):
        for b in self._action_buttons:
            b.state(["disabled"] if busy else ["!disabled"])

    # --------------------------------------------------------------- selecting
    def on_map_click(self, coords):
        graph = self.ctx.graph
        if graph is None:
            return self.ctx.set_status("No graph loaded")
        if self._picking:
            return
        self._picking = True
        try:
            if self._index is None:
                self._index = EdgeIndex(graph)
            lat, lon = coords
            tolerance = config.EDGE_PICK_TOLERANCE_PX * meters_per_pixel(lat, self.ctx.map.zoom)
            edge = self._index.nearest(lat, lon, tolerance)
            if edge is None:
                return self.ctx.set_status("No edge near the click: zoom in or click closer to a street")
            self.select_edge(edge)
        finally:
            self._picking = False

    def find_by_nodes(self):
        graph = self.ctx.graph
        if graph is None:
            return self.ctx.warn("No graph loaded")
        try:
            u, v = int(self.u.get()), int(self.v.get())
        except ValueError:
            return self.ctx.warn("From and To must be node ids (integers)")
        if not graph.has_edge(u, v):
            return self.ctx.warn(f"There is no edge {u} -> {v}")
        try:
            k = int(self.k.get())
        except ValueError:
            k = min(graph[u][v])
        if not graph.has_edge(u, v, k):
            return self.ctx.warn(f"There is no edge {u} -> {v} with key {k}. Keys: {sorted(graph[u][v])}")
        self.select_edge((u, v, k))
        pts = edge_latlon(graph, u, v, k)
        self.ctx.map.set_position(*pts[len(pts) // 2])

    def select_edge(self, edge):
        self._sel = edge
        self.u.set(str(edge[0]))
        self.v.set(str(edge[1]))
        self.k.set(str(edge[2]))
        self._show_selection()

    def _on_tree_select(self, _event):
        sel = self.tree.selection()
        if sel:
            attr, u, v, k = sel[0].split("|")
            self.attr.set(attr)
            self.select_edge((int(u), int(v), int(k)))

    def _reverse(self, edge):
        """The opposite-direction edge that best matches (same length), or None."""
        g, (u, v, k) = self.ctx.graph, edge
        if u == v or not g.has_edge(v, u):
            return None
        length = g.edges[u, v, k].get("length", 0) or 0
        rk = min(g[v][u], key=lambda kk: abs((g[v][u][kk].get("length", 0) or 0) - length))
        return (v, u, rk)

    def _show_selection(self):
        if self._sel is None or self.ctx.graph is None:
            self._clear_highlight()
            return
        g, (u, v, k), attr = self.ctx.graph, self._sel, self.attr.get()
        data = g.edges[u, v, k]
        current = data.get(attr)
        original = self._orig.get((attr, u, v, k), current)
        reverse = self._reverse(self._sel)
        lines = [f"Edge {u} -> {v}  (key {k})"]
        if data.get("name"):
            lines.append(f"Street: {data['name'] if isinstance(data['name'], str) else ', '.join(data['name'])}")
        lines.append(f"Current {attr}: {_fmt(current)}" + (f"   (previous: {_fmt(original)})"
                                                           if (attr, u, v, k) in self._orig else ""))
        lines.append(f"Opposite direction {v} -> {u}: " + (
            f"yes, {attr} = {_fmt(g.edges[reverse].get(attr))}" if reverse else "no"))
        self.info.set("\n".join(lines))
        self.new_cost.set(_fmt(current) if current is not None else "")
        self._draw_highlight(edge_latlon(g, u, v, k), _fmt(current))

    def _draw_highlight(self, pts, text):
        """Show the selected edge. The same path/marker objects are moved to the new edge instead of
        being deleted and recreated, so there is never a second highlighted edge on the map."""
        m = self.ctx.map
        mid = pts[len(pts) // 2]
        if self._path is None or self._marker is None:
            self._clear_highlight()
            self._path = m.set_path(pts, color=config.COLOR_EDIT, width=6)
            self._marker = m.set_marker(mid[0], mid[1], text=text)
        else:
            self._path.set_position_list(pts)
            self._marker.text = text
            self._marker.set_position(mid[0], mid[1])

    def _clear_highlight(self):
        # detach first: deleting a marker runs canvas.update(), which may process other clicks
        path, marker, self._path, self._marker = self._path, self._marker, None, None
        for obj in (path, marker):
            if obj is not None:
                try:
                    obj.delete()
                except Exception:  # noqa: BLE001
                    pass

    # ----------------------------------------------------------------- editing
    def apply(self):
        if self._sel is None or self.ctx.graph is None:
            return self.ctx.warn("Select an edge first")
        attr = self.attr.get()
        try:
            value = to_float(self.new_cost, "New cost", lo=0)
        except InputError as e:
            return self.ctx.warn(str(e))
        targets = [self._sel]
        reverse = self._reverse(self._sel) if self.both.get() else None
        if reverse:
            targets.append(reverse)
        for u, v, k in targets:
            old = self.ctx.graph.edges[u, v, k].get(attr)
            self._set_cost(attr, u, v, k, value)
            log.info("Edge %s -> %s (key %s): %s %s -> %s", u, v, k, attr, _fmt(old), _fmt(value))
        self._after_change()

    def _set_cost(self, attr, u, v, k, value):
        data = self.ctx.graph.edges[u, v, k]
        key = (attr, u, v, k)
        self._orig.setdefault(key, data.get(attr))
        data[attr] = value
        iid = "|".join(map(str, key))
        if self._orig[key] == value:                 # back to the original value
            del self._orig[key]
            if self.tree.exists(iid):
                self.tree.delete(iid)
            return
        row = (f"{u} -> {v} [{k}]", attr, _fmt(self._orig[key]), _fmt(value))
        if self.tree.exists(iid):
            self.tree.item(iid, values=row)
        else:
            self.tree.insert("", "end", iid=iid, values=row)

    def _restore(self, key):
        attr, u, v, k = key
        old = self._orig.pop(key)
        data = self.ctx.graph.edges[u, v, k]
        if old is None:
            data.pop(attr, None)
        else:
            data[attr] = old
        iid = "|".join(map(str, key))
        if self.tree.exists(iid):
            self.tree.delete(iid)

    def revert_edge(self):
        if self._sel is None:
            return
        attr = self.attr.get()
        targets = [self._sel] + ([self._reverse(self._sel)] if self.both.get() and self._reverse(self._sel) else [])
        for u, v, k in targets:
            if (attr, u, v, k) in self._orig:
                self._restore((attr, u, v, k))
                log.info("Edge %s -> %s (key %s): %s reverted", u, v, k, attr)
        self._after_change()

    def revert_all(self):
        for key in list(self._orig):
            self._restore(key)
        log.info("All cost changes reverted")
        self._after_change()

    def _after_change(self):
        self.ctx.graph_dirty = bool(self._orig)
        self.ctx.events.publish("graph_edited")
        self._update_file_info()
        self._show_selection()

    def _update_file_info(self):
        files = ", ".join(p.name for p in self.ctx.graph_files) or "none yet (use 'Save as...')"
        state = "UNSAVED CHANGES" if self.ctx.graph_dirty else "no unsaved changes"
        self.file_info.set(f"File: {files}\nStatus: {state} ({len(self._orig)} modified)")
