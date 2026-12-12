"""
Quick tests, NO internet needed. They build a small fake map of streets near
the Politecnico (same format as an OSMnx graph) and check the planner.

Run (from scripts/global_planning):   python tests/test_path_computation.py
(or:                                  pytest tests/)
"""

import os
import sys
import tempfile

import geopandas as gpd
import networkx as nx
import osmnx as ox
from shapely.geometry import LineString

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "on-robot"))

from heuristics import haversine, zero  # noqa: E402
from PathComputation import PathComputation, load_map  # noqa: E402


def build_test_map() -> nx.MultiDiGraph:
    """
    A 4x4 grid of two-way streets between intersections ~100 m apart, plus:
    - one curved street (with "geometry"),
    - one parallel one-way edge that is longer (two lanes),
    - one isolated node (unreachable).
    """
    G = nx.MultiDiGraph(crs="epsg:4326")
    lat0, lon0 = 45.4775, 9.2265
    d_lat, d_lon = 0.0009, 0.00128  # about 100 m each
    for i in range(4):
        for j in range(4):
            G.add_node(i * 4 + j, y=lat0 + i * d_lat, x=lon0 + j * d_lon, street_count=4)

    def add_street(u, v, geometry=None):
        if geometry is None:
            length = haversine(G.nodes[u]["y"], G.nodes[u]["x"], G.nodes[v]["y"], G.nodes[v]["x"])
            G.add_edge(u, v, osmid=0, length=length, oneway=False)
            G.add_edge(v, u, osmid=0, length=length, oneway=False)
        else:
            coords = [(lat, lon) for lon, lat in geometry.coords]
            length = sum(haversine(*a, *b) for a, b in zip(coords, coords[1:]))
            G.add_edge(u, v, osmid=0, length=length, oneway=False, geometry=geometry)
            G.add_edge(v, u, osmid=0, length=length, oneway=False,
                       geometry=LineString(geometry.coords[::-1]))

    for i in range(4):
        for j in range(4):
            n = i * 4 + j
            if j < 3:
                add_street(n, n + 1)
            if i < 3 and not (i == 0 and j == 0):
                add_street(n, n + 4)

    # curved street between node 0 and node 4 (bends east)
    a, b = G.nodes[0], G.nodes[4]
    mid = ((a["x"] + b["x"]) / 2 + 0.0006, (a["y"] + b["y"]) / 2)
    add_street(0, 4, LineString([(a["x"], a["y"]), mid, (b["x"], b["y"])]))

    # a second, much longer one-way "lane" from 5 to 6 (A* must pick the short one)
    G.add_edge(5, 6, osmid=1, length=999.0, oneway=True)

    # isolated node
    G.add_node(99, y=lat0 + 0.01, x=lon0 + 0.01, street_count=0)
    return G


def run_dijkstra_length(G, s, t):
    return nx.shortest_path_length(G, s, t, weight="length")


# ------------------------------------------------------------- the planner

def test_nearest_node():
    G = build_test_map()
    pc = PathComputation(G)
    lat, lon = pc.node_gps(5)
    assert pc.nearest_node((lat + 0.00001, lon - 0.00001)) == 5


def test_astar_is_optimal_and_uses_length():
    G = build_test_map()
    pc = PathComputation(G)
    path, length = pc.compute_path(pc.node_gps(0), pc.node_gps(15))
    assert path[0] == 0 and path[-1] == 15
    # same length as Dijkstra = the real shortest path
    assert abs(length - run_dijkstra_length(G, 0, 15)) < 1e-6
    # the long parallel lane (999 m) is never used
    path, length = pc.compute_path(pc.node_gps(5), pc.node_gps(6))
    assert length < 200


def test_heuristic_is_admissible():
    # the estimate never exceeds the real shortest distance to the goal
    G = build_test_map()
    pc = PathComputation(G)
    goal = 15
    real = nx.single_source_dijkstra_path_length(G.reverse(), goal, weight="length")
    for node, dist in real.items():
        assert haversine(*pc.node_gps(node), *pc.node_gps(goal)) <= dist + 1e-6


