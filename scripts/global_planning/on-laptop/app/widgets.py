"""Form helpers: every helper appends a row to a 2-column grid and returns the variable."""
import tkinter as tk
from tkinter import ttk

from app.errors import InputError


def labeled_entry(parent, label, default="", width=24) -> tk.StringVar:
    row = parent.grid_size()[1]
    ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
    var = tk.StringVar(value=default)
    ttk.Entry(parent, textvariable=var, width=width).grid(row=row, column=1, sticky="ew", pady=3)
    return var


def labeled_combo(parent, label, values, default=None) -> tk.StringVar:
    row = parent.grid_size()[1]
    ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
    var = tk.StringVar(value=default or values[0])
    ttk.Combobox(parent, textvariable=var, values=list(values), state="readonly").grid(
        row=row, column=1, sticky="ew", pady=3)
    return var


def note(parent, text):
    row = parent.grid_size()[1]
    ttk.Label(parent, text=text, foreground="gray", wraplength=330, justify="left").grid(
        row=row, column=0, columnspan=2, sticky="w", pady=(0, 6))


def button_row(parent, *buttons):
    """buttons: (text, callback) pairs."""
    row = parent.grid_size()[1]
    frame = ttk.Frame(parent)
    frame.grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
    for text, cmd in buttons:
        ttk.Button(frame, text=text, command=cmd).pack(side="left", padx=(0, 6))
    return frame


def to_float(var, name, lo=None, hi=None, positive=False) -> float:
    try:
        value = float(var.get().strip().replace(",", "."))
    except ValueError:
        raise InputError(f"{name} must be a number") from None
    if positive and value <= 0:
        raise InputError(f"{name} must be greater than 0")
    if lo is not None and value < lo or hi is not None and value > hi:
        raise InputError(f"{name} must be between {lo} and {hi}")
    return value
