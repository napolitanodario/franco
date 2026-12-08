"""All tweakable constants in one place."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIRRORS_FILE = ROOT / "mirrors.txt"
DATA_DIR = ROOT / "data"

APP_TITLE = "OSM Graph Explorer"
WINDOW_SIZE = "1300x820"
SIDEBAR_WIDTH = 420

# Initial map view
START_POSITION = (45.4642, 9.1900)   # (lat, lon)
START_ZOOM = 5
GOTO_ZOOM = 13

# name -> (tile url, max zoom)
TILE_SERVERS = {
    "OpenStreetMap": ("https://a.tile.openstreetmap.org/{z}/{x}/{y}.png", 19),
    "OpenTopoMap": ("https://a.tile.opentopomap.org/{z}/{x}/{y}.png", 17),
}

# Keep in sync with backend GraphBuilder (duplicated so the UI starts without importing osmnx)
NETWORK_TYPES = ("drive", "drive_service", "walk", "bike", "all", "all_public")
SAVE_FORMATS = ("gpkg", "graphml", "xml", "parquet")
DEFAULT_NETWORK_TYPE = "drive"
DIST_TYPES = ("bbox", "network")      # bbox -> square around the point, network -> circle

# Ask for confirmation above this area (downloads of huge areas are slow / may fail)
WARN_AREA_KM2 = 100.0
# Above this number of edges the graph is not drawn on the map (only its bounding box)
MAX_DRAWN_EDGES = 3000

# Overlay colours
COLOR_SELECTION = "#d62728"   # area that will be downloaded
COLOR_RANGE = "#ff7f0e"       # circle drawn by a range (when the area is the surrounding square)
COLOR_GRAPH = "#1f77b4"

# ---- cost editing
COST_ATTRIBUTES = ("length", "travel_time")   # edge attributes that can be edited as "cost"
DEFAULT_COST_ATTRIBUTE = "length"
DEFAULT_SAVE_FORMAT = "graphml"               # used by "Save as..." in the cost editor
EDGE_PICK_TOLERANCE_PX = 14                   # how close (in pixels) a click must be to an edge
COLOR_EDIT = "#2ca02c"                        # highlighted edge
