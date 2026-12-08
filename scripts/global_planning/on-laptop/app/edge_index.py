"""Find the edge of a graph closest to a map click. Pure Python (no Tk), so it is easy to test."""
from __future__ import annotations

import math

from app.geo import M_PER_DEG, distance_to_polyline_m


def edge_points(graph, u, v, k):
    """Edge shape as [(lon, lat), ...]: its geometry if the graph has one, else the straight line."""
    geom = graph.edges[u, v, k].get("geometry")
    if geom is not None:
        return list(geom.coords)
    return [(graph.nodes[u]["x"], graph.nodes[u]["y"]), (graph.nodes[v]["x"], graph.nodes[v]["y"])]


def edge_latlon(graph, u, v, k):
    return [(y, x) for x, y in edge_points(graph, u, v, k)]


class EdgeIndex:
    """Snapshot of the edge shapes (rebuild it when the graph changes, not when costs change)."""

    def __init__(self, graph):
        self.graph = graph
        self._items = []
        for u, v, k in graph.edges(keys=True):
            pts = edge_points(graph, u, v, k)
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            self._items.append((u, v, k, pts, min(xs), min(ys), max(xs), max(ys)))

    def nearest(self, lat, lon, tolerance_m):
        """(u, v, k) of the closest edge within tolerance_m meters, or None."""
        tx = tolerance_m / (M_PER_DEG * max(math.cos(math.radians(lat)), 1e-6))
        ty = tolerance_m / M_PER_DEG
        best, best_d = None, tolerance_m
        for u, v, k, pts, x0, y0, x1, y1 in self._items:
            if lon < x0 - tx or lon > x1 + tx or lat < y0 - ty or lat > y1 + ty:
                continue                                # cheap bounding-box rejection
            d = distance_to_polyline_m(lat, lon, pts)
            if d < best_d or (best is None and d <= best_d):
                best, best_d = (u, v, k), d
        return best
