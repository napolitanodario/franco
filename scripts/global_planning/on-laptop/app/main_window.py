import logging
import queue
import tkinter as tk
from tkinter import messagebox, ttk

import tkintermapview

import app.features    # noqa: F401  (auto-registers every feature)
import app.selection   # noqa: F401  (auto-registers every selection method)
from app import config
from app.console import ConsolePanel, setup_logging
from app.context import AppContext
from app.errors import InputError
from app.map_interaction import DragLayer
from app.registry import features, selections

log = logging.getLogger("app")


class MainWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.log_queue = queue.Queue()
        setup_logging(self.log_queue)       # console must exist before anything logs
        self.ctx = AppContext(root)
        root.title(config.APP_TITLE)
        root.geometry(config.WINDOW_SIZE)

        self._build_statusbar()
        paned = ttk.PanedWindow(root, orient="horizontal")
        paned.pack(fill="both", expand=True)
        side = ttk.Frame(paned, width=config.SIDEBAR_WIDTH)
        side.pack_propagate(False)
        map_frame = ttk.Frame(paned)
        paned.add(side, weight=0)
        paned.add(map_frame, weight=1)

        # to work, it needs an internet connection
        self._build_map(map_frame)
        self._build_sidebar(side)

        self.ctx.events.subscribe("busy", self._on_busy)
        for feat in self.features:
            self.ctx.events.subscribe("graph_loaded", feat.on_graph_loaded)

        log.info("Application started")
        # check the Overpass mirrors in the background so the first build starts fast
        self.ctx.run_async(self.ctx.get_builder, self._on_backend_ready, self._on_backend_error)

    # ------------------------------------------------------------------ layout
    def _build_statusbar(self):
        bar = ttk.Frame(self.root)
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, textvariable=self.ctx.status_var, anchor="w").pack(side="left", fill="x", expand=True, padx=6)
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=120)
        self.progress.pack(side="right", padx=6, pady=2)

    def _build_map(self, parent):
        bar = ttk.Frame(parent, padding=4)
        bar.pack(fill="x")
        self.goto = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.goto)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _e: self._goto())
        ttk.Button(bar, text="Go to", command=self._goto).pack(side="left", padx=4)
        self.tiles = tk.StringVar(value=next(iter(config.TILE_SERVERS)))
        combo = ttk.Combobox(bar, textvariable=self.tiles, values=list(config.TILE_SERVERS),
                             state="readonly", width=16)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", self._change_tiles)

        self.map = tkintermapview.TkinterMapView(parent, corner_radius=0)
        self.map.pack(fill="both", expand=True)
        self.map.set_position(*config.START_POSITION)
        self.map.set_zoom(config.START_ZOOM)
        self.map.add_left_click_map_command(self._on_map_click)
        self.drag = DragLayer(self.map)      # press-and-drag drawing for modes with drag_enabled
        self.ctx.map = self.map

    def _build_sidebar(self, parent):
        split = ttk.PanedWindow(parent, orient="vertical")
        split.pack(fill="both", expand=True)
        top = ttk.Frame(split)
        self.notebook = ttk.Notebook(top)
        self.notebook.pack(fill="both", expand=True)
        split.add(top, weight=3)
        self.console = ConsolePanel(split, self.log_queue)     # bottom-left console
        split.add(self.console, weight=1)
        area_tab = self._build_area_tab(self.notebook)
        self.notebook.add(area_tab, text="Area")
        self._handlers = {str(area_tab): None}     # tab -> object receiving map clicks
        self.features = []
        for cls in features.all():
            feat = cls(self.ctx)
            panel = feat.build_panel(self.notebook)
            self.notebook.add(panel, text=feat.label)
            self.features.append(feat)
            self._handlers[str(panel)] = feat
        self.notebook.bind("<<NotebookTabChanged>>", self._update_drag_target)
        self._update_drag_target()

    def _build_area_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)
        tab.columnconfigure(0, weight=1)
        ttk.Label(tab, text="Selection method").grid(sticky="w")

        self.modes = {}
        for cls in selections.all():
            mode = cls(self.ctx)
            self.modes[cls.label] = mode
        self.mode_var = tk.StringVar(value=next(iter(self.modes)))
        combo = ttk.Combobox(tab, textvariable=self.mode_var, values=list(self.modes), state="readonly")
        combo.grid(sticky="ew", pady=(2, 8))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._select_mode())

        box = ttk.Frame(tab)
        box.grid(sticky="nsew")
        box.columnconfigure(0, weight=1)
        self.panels = {}
        for label, mode in self.modes.items():
            panel = mode.build_panel(box)
            panel.grid(row=0, column=0, sticky="nsew")
            panel.grid_remove()
            self.panels[label] = panel
        self.current = None
        self._select_mode()

        opts = ttk.LabelFrame(tab, text="Graph options", padding=8)
        opts.grid(sticky="ew", pady=12)
        opts.columnconfigure(1, weight=1)
        ttk.Label(opts, text="Network type").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Combobox(opts, textvariable=self.ctx.network_type, values=config.NETWORK_TYPES,
                     state="readonly").grid(row=0, column=1, sticky="ew")
        ttk.Checkbutton(opts, text="Simplify graph", variable=self.ctx.simplify).grid(
            row=1, columnspan=2, sticky="w")
        ttk.Checkbutton(opts, text="Keep disconnected parts", variable=self.ctx.retain_all).grid(
            row=2, columnspan=2, sticky="w")

        self.build_btn = ttk.Button(tab, text="Build graph", command=self.build_graph)
        self.build_btn.grid(sticky="ew")
        return tab

    # ----------------------------------------------------------------- actions
    def _select_mode(self):
        if self.current:
            self.current.deactivate()
            self.panels[self.current.label].grid_remove()
        self.current = self.modes[self.mode_var.get()]
        self.panels[self.current.label].grid()
        self.current.activate()
        self._update_drag_target()

    def _update_drag_target(self, _event=None):
        """Drag-drawing is active only on the Area tab and only for modes that support it."""
        if not hasattr(self, "drag") or not hasattr(self, "_handlers"):
            return
        on_area = self._handlers.get(self.notebook.select()) is None
        mode = self.current if on_area else None
        self.drag.set_target(mode if mode is not None and mode.drag_enabled else None)

    def _on_backend_ready(self, builder):
        self.ctx.set_status(f"Ready ({len(builder.mirrors)} Overpass mirror(s) available)")
        log.info("Backend ready, mirrors in use: %s", ", ".join(builder.mirrors))

    def _on_backend_error(self, exc):
        log.warning("Backend not ready: %s. It will be retried when building a graph.", exc)
        self.ctx.set_status("Backend not ready (see console); will retry on build")

    def _on_map_click(self, coords):
        tab = self.notebook.select()
        handler = self._handlers.get(tab)
        (handler or self.current).on_map_click(coords)

    def _goto(self):
        text = self.goto.get().strip()
        if not text:
            return

        def work():
            return tkintermapview.convert_address_to_coordinates(text)

        def done(pos):
            if not pos:
                return self.ctx.set_status(f"'{text}' not found")
            self.map.set_position(*pos)
            self.map.set_zoom(config.GOTO_ZOOM)
            self.ctx.set_status(f"Moved to {text}")

        self.ctx.run_async(work, done, busy="Searching...")

    def _change_tiles(self, _event=None):
        url, max_zoom = config.TILE_SERVERS[self.tiles.get()]
        self.map.set_tile_server(url, max_zoom=max_zoom)

    def _on_busy(self, busy: bool):
        if busy:
            self.progress.start(12)
            self.build_btn.state(["disabled"])
        else:
            self.progress.stop()
            self.build_btn.state(["!disabled"])

    def build_graph(self):
        mode = self.current
        try:
            req = mode.prepare()
        except InputError as e:
            return self.ctx.warn(str(e))
        if req.area_km2 and req.area_km2 > config.WARN_AREA_KM2:
            if not messagebox.askyesno(
                    "Large area", f"The selected area is about {req.area_km2:,.0f} km². "
                                  "Downloading it may take very long or fail.\n\nContinue?"):
                return
        net_type = self.ctx.network_type.get()
        simplify, retain_all = self.ctx.simplify.get(), self.ctx.retain_all.get()
        log.info("Building graph: %s [network=%s, simplify=%s, keep disconnected=%s]",
                 req.description, net_type, simplify, retain_all)

        def work():     # worker thread: no Tk access here
            builder = self.ctx.get_builder()
            builder.simplify, builder.retain_all = simplify, retain_all
            return req.run(builder, net_type)

        self.ctx.run_async(work, lambda g: self.ctx.set_graph(g, req.description),
                           busy=f"Downloading graph: {req.description} ...")
