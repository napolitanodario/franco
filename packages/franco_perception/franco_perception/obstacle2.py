# Metric Bird's-Eye View (X-Z) depth obstacle segmentation for obstacle2.
#
# Stateless: takes a rectified uint16 depth image (mm, 0 = missing), camera
# intrinsics, and an explicit SegmentationConfig (no hidden defaults).

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np

from franco_diagnostics.health import is_fresh

_FLOAT_FIELDS = (
    "min_depth_m", "max_depth_m", "camera_height_m", "camera_pitch_deg",
    "min_height_m", "max_height_m", "cell_size_m", "cluster_distance_m",
    "min_obstacle_width_m",
)
_INT_FIELDS = ("min_cell_points", "min_cluster_cells", "pixel_stride")


@dataclass(frozen=True)
class Intrinsics:
    """Rectified pinhole camera intrinsics in pixels."""

    fx: float
    fy: float
    cx: float
    cy: float

    def __post_init__(self) -> None:
        if any(isinstance(v, bool) or not math.isfinite(v) for v in (self.fx, self.fy, self.cx, self.cy)):
            raise ValueError("Camera intrinsics must be finite numbers.")
        if self.fx <= 0.0 or self.fy <= 0.0:
            raise ValueError("Focal lengths fx and fy must be positive.")


@dataclass(frozen=True)
class SegmentationConfig:
    """Explicit physical thresholds for BEV depth obstacle segmentation."""

    min_depth_m: float
    max_depth_m: float
    camera_height_m: float
    camera_pitch_deg: float
    min_height_m: float
    max_height_m: float
    cell_size_m: float
    min_cell_points: int
    cluster_distance_m: float
    min_cluster_cells: int
    min_obstacle_width_m: float
    pixel_stride: int

    def __post_init__(self) -> None:
        for name in _FLOAT_FIELDS:
            v = getattr(self, name)
            if isinstance(v, bool) or not math.isfinite(v):
                raise ValueError("%s must be a finite number." % name)
        for name in _INT_FIELDS:
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError("%s must be a positive integer." % name)
        if not (0.0 < self.min_depth_m < self.max_depth_m):
            raise ValueError("Depth bounds must satisfy 0 < min_depth_m < max_depth_m.")
        if self.camera_height_m <= 0.0:
            raise ValueError("camera_height_m must be positive.")
        if not (-85.0 <= self.camera_pitch_deg <= 85.0):
            raise ValueError("camera_pitch_deg must be inside [-85, 85] degrees.")
        if not (0.0 <= self.min_height_m < self.max_height_m):
            raise ValueError("Height bounds must satisfy 0 <= min_height_m < max_height_m.")
        if self.cell_size_m <= 0.0:
            raise ValueError("cell_size_m must be positive.")
        if not (self.cell_size_m <= self.cluster_distance_m <= self.max_depth_m):
            raise ValueError("cluster_distance_m must satisfy cell_size_m <= cluster_distance_m <= max_depth_m.")
        if self.min_obstacle_width_m < 0.0:
            raise ValueError("min_obstacle_width_m must be non-negative.")


@dataclass(frozen=True)
class ObstacleSegment:
    """One obstacle in level ground coords (X right, Z forward, height up) and full-res bbox_px."""

    nearest_m: float
    farthest_m: float
    depth_m: float
    left_m: float
    right_m: float
    center_x_m: float
    width_m: float
    min_height_m: float
    max_height_m: float
    cell_count: int
    pixel_count: int
    bbox_px: tuple[int, int, int, int]


@dataclass(frozen=True)
class SegmentationResult:
    """Result of segmenting one depth frame."""

    has_valid_depth: bool
    valid_depth_ratio: float
    obstacles: list[ObstacleSegment]


