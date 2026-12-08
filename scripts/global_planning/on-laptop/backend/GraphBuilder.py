"""GraphBuilder: build OSM road graphs with OSMnx, save them and load them back.

Requires OSMnx >= 2.0:
  * bbox order is (left, bottom, right, top)  -> (lon_min, lat_min, lon_max, lat_max)
  * point order is (lat, lon)
  * shapely polygons use (lon, lat)
"""
from __future__ import annotations

import logging
import random
import time
from pathlib import Path
from typing import Sequence, Union

import networkx as nx
import osmnx as ox
from osmnx._errors import InsufficientResponseError, ResponseStatusCodeError
from shapely.geometry import MultiPolygon, Polygon
from shapely.validation import explain_validity
import requests
from concurrent.futures import ThreadPoolExecutor

""" from: https://github.com/gboeing/osmnx-examples/blob/main/notebooks/01-overview-osmnx.ipynb
• "all": Downloads all OSM streets and paths, including private-access roads and paths (default).
• "all_public": Downloads all non-private OSM streets and paths.
• "bike": Gets streets and paths cyclists can use.
• "drive": Gets drivable public streets, excluding service roads.
• "drive_service": Gets drivable streets, including service roads.
• "walk": Gets streets and paths pedestrians can use.
"""
NETWORK_TYPES = ("drive", "drive_service", "walk", "bike", "all", "all_public")

NOMINATIM_KEYS = ("amenity", "city", "country", "county", "postalcode", "state", "street")


"""
Supported file's formats
"""
FORMATS = ("gpkg", "graphml", "xml", "parquet")


""" src: https://www.spatialworkflow.io/osmnx-download-fails-or-times-out/
Solving with: back off and retry; try a mirror
    429: the server received too many request
    504: The server was acting as a gateway or proxy and 
        did not receive a timely response from the upstream server. 
            (try also raise: "settings.requests_timeout")
Solving with: 
    502/ bad gateway: The server was acting as a gateway or proxy and 
        received an invalid response from the upstream server.
Solving with: 
    503: The server cannot handle the request 
        (because it is overloaded or down for maintenance).
 
"""
TRANSIENT_CODES = {429, 502, 503, 504}
# files in which mirror address are written
DEFAULT_MIRRORS_FILE = "mirrors.txt"

log = logging.getLogger(__name__)

PlaceQuery = Union[str, dict, Sequence[Union[str, dict]]]


class GraphBuilderError(Exception):
    """Invalid input, or no graph could be built."""