def test_haversine_matches_osmnx():
    # our heuristic must give the same distance OSMnx uses for "length"
    # (otherwise the heuristic could overestimate and A* would not be optimal)
    pairs = [((45.4775, 9.2265), (45.4784, 9.2291)),    # ~230 m, Politecnico
             ((45.4642, 9.1900), (45.8206, 8.8251)),    # Milano -> Varese, ~50 km
             ((45.0, 9.0), (45.0, 9.0))]                # same point
    for (lat1, lon1), (lat2, lon2) in pairs:
        ours = haversine(lat1, lon1, lat2, lon2)
        osmnx_value = ox.distance.great_circle(lat1, lon1, lat2, lon2)
        assert abs(ours - osmnx_value) < 1e-6


def test_haversine_explores_fewer_nodes_than_zero():
    G = build_test_map()
    counts = {}
    for name, h in [("haversine", haversine), ("zero", zero)]:
        calls = []

        def counting(*args, h=h, calls=calls):
            calls.append(1)
            return h(*args)

        pc = PathComputation(G, heuristic=counting)
        pc.compute_path(pc.node_gps(0), pc.node_gps(15))
        counts[name] = len(calls)
    assert counts["haversine"] <= counts["zero"]


def test_no_path():
    G = build_test_map()
    pc = PathComputation(G)
    # the goal snaps to the isolated node 99: unreachable
    assert pc.compute_path(pc.node_gps(0), pc.node_gps(99)) == ([], None)


# ---------------------------------------------------- the required output
# Required output (to_do_global_planning.md, point 1): the waypoints are the
# intersections, as GPS coordinates, and each street between two waypoints is
# divided into GPS points every 5 meters.

def test_output_is_gps_coordinates():
    G = build_test_map()
    pc = PathComputation(G)
    start, goal = pc.node_gps(0), pc.node_gps(15)
    path, _ = pc.compute_path(start, goal)
    waypoints = pc.path_to_gps(path)
    points = pc.compute_precise_path(path)
    for output in (waypoints, points):
        assert isinstance(output, list) and len(output) >= 2
        for point in output:
            # each point is a pair (latitude, longitude) of real numbers
            assert isinstance(point, tuple) and len(point) == 2
            lat, lon = point
            assert isinstance(lat, float) and isinstance(lon, float)
            assert -90 <= lat <= 90 and -180 <= lon <= 180
    # latitude first: the first point is the start, not (lon, lat)
    assert points[0] == start and points[-1] == goal
    # the waypoints are exactly the intersections of the path, in order
    assert waypoints == [pc.node_gps(n) for n in path]


def test_precise_path_spacing():
    G = build_test_map()
    pc = PathComputation(G)
    step = 5.0
    path, length = pc.compute_path(pc.node_gps(0), pc.node_gps(15))
    points = pc.compute_precise_path(path, min_step=step)
    gaps = [haversine(*a, *b) for a, b in zip(points, points[1:])]
    # no point is more than `step` meters from the next one, no duplicates
    assert max(gaps) <= step + 1e-6
    assert min(gaps) > 0
    # every intersection is in the list, in order, starting and ending right
    assert points[0] == pc.node_gps(path[0]) and points[-1] == pc.node_gps(path[-1])
    for node in path:
        assert pc.node_gps(node) in points
    # total distance of the points = length of the path
    assert abs(sum(gaps) - length) < 0.5


def test_curved_street_is_followed():
    # the curve 0 -> 4 bends east: the points must follow it, not the straight line
    G = build_test_map()
    pc = PathComputation(G)
    points = pc.compute_precise_path([0, 4], min_step=5.0)
    max_lon = max(lon for _, lon in points)
    assert max_lon > G.nodes[0]["x"] + 0.0005


def test_start_and_goal_at_same_intersection():
    # robot already next to the goal: the path is just one intersection
    G = build_test_map()
    pc = PathComputation(G)
    lat, lon = pc.node_gps(5)
    path, length = pc.compute_path((lat + 0.00001, lon), (lat - 0.00001, lon))
    assert path == [5] and length == 0
    assert pc.compute_precise_path(path) == [pc.node_gps(5)]


def test_empty_path_gives_empty_output():
    # after "no path found", the output functions return empty lists
    G = build_test_map()
    pc = PathComputation(G)
    assert pc.path_to_gps([]) == []
    assert pc.compute_precise_path([]) == []


