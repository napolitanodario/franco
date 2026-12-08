"""Base class for features: each one is a tab in the sidebar.

To add a feature (pathfinding, statistics, export...): create a file in this folder, subclass
Feature and decorate it with @features.register. See pathfinding.py for a template.
Use self.ctx.graph / ctx.map / ctx.run_async / ctx.events; don't touch other features.
"""
from abc import ABC, abstractmethod


class Feature(ABC):
    label = "Feature"   # tab title
    order = 100         # tab position (the "Area" tab is always first)

    def __init__(self, ctx):
        self.ctx = ctx

    @abstractmethod
    def build_panel(self, parent):
        """Create and return the Frame shown in this feature's tab."""

    def on_graph_loaded(self, graph):
        """A new graph is available (also reachable as self.ctx.graph)."""

    def on_map_click(self, coords):
        """Left click (lat, lon) on the map while this feature's tab is active."""
