"""In-app console: shows what the app, the backend (GraphBuilder) and OSMnx are doing.

Messages come from three Python loggers ("app", "backend", "osmnx") through a queue, so they can be
emitted from worker threads safely. OSMnx 2.x prints to the terminal instead of using `logging`, so
bridge_osmnx_logging() redirects its messages to the "osmnx" logger (this is what shows which
Overpass server is being contacted).
"""
from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import ttk

LOGGER_NAMES = ("app", "backend", "osmnx")
MAX_LINES = 1000
MAX_MESSAGE_CHARS = 400      # long messages (e.g. Overpass queries) are truncated


class QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__(logging.DEBUG)
        self.q = q

    def emit(self, record):
        self.q.put(record)


def setup_logging(q: queue.Queue) -> None:
    """Send the records of LOGGER_NAMES to q (call once, at startup)."""
    handler = QueueHandler(q)
    for name in LOGGER_NAMES:
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        lg.addHandler(handler)


def bridge_osmnx_logging() -> None:
    """Make osmnx.utils.log write to the 'osmnx' logger (idempotent). Call after importing osmnx."""
    import osmnx.utils as utils
    if getattr(utils.log, "_bridged", False):
        return

    def log(message, level=None, name=None, filename=None):
        logging.getLogger("osmnx").log(level or logging.INFO, message)

    log._bridged = True
    utils.log = log


class ConsolePanel(ttk.Frame):
    def __init__(self, parent, q: queue.Queue):
        super().__init__(parent)
        self.q = q
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="Console").pack(side="left", padx=4)
        ttk.Button(head, text="Clear", width=6, command=self.clear).pack(side="right", padx=4, pady=2)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, height=10, wrap="word", state="disabled", bg="#1e1e1e", fg="#d4d4d4",
                            font="TkFixedFont", borderwidth=0, highlightthickness=0)
        bar = ttk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("src", foreground="#808080")
        self.text.tag_configure("WARNING", foreground="#e5a50a")
        self.text.tag_configure("ERROR", foreground="#f66151")
        self.text.tag_configure("CRITICAL", foreground="#f66151")
        self.after(100, self._poll)

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def _poll(self):
        records = []
        try:
            while len(records) < 200:
                records.append(self.q.get_nowait())
        except queue.Empty:
            pass
        if records:
            self._write(records)
        self.after(100, self._poll)

    def _write(self, records):
        t = self.text
        t.configure(state="normal")
        for r in records:
            msg = r.getMessage()
            if len(msg) > MAX_MESSAGE_CHARS:
                msg = msg[:MAX_MESSAGE_CHARS] + " ..."
            stamp = f"{self.formatTime(r)} [{r.name.split('.')[0]}] "
            t.insert("end", stamp, "src")
            t.insert("end", msg + "\n", r.levelname)
        extra = int(t.index("end-1c").split(".")[0]) - MAX_LINES
        if extra > 0:
            t.delete("1.0", f"{extra + 1}.0")
        t.configure(state="disabled")
        t.see("end")

    @staticmethod
    def formatTime(record) -> str:
        return logging.Formatter().formatTime(record, "%H:%M:%S")