class GraphBuilder:
    """
    Builds a MultiDiGraph from a place, address, point, bbox, polygon or OSM XML file.
    """

    def __init__(
        self,
        network_type: str = "drive",
        simplify: bool = True,
        retain_all: bool = False,
        use_cache: bool = True,
        mirrors_file: str | Path = DEFAULT_MIRRORS_FILE,
        mirror_timeout: float = 10.0
    ):
        """
        :param network_type: default network type ("drive" suits shortest-path routing; "all"
            also includes footpaths and so makes cars "walk" through parks).
        :param simplify:     merge intermediate nodes, keeping only intersections / dead ends.
        :param retain_all:   False keeps only the largest connected component, so any two
            nodes of the result are guaranteed to be connected.
        :param use_cache: If True, cache HTTP responses locally in cache_folder instead of calling API
            repeatedly for the same request. Default is True.
        """

        self.network_type = self._check_network_type(network_type)
        self.simplify = simplify
        self.retain_all = retain_all

        # Settings of OSMnx
        ox.settings.use_cache = use_cache
        ox.settings.requests_timeout = 300
        ox.settings.http_user_agent = "franco-osm/1.0"
        ox.settings.overpass_rate_limit = True
        ox.settings.log_console = True

        self.mirrors = self._find_working_mirrors(mirrors_file, mirror_timeout)

    # ------------------------------------------------------------ validation
    @staticmethod
    def _check_network_type(network_type: str) -> str:
        """
        It assures that the network type selected exists (from NETWORK_TYPES).
        Otherwise, an exception is raised.
        """
        if network_type not in NETWORK_TYPES:
            raise GraphBuilderError(f"network_type must be one of {NETWORK_TYPES}, got {network_type!r}")
        return network_type

    def _nt(self, network_type: str | None) -> str:
        return self.network_type if network_type is None else self._check_network_type(network_type)

    @staticmethod
    def _check_lon_lat(lon: float, lat: float) -> None:
        #TODO: future implementation could correct the longitude and latitude if out of range.
        # This is due to changing reference system.
        if not -180 <= lon <= 180:
            raise GraphBuilderError(f"longitude {lon} out of range [-180, 180]")
        if not -90 <= lat <= 90:
            raise GraphBuilderError(f"latitude {lat} out of range [-90, 90]")

    @staticmethod
    def _check_distance(distance: float) -> None:
        if not isinstance(distance, (int, float)) or distance <= 0:
            raise GraphBuilderError(f"distance must be a number > 0 (meters), got {distance!r}")

    @staticmethod
    def _check_place_query(place_list: PlaceQuery):
        """
        Validate a place query. A list is NOT a hierarchy: each item is geocoded
        separately and the polygons are merged. A single item is unwrapped.
        """
        items = [place_list] if isinstance(place_list, (dict, str)) else list(place_list)
        if not items:
            raise GraphBuilderError("place list is empty")
        for p in items:
            if isinstance(p, str):
                if not p.strip():
                    raise GraphBuilderError("empty place string")
            elif isinstance(p, dict):
                if not p:
                    raise GraphBuilderError("empty place dict")
                bad = set(p) - set(NOMINATIM_KEYS)
                if bad:
                    raise GraphBuilderError(f"unknown place keys {sorted(bad)}; allowed {NOMINATIM_KEYS}")
                if not all(isinstance(v, str) and v.strip() for v in p.values()):
                    raise GraphBuilderError("place values must be non-empty strings")
            else:
                raise GraphBuilderError(f"each place must be a str or a dict, got {type(p).__name__}")
        return items[0] if len(items) == 1 else items


    def _is_transient(self, error: Exception) -> bool:
        if isinstance(error, (requests.exceptions.Timeout,
                              requests.exceptions.ConnectionError)):
            return True
        if isinstance(error, ResponseStatusCodeError):
            return any(str(code) in str(error) for code in TRANSIENT_CODES)
        return False

    def _download(self, func, *args, retries: int = 4, **kwargs) -> nx.MultiDiGraph:
        last_error = None
        for attempt in range(retries):
            # rotate mirror on each retry
            ox.settings.overpass_url = self.mirrors[attempt % len(self.mirrors)]
            try:
                graph = func(*args, **kwargs)
                if graph is None or graph.number_of_nodes() == 0:
                    raise GraphBuilderError("no graph found for the requested area")
                return graph
            except GraphBuilderError:
                raise
            except InsufficientResponseError as e:  # permanent: no data
                raise GraphBuilderError(f"no data for this request: {e}") from e
            except Exception as e:
                if not self._is_transient(e):
                    raise GraphBuilderError(f"could not build graph: {e}") from e
                last_error = e
                wait = (2 ** attempt) * 5 + random.uniform(0, 2)  # 5s, 10s, 20s, 40s
                log.warning("transient error (%s), retry %d/%d in %.0fs",
                            e, attempt + 1, retries, wait)
                time.sleep(wait)
        raise GraphBuilderError(f"server still failing after {retries} attempts: {last_error}") from last_error

    # ------------------------------------------------------------- mirrors
    @staticmethod
    def _read_mirrors(filepath: str | Path) -> list[str]:
        """Read mirror URLs from a text file: one per line, '#' starts a comment."""
        path = Path(filepath)
        if not path.is_file():
            raise GraphBuilderError(f"mirrors file not found: {path}")
        mirrors = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip().rstrip("/")
            if line and line not in mirrors:
                mirrors.append(line)
        if not mirrors:
            raise GraphBuilderError(f"no mirrors listed in {path}")
        return mirrors

    @staticmethod
    def _mirror_is_alive(url: str, timeout: float = 10.0) -> bool:
        """A mirror is alive if /status answers 200 within `timeout` seconds."""
        try:
            r = requests.get(
                f"{url}/status",
                timeout=timeout,
                headers={"User-Agent": ox.settings.http_user_agent},
            )
            return r.status_code == 200
        except requests.exceptions.RequestException as e:
            log.info("mirror %s is down: %s", url, e)
            return False

    def _find_working_mirrors(self, mirrors_file, timeout: float = 10.0) -> list[str]:
        candidates = self._read_mirrors(mirrors_file)
        # check all mirrors in parallel; map() keeps the file order
        with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
            results = list(pool.map(lambda u: self._mirror_is_alive(u, timeout), candidates))
        working = [u for u, ok in zip(candidates, results) if ok]
        log.info("working mirrors: %d/%d -> %s", len(working), len(candidates), working)
        if not working:
            raise GraphBuilderError(f"none of the {len(candidates)} mirrors in {mirrors_file} is reachable")
        return working

    # ------------------------------------------------------------- building
    def build_from_place(self, place_list: PlaceQuery, network_type: str | None = None) -> nx.MultiDiGraph:
        """
        Creating a graph from specified place, or list of places.
        :param place_list: a list of places to build the graph from
            (e.g. [{"city": "Varese", "state": "Lombardy", "country": "Italy"},
            {"city": "Milano", "state": "Lombardy", "country": "Italy"}])
        :param network_type: the network to build the graph from.
        """
        query = self._check_place_query(place_list)
        return self._download(
            ox.graph_from_place, query,
            network_type=self._nt(network_type), simplify=self.simplify, retain_all=self.retain_all,
        )

    def build_from_address(
        self, address: str, distance: float, network_type: str | None = None, dist_type: str = "bbox"
    ) -> nx.MultiDiGraph:
        """
        Creating a graph from specified address.
            (e.g. 350 5th Ave, New York, NY)
        :param address: the address to build the graph from.
        :param distance: the distance to build the graph from.
        :param network_type: the network type of the graph.
        :param dist_type: the type of distance to build the graph from.
        """
        if not isinstance(address, str) or not address.strip():
            raise GraphBuilderError("address must be a non-empty string")
        self._check_distance(distance)
        return self._download(
            ox.graph_from_address, address, dist=distance, dist_type=dist_type,
            network_type=self._nt(network_type), simplify=self.simplify, retain_all=self.retain_all,
            truncate_by_edge=True,
        )

    def build_from_point(
        self, point: tuple[float, float], distance: float, network_type: str | None = None, dist_type: str = "bbox"
    ) -> nx.MultiDiGraph:
        """point: (lat, lon)."""
        lat, lon = point
        self._check_lon_lat(lon, lat)
        self._check_distance(distance)
        return self._download(
            ox.graph_from_point, (lat, lon), dist=distance, dist_type=dist_type,
            network_type=self._nt(network_type), simplify=self.simplify, retain_all=self.retain_all,
            truncate_by_edge=True,
        )

    def build_from_bbox(
        self, bbox: tuple[float, float, float, float], network_type: str | None = None
    ) -> nx.MultiDiGraph:
        """bbox: (left, bottom, right, top) in lon/lat."""
        left, bottom, right, top = bbox
        self._check_lon_lat(left, bottom)
        self._check_lon_lat(right, top)
        if not (left < right and bottom < top):
            raise GraphBuilderError("bbox needs left < right and bottom < top, order is (left, bottom, right, top)")
        return self._download(
            ox.graph_from_bbox, (left, bottom, right, top),
            network_type=self._nt(network_type), simplify=self.simplify, retain_all=self.retain_all,
            truncate_by_edge=True,
        )

    def build_from_polygon(
        self, polygon: Polygon | MultiPolygon, network_type: str | None = None
    ) -> nx.MultiDiGraph:
        """polygon: shapely Polygon/MultiPolygon with (lon, lat) coordinates."""
        if not isinstance(polygon, (Polygon, MultiPolygon)):
            raise GraphBuilderError(f"polygon must be a shapely Polygon or MultiPolygon, got {type(polygon).__name__}")
        if polygon.is_empty:
            raise GraphBuilderError("polygon is empty")
        if not polygon.is_valid:
            raise GraphBuilderError(f"invalid polygon: {explain_validity(polygon)}")
        left, bottom, right, top = polygon.bounds
        self._check_lon_lat(left, bottom)
        self._check_lon_lat(right, top)
        return self._download(
            ox.graph_from_polygon, polygon,
            network_type=self._nt(network_type), simplify=self.simplify, retain_all=self.retain_all,
            truncate_by_edge=True,
        )

    def build_from_xml(self, filepath: str | Path) -> nx.MultiDiGraph:
        """Build from a local OSM XML file. No network type filter is applied:
        the graph contains whatever highways the file holds."""
        path = Path(filepath)
        if not path.is_file():
            raise GraphBuilderError(f"file not found: {path}")
        return self._download(ox.graph_from_xml, path, simplify=self.simplify, retain_all=self.retain_all)

    # --------------------------------------------------------------- saving
    @staticmethod
    def _prepare(filepath: str | Path) -> Path:
        """
        It creates the directory on the desired filepath.
        """
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)   # e.g. "data/" may not exist
        return path

    def create_gpkg_file(self, graph: nx.MultiDiGraph, filepath: str = "data/area.gpkg", directed: bool = True) -> Path:
        """
        directed=True keeps both directions / one-way streets as separate edges.
        With False the two directions collapse into one edge and the directed
        graph cannot be rebuilt (it was the default in the first version).
        """
        path = self._prepare(filepath)
        ox.save_graph_geopackage(graph, filepath=path, directed=directed)
        return path

    def create_xml_file(self, graph: nx.MultiDiGraph, filepath: str = "data/area.xml") -> Path:
        """
        OSM XML. OSMnx can only write it from an UNSIMPLIFIED graph, so build with
        GraphBuilder(simplify=False). Lossy: only OSM tags are written, so computed
        attributes (speed_kph, travel_time) are not stored; re-compute them after loading.
        """
        if graph.graph.get("simplified"):
            raise GraphBuilderError(
                "OSM XML export needs an unsimplified graph: create GraphBuilder(simplify=False) "
                "(the file will be larger and routing slower)")
        path = self._prepare(filepath)
        ox.save_graph_xml(graph, filepath=path)
        return path

    def create_graphml_file(self, graph: nx.MultiDiGraph, filepath: str = "data/area.graphml") -> Path:
        path = self._prepare(filepath)
        ox.save_graphml(graph, filepath=path)
        return path

    def create_parquet_files(self, graph: nx.MultiDiGraph, base_path: str = "data/area") -> list[Path]:
        """
        Writes <base>_nodes.parquet and <base>_edges.parquet (base without extension).
        Needs pyarrow. Non-numeric object columns are stored as strings.
        """
        nodes, edges = ox.graph_to_gdfs(graph)
        for gdf in (nodes, edges):
            for col in gdf.columns:
                if col != "geometry" and gdf[col].dtype == object:
                    gdf[col] = gdf[col].map(
                        lambda x: x if isinstance(x, str) or x is None
                        else (None if isinstance(x, float) and x != x else str(x))
                    )
        n_path = self._prepare(f"{base_path}_nodes.parquet")
        e_path = self._prepare(f"{base_path}_edges.parquet")
        nodes.to_parquet(n_path, compression="zstd")
        edges.to_parquet(e_path, compression="zstd")
        return [n_path, e_path]

    def save(self, graph: nx.MultiDiGraph, fmt: str, base_path: str | Path) -> list[Path]:
        """Save in one of FORMATS. base_path has no extension; it is added here."""
        fmt = fmt.lower()
        if fmt == "gpkg":
            return [self.create_gpkg_file(graph, f"{base_path}.gpkg")]
        if fmt == "graphml":
            return [self.create_graphml_file(graph, f"{base_path}.graphml")]
        if fmt == "xml":
            return [self.create_xml_file(graph, f"{base_path}.xml")]
        if fmt == "parquet":
            return self.create_parquet_files(graph, str(base_path))
        raise GraphBuilderError(f"format must be one of {FORMATS}, got {fmt!r}")

    # -------------------------------------------------------------- loading
    @staticmethod
    def _restore_types(edges):
        import pandas as pd
        for col in ("length", "speed_kph", "travel_time"):
            if col in edges.columns:
                edges[col] = pd.to_numeric(edges[col], errors="coerce")
        return edges

    def load_graph(self, filepath: str | Path) -> nx.MultiDiGraph:
        """Rebuild a MultiDiGraph from a file written by this class
        (.graphml, .gpkg, *_nodes/_edges.parquet, .xml/.osm)."""
        import geopandas as gpd

        path = Path(filepath)
        if not path.is_file():
            raise GraphBuilderError(f"file not found: {path}")
        suffix = path.suffix.lower()
        try:
            if suffix == ".graphml":
                return ox.load_graphml(path)
            if suffix == ".gpkg":
                nodes = gpd.read_file(path, layer="nodes").set_index("osmid")
                edges = gpd.read_file(path, layer="edges").set_index(["u", "v", "key"])
                return ox.graph_from_gdfs(nodes, self._restore_types(edges))
            if suffix == ".parquet":
                name = path.name
                if name.endswith("_nodes.parquet"):
                    base = name[: -len("_nodes.parquet")]
                elif name.endswith("_edges.parquet"):
                    base = name[: -len("_edges.parquet")]
                else:
                    raise GraphBuilderError("parquet files must be named <base>_nodes.parquet / <base>_edges.parquet")
                nodes = gpd.read_parquet(path.with_name(f"{base}_nodes.parquet"))
                edges = gpd.read_parquet(path.with_name(f"{base}_edges.parquet"))
                return ox.graph_from_gdfs(nodes, self._restore_types(edges))
        except GraphBuilderError:
            raise
        except Exception as e:
            raise GraphBuilderError(f"could not load {path}: {e}") from e
        if suffix in (".xml", ".osm"):
            return self.build_from_xml(path)
        raise GraphBuilderError(f"unsupported file type: {suffix!r}")