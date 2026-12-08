"""Placeholder tab for the future pathfinding feature.

To implement it: subclass Feature as below, add the widgets in build_panel() and (optionally) handle
map clicks in on_map_click(). See app/features/edit_costs.py for a complete example.
"""
from tkinter import ttk

from app.features.base import Feature
from app.registry import features


@features.register
class Pathfinding(Feature):
    label = "Pathfinding"
    order = 20

    def build_panel(self, parent):
        frame = ttk.Frame(parent, padding=10)
        ttk.Label(frame, text="PLACEHOLDER\n\nThis tab is just a placeholder.\nIt does not do anything.",
                  justify="left", anchor="w").pack(anchor="w")
        return frame