def test_curve_stored_backwards_is_fixed():
    # the shape of the street 0 -> 4 is saved from 4 to 0: the points must
    # still go from 0 to 4 (and still follow the curve)
    G = build_test_map()
    G.edges[0, 4, 0]["geometry"] = LineString(G.edges[0, 4, 0]["geometry"].coords[::-1])
    pc = PathComputation(G)
    points = pc.compute_precise_path([0, 4], min_step=5.0)
    assert points[0] == pc.node_gps(0) and points[-1] == pc.node_gps(4)
    gaps = [haversine(*p, *q) for p, q in zip(points, points[1:])]
    # 1 mm tolerance: on diagonal segments the points are interpolated in
    # degrees, so a gap can be 5.0000086 m instead of 5 m (irrelevant for GPS)
    assert max(gaps) <= 5.0 + 1e-3
    assert max(lon for _, lon in points) > G.nodes[0]["x"] + 0.0005


def test_step_is_configurable():
    G = build_test_map()
    pc = PathComputation(G)
    path, _ = pc.compute_path(pc.node_gps(0), pc.node_gps(15))
    assert len(pc.compute_precise_path(path, 2.0)) > len(pc.compute_precise_path(path, 10.0))


# ------------------------------------------------------- loading map files

def test_load_graphml():
    # the map saved by the laptop app can be loaded again (no internet)
    G = build_test_map()
    with tempfile.TemporaryDirectory() as tmp:
        file = os.path.join(tmp, "map.graphml")
        ox.save_graphml(G, file)
        pc = PathComputation(load_map(file))
        path, length = pc.compute_path(pc.node_gps(0), pc.node_gps(15))
        assert abs(length - run_dijkstra_length(G, 0, 15)) < 1e-6
        assert len(pc.compute_precise_path(path)) > len(path)


def test_load_geopackage():
    # same map saved as .gpkg (the format of the laptop app): same results
    G = build_test_map()
    with tempfile.TemporaryDirectory() as tmp:
        file = os.path.join(tmp, "map.gpkg")
        ox.save_graph_geopackage(G, file)
        H = load_map(file)
        # nothing lost: same intersections and same streets
        assert H.number_of_nodes() == G.number_of_nodes()
        assert H.number_of_edges() == G.number_of_edges()
        pc = PathComputation(H)
        path, length = pc.compute_path(pc.node_gps(0), pc.node_gps(15))
        assert abs(length - run_dijkstra_length(G, 0, 15)) < 1e-6
        # the curved street still has its shape
        points = pc.compute_precise_path([0, 4], min_step=5.0)
        assert max(lon for _, lon in points) > G.nodes[0]["x"] + 0.0005


def test_geopackage_edited_cost_is_used():
    # the laptop app edits the "length" of a street saved in the .gpkg
    # (e.g. blocked street): the robot must avoid that street
    G = build_test_map()
    with tempfile.TemporaryDirectory() as tmp:
        file = os.path.join(tmp, "map.gpkg")
        ox.save_graph_geopackage(G, file)
        pc = PathComputation(load_map(file))
        path, _ = pc.compute_path(pc.node_gps(1), pc.node_gps(2))
        assert path == [1, 2]   # direct street, before the change

        # edit the file like the app does: street 1 -> 2 now costs a lot
        edges = gpd.read_file(file, layer="edges")
        street = ((edges["u"] == 1) & (edges["v"] == 2)) | ((edges["u"] == 2) & (edges["v"] == 1))
        edges.loc[street, "length"] = 77777777
        edges.to_file(file, layer="edges", driver="GPKG")

        pc = PathComputation(load_map(file))
        path, _ = pc.compute_path(pc.node_gps(1), pc.node_gps(2))
        assert path != [1, 2] and path[0] == 1 and path[-1] == 2


def test_geopackage_keeps_one_way_streets():
    # street 2 -> 3 becomes one-way: after saving and loading it must stay
    # one-way, in the right direction (and saving every direction also works)
    G = build_test_map()
    G.remove_edge(3, 2)
    G.edges[2, 3, 0]["oneway"] = True
    for directed in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, "map.gpkg")
            ox.save_graph_geopackage(G, file, directed=directed)
            H = load_map(file)
            assert H.has_edge(2, 3) and not H.has_edge(3, 2)
            assert H.number_of_edges() == G.number_of_edges()


def test_unsupported_format():
    try:
        load_map("map.csv")
    except ValueError:
        return
    raise AssertionError("load_map should refuse a .csv file")


if __name__ == "__main__":
    tests = [f for name, f in globals().items() if name.startswith("test_")]
    for test in tests:
        test()
        print(f"OK   {test.__name__}")
    print(f"\nAll {len(tests)} tests passed.")
