"""Small geometry helpers. Points are (lat, lon); bboxes are (left, bottom, right, top)."""
import math

M_PER_DEG = 111_320.0
EARTH_RADIUS_M = 6_371_000.0


def _deltas(lat: float, meters: float):
    dlat = meters / M_PER_DEG
    dlon = meters / (M_PER_DEG * max(math.cos(math.radians(lat)), 1e-6))
    return dlat, dlon


def square_around(lat, lon, dist):
    dlat, dlon = _deltas(lat, dist)
    return bbox_corners(lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def circle_around(lat, lon, dist, n=48):
    dlat, dlon = _deltas(lat, dist)
    return [(lat + dlat * math.sin(2 * math.pi * i / n),
             lon + dlon * math.cos(2 * math.pi * i / n)) for i in range(n)]


def bbox_corners(left, bottom, right, top):
    return [(top, left), (top, right), (bottom, right), (bottom, left)]


def bbox_area_km2(left, bottom, right, top):
    mid = math.radians((bottom + top) / 2)
    return abs(right - left) * math.cos(mid) * 111.32 * abs(top - bottom) * 111.32


def radius_area_km2(dist):
    return (2 * dist / 1000) ** 2


def points_bounds(points):
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    return min(lons), min(lats), max(lons), max(lats)


def graph_bounds(graph):
    xs = [d["x"] for _, d in graph.nodes(data=True)]
    ys = [d["y"] for _, d in graph.nodes(data=True)]
    return min(xs), min(ys), max(xs), max(ys)


def geometry_rings(geom):
    """Exterior rings of a shapely (Multi)Polygon as lists of (lat, lon). Other types -> []."""
    if geom.geom_type == "Polygon":
        return [[(y, x) for x, y in geom.exterior.coords]]
    if geom.geom_type == "MultiPolygon":
        return [r for g in geom.geoms for r in geometry_rings(g)]
    return []


def distance_m(p1, p2):
    """Great-circle distance in meters between two (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (*p1, *p2))
    a = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def meters_per_pixel(lat, zoom):
    """Ground resolution of a 256px web-mercator tile map at the given latitude and zoom."""
    return 156543.03392 * math.cos(math.radians(lat)) / 2 ** zoom


def distance_to_polyline_m(lat, lon, pts):
    """Distance in meters from (lat, lon) to the polyline pts = [(lon, lat), ...] (local flat projection)."""
    kx = M_PER_DEG * max(math.cos(math.radians(lat)), 1e-6)
    ax, ay = (pts[0][0] - lon) * kx, (pts[0][1] - lat) * M_PER_DEG
    best = math.hypot(ax, ay)
    for x, y in pts[1:]:
        bx, by = (x - lon) * kx, (y - lat) * M_PER_DEG
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
        ax, ay = bx, by
    return best