@dataclass
class Obstacle2Health:
    """Last depth segmentation state; levels follow diagnostic_msgs/DiagnosticStatus."""

    error: str | None = None
    waiting_for_info: bool = True
    result_stamp: float | None = None
    has_valid_depth: bool = False
    obstacle_count: int = 0
    nearest_m: float | None = None

    def status(self, now: float, timeout: float) -> tuple[int, str]:
        if self.error is not None:
            return 2, self.error
        if self.waiting_for_info:
            return 1, "Waiting for matching depth CameraInfo."
        if self.result_stamp is None:
            return 1, "Waiting for the first depth frame."
        if not is_fresh(self.result_stamp, now, timeout):
            return 1, "Depth frame is stale or its timestamp is invalid."
        if not self.has_valid_depth:
            return 1, "Depth frame has no valid measurement."
        if self.obstacle_count == 0 or self.nearest_m is None:
            return 0, "Clear; 0 obstacles."
        return 0, "Detected %s obstacle(s); nearest at %.2f m." % (self.obstacle_count, self.nearest_m)


def segment_obstacles(
    depth: np.ndarray,
    *,
    intrinsics: Intrinsics,
    config: SegmentationConfig,
) -> SegmentationResult:
    """Segment distinct obstacles from a rectified uint16 depth image (mm), closest first."""
    if depth.ndim != 2 or depth.dtype != np.uint16 or not depth.size:
        raise ValueError("Expected a nonempty 2D uint16 depth image in millimeters.")

    # 1. Subsample depth and drop invalid or out-of-range readings.
    stride = config.pixel_stride
    sampled = depth[::stride, ::stride]
    # Round before ceil so float noise (e.g. 0.14 * 1000) does not add 1 mm.
    min_mm = max(1, int(math.ceil(round(config.min_depth_m * 1000.0, 6))))
    valid = sampled >= min_mm if min_mm <= 65535 else np.zeros(0, dtype=bool)
    valid_count = int(np.count_nonzero(valid))
    if valid_count == 0:
        return SegmentationResult(False, 0.0, [])
    valid_ratio = valid_count / float(sampled.size)

    pitch = math.radians(config.camera_pitch_deg)
    cos_p, sin_p = math.cos(pitch), math.sin(pitch)
    # Inverted pitch rotation gives the max optical Z reachable inside the ground depth/height band.
    d_extreme = config.camera_height_m - (config.min_height_m if pitch > 0.0 else config.max_height_m)
    max_opt_m = max(config.max_depth_m, config.max_depth_m * cos_p + d_extreme * sin_p)
    max_opt_mm = min(65535, int(math.ceil(round(max_opt_m * 1000.0, 6))))

    rows_s, cols_s = np.nonzero(valid & (sampled <= max_opt_mm))
    if not rows_s.size:
        return SegmentationResult(True, valid_ratio, [])

    # 2. Back-project into level ground coords (x right, z forward, height up; +pitch tilts down).
    z_opt = sampled[rows_s, cols_s].astype(np.float32) * np.float32(0.001)
    rows = rows_s.astype(np.int32) * stride
    cols = cols_s.astype(np.int32) * stride
    x = (cols.astype(np.float32) - np.float32(intrinsics.cx)) * z_opt * np.float32(1.0 / intrinsics.fx)
    y_opt = (rows.astype(np.float32) - np.float32(intrinsics.cy)) * z_opt * np.float32(1.0 / intrinsics.fy)
    cos_f, sin_f = np.float32(cos_p), np.float32(sin_p)
    height = np.float32(config.camera_height_m) - (y_opt * cos_f + z_opt * sin_f)
    z = z_opt * cos_f - y_opt * sin_f

    in_band = (
        (z >= np.float32(config.min_depth_m)) & (z <= np.float32(config.max_depth_m))
        & (height >= np.float32(config.min_height_m)) & (height <= np.float32(config.max_height_m))
    )
    if not np.any(in_band):
        return SegmentationResult(True, valid_ratio, [])
    x, z, height, rows, cols = x[in_band], z[in_band], height[in_band], rows[in_band], cols[in_band]

    # 3. Quantize onto a compact Bird's-Eye View (X-Z) grid and drop sparse noise cells.
    cell_size = np.float32(config.cell_size_m)
    gx = np.floor(x / cell_size).astype(np.int32)
    gz = np.floor(z / cell_size).astype(np.int32)
    gx -= int(gx.min())
    gz -= int(gz.min())
    grid_w, grid_h = int(gx.max()) + 1, int(gz.max()) + 1
    counts = np.bincount(gz * grid_w + gx, minlength=grid_h * grid_w).reshape(grid_h, grid_w)
    bev = (counts >= config.min_cell_points).astype(np.uint8)
    if not np.any(bev):
        return SegmentationResult(True, valid_ratio, [])

    # 4. Cluster occupied BEV cells within cluster_distance_m and drop tiny clusters.
    num_labels, bev_labels = _cluster_bev_grid(bev, config.cell_size_m, config.cluster_distance_m)
    cell_counts = np.bincount(bev_labels[bev > 0], minlength=num_labels)
    valid_cluster = np.zeros(num_labels, dtype=bool)
    valid_cluster[1:] = cell_counts[1:] >= config.min_cluster_cells
    point_labels = bev_labels[gz, gx]
    keep = valid_cluster[point_labels]
    if not np.any(keep):
        return SegmentationResult(True, valid_ratio, [])

    # 5. Summarize each surviving cluster into metric and full-res pixel bounds, closest first.
    kept_labels = point_labels[keep]
    x, z, height, rows, cols = x[keep], z[keep], height[keep], rows[keep], cols[keep]
    order = np.argsort(kept_labels)
    sorted_labels = kept_labels[order]
    splits = np.flatnonzero(np.diff(sorted_labels)) + 1

    obstacles: list[ObstacleSegment] = []
    for start, end in zip((0, *splits), (*splits, sorted_labels.size)):
        idx = order[start:end]
        sx = x[idx]
        left_m, right_m = float(sx.min()), float(sx.max())
        width_m = right_m - left_m
        if width_m < config.min_obstacle_width_m:
            continue
        sz, sh, sr, sc = z[idx], height[idx], rows[idx], cols[idx]
        obstacles.append(
            ObstacleSegment(
                nearest_m=float(sz.min()),
                farthest_m=float(sz.max()),
                depth_m=float(np.median(sz)),
                left_m=left_m,
                right_m=right_m,
                center_x_m=0.5 * (left_m + right_m),
                width_m=width_m,
                min_height_m=float(sh.min()),
                max_height_m=float(sh.max()),
                cell_count=int(cell_counts[sorted_labels[start]]),
                pixel_count=int(end - start),
                bbox_px=(int(sc.min()), int(sr.min()), int(sc.max()), int(sr.max())),
            )
        )
    obstacles.sort(key=lambda obs: (obs.nearest_m, obs.center_x_m))
    return SegmentationResult(True, valid_ratio, obstacles)


