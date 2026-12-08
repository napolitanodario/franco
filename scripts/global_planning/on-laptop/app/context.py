"""AppContext: shared state and services handed to every selection mode and feature.

Features/modes only talk to the context (map, graph, options, events, async runner),
never to each other or to the main window.

Events (ctx.events.subscribe(name, fn)):
    "graph_loaded"(graph)   a new graph is available (built or loaded from file)
    "graph_edited"()        the current graph was modified in place (e.g. an edge cost)
    "graph_saved"(paths)    the current graph was written to disk
    "busy"(bool)            a background task started / finished
"""
from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from collections import defaultdict
from tkinter import messagebox

from app import config
from app.console import bridge_osmnx_logging
from app.geo import graph_bounds, points_bounds

log = logging.getLogger("app")


class EventBus:
    def __init__(self):
        self._subs = defaultdict(list)

    def subscribe(self, event, fn):
        self._subs[event].append(fn)

    def publish(self, event, *args):
        for fn in list(self._subs[event]):
            fn(*args)


class AppContext:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.map = None                      # TkinterMapView, set by the main window
        self.events = EventBus()
        self.graph = None
        self.graph_source = ""
        self.graph_files = []                # file(s) the graph was loaded from / last saved to
        self.graph_dirty = False             # True when edited and not saved yet
        self.status_var = tk.StringVar(value="Starting...")
        # Options shared by every selection mode
        self.network_type = tk.StringVar(value=config.DEFAULT_NETWORK_TYPE)
        self.simplify = tk.BooleanVar(value=True)
        self.retain_all = tk.BooleanVar(value=False)
        self._builder = None
        self._builder_lock = threading.Lock()

    # ---------------------------------------------------------------- backend
    def get_builder(self):
        """Lazily create the backend GraphBuilder (checks the mirrors: slow). Call from a worker thread."""
        with self._builder_lock:
            if self._builder is None:
                log.info("Loading OSMnx and checking the Overpass mirrors in %s ...", config.MIRRORS_FILE.name)
                from backend.GraphBuilder import GraphBuilder   # lazy: osmnx import is slow
                bridge_osmnx_logging()
                self._builder = GraphBuilder(
                    network_type=self.network_type.get(), mirrors_file=config.MIRRORS_FILE)
            return self._builder

    # ------------------------------------------------------------------ tasks
    def run_async(self, work, on_done, on_error=None, busy: str | None = None):
        """Run work() in a thread; on_done(result)/on_error(exc) run in the Tk thread."""
        q: queue.Queue = queue.Queue()

        def target():
            try:
                q.put((True, work()))
            except Exception as exc:  # noqa: BLE001 - forwarded to the UI
                q.put((False, exc))

        if busy:
            self.set_status(busy)
            self.events.publish("busy", True)
        threading.Thread(target=target, daemon=True).start()

        def poll():
            try:
                ok, value = q.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            if busy:
                self.events.publish("busy", False)
            if ok:
                on_done(value)
            else:
                (on_error or self.show_error)(value)

        poll()

    # --------------------------------------------------------------------- UI
    def set_status(self, msg: str):
        self.status_var.set(msg)

    def show_error(self, exc):
        log.error("%s", exc)
        self.set_status(f"Error: {exc}")
        messagebox.showerror("Error", str(exc))

    def warn(self, msg: str):
        messagebox.showwarning("Invalid input", msg)

    def fit_points(self, points):
        """Zoom the map to contain the (lat, lon) points."""
        self.fit_bounds(*points_bounds(points))

    def fit_bounds(self, left, bottom, right, top):
        pad_x, pad_y = (right - left) * 0.05 + 1e-4, (top - bottom) * 0.05 + 1e-4
        try:
            self.map.fit_bounding_box((top + pad_y, left - pad_x), (bottom - pad_y, right + pad_x))
        except Exception:  # noqa: BLE001 - degenerate boxes are not worth a crash
            self.map.set_position((top + bottom) / 2, (left + right) / 2)

    # ------------------------------------------------------------------ graph
    def set_graph(self, graph, source: str = "", files=None):
        self.graph, self.graph_source = graph, source
        self.graph_files, self.graph_dirty = list(files or []), False
        log.info("Graph ready (%s): %d nodes, %d edges", source, graph.number_of_nodes(), graph.number_of_edges())
        self.set_status(f"Graph ready: {graph.number_of_nodes()} nodes, "
                        f"{graph.number_of_edges()} edges ({source})")
        self.events.publish("graph_loaded", graph)
        self.fit_bounds(*graph_bounds(graph))