def _cluster_bev_grid(
    bev_occupied: np.ndarray,
    cell_size_m: float,
    cluster_distance_m: float,
) -> tuple[int, np.ndarray]:
    """Label occupied BEV cells so centers within cluster_distance_m share an ID."""
    max_steps = cluster_distance_m / cell_size_m
    if max_steps < math.sqrt(2.0) - 1e-9:
        num_labels, labels = cv2.connectedComponents(bev_occupied, connectivity=4)
        return int(num_labels), labels

    num_labels, labels = cv2.connectedComponents(bev_occupied, connectivity=8)
    if num_labels <= 2 or max_steps < 2.0 - 1e-9:
        return int(num_labels), labels

    h, w = labels.shape
    max_dz = min(int(math.floor(max_steps + 1e-9)), h - 1)
    max_dx = min(int(math.floor(max_steps + 1e-9)), w - 1)
    max_dist_sq = max_steps * max_steps + 1e-9
    parent = list(range(num_labels))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Half-plane offsets (dz > 0, or dz == 0 with dx > 0) avoid checking pairs twice.
    for dz in range(0, max_dz + 1):
        for dx in range(1 if dz == 0 else -max_dx, max_dx + 1):
            if not (2 < dz * dz + dx * dx <= max_dist_sq):
                continue
            x0, x1 = max(0, -dx), max(0, dx)
            a = labels[: h - dz, x0 : w - x1]
            b = labels[dz:, x1 : w - x0]
            diff = (a > 0) & (b > 0) & (a != b)
            if not np.any(diff):
                continue
            for la, lb in set(zip(a[diff].tolist(), b[diff].tolist())):
                ra, rb = find(la), find(lb)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)

    roots = [find(i) for i in range(num_labels)]
    unique = {r: idx for idx, r in enumerate(dict.fromkeys(roots))}
    remap = np.array([unique[r] for r in roots], dtype=np.int32)
    return len(unique), remap[labels]
