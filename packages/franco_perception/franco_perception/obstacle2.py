"""Track near obstacles in rectified depth, relative to a level, forward-facing camera."""

from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class Obstacle:
    id: int
    right_m: float       # positive toward image right
    depth_m: float       # forward distance to the visible surface
    direction: str       # apparent horizontal drift between observations
    path: str            # inside, outside, entered, exited, or unknown


@dataclass(frozen=True)
class Reading:
    has_depth: bool
    obstacles: list[Obstacle]


def _in_corridor(right, forward, command, length, half_width):
    """Test visible points against the next length metres of a constant-twist path."""
    if command is None:
        return None
    speed, yaw_rate = command
    if not (math.isfinite(speed) and math.isfinite(yaw_rate) and speed > 0):
        return None
    curvature = yaw_rate / speed  # positive is a left turn in ROS
    if abs(curvature) * length < 1e-6:
        return np.hypot(right, np.maximum(forward - length, 0)) <= half_width

    radius = 1 / abs(curvature)
    side = -math.copysign(1, curvature)  # camera x increases to the right
    # Project onto the finite arc, including either end. For forward-facing
    # points the nearest point on a longer arc lies on its first half-circle.
    angle = np.minimum(np.arctan2(forward, radius - side * right),
                       min(length * abs(curvature), math.pi))
    path_right = side * 2 * radius * np.sin(angle / 2) ** 2
    path_forward = radius * np.sin(angle)
    return np.hypot(right - path_right, forward - path_forward) <= half_width


class ObstacleTracker:
    """Associate visible blobs across consecutive frames; no world-frame velocity is inferred."""

    def __init__(self, *, range_m=1.0, corridor_width_m=0.40, camera_height_m=0.25):
        if not all(math.isfinite(x) and x > 0 for x in (range_m, corridor_width_m, camera_height_m)):
            raise ValueError("Range, corridor width and camera height must be positive and finite.")
        if range_m < 0.10 or camera_height_m <= 0.04:
            raise ValueError("Range must reach 10 cm and camera height must exceed the 4 cm floor margin.")
        self.range_m = range_m
        self.half_width_m = corridor_width_m / 2
        self.camera_height_m = camera_height_m
        self._stamp = None
        self._projection = None
        self._previous = []
        self._next_id = 1

    def _observations(self, depth, valid, fx, fy, cx, cy, command):
        rows, cols = np.nonzero(valid & (depth <= self.range_m * 1000))
        z = depth[rows, cols] * 0.001
        above_floor = self.camera_height_m - (rows - cy) * z / fy >= 0.04
        rows, cols, z = rows[above_floor], cols[above_floor], z[above_floor]
        mask = np.zeros(depth.shape, dtype=np.uint8)
        mask[rows, cols] = 1
        count, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
        occupied = _in_corridor((cols - cx) * z / fx, z, command, self.range_m, self.half_width_m)
        inside = None
        if occupied is not None:
            inside = np.bincount(labels[rows[occupied], cols[occupied]], minlength=count) > 0

        blobs = []
        for label in np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] >= 50) + 1:
            x, y, width, height, _ = stats[label]
            box = np.s_[y:y + height, x:x + width]
            distance = float(np.median(depth[box][labels[box] == label])) * 0.001
            right = (float(centers[label, 0]) - cx) * distance / fx
            membership = None if inside is None else bool(inside[label])
            blobs.append((right, distance, membership))
        return blobs

    def update(self, depth, stamp, *, fx, fy, cx, cy, command=None):
        """Read uint16 millimetres at stamp (seconds), with rectified intrinsics in pixels.

        command is the current forward speed (m/s) and left yaw rate (rad/s).
        Missing commands still allow tracking. An empty observation, changed
        projection or gap longer than half a second starts fresh tracks.
        """
        if depth.ndim != 2 or depth.dtype != np.uint16 or not depth.size:
            raise ValueError("Expected a nonempty uint16 depth image.")
        if not all(map(math.isfinite, (fx, fy, cx, cy, stamp))) or min(fx, fy) <= 0:
            raise ValueError("Expected finite calibration and timestamp with positive focal lengths.")
        if self._stamp is not None and stamp <= self._stamp:
            raise ValueError("Depth frames must arrive in increasing timestamp order.")
        projection = (depth.shape, fx, fy, cx, cy)
        dt = 0 if self._stamp is None else stamp - self._stamp
        valid = depth >= 100
        blobs = self._observations(depth, valid, fx, fy, cx, cy, command)
        matches = {}
        if projection == self._projection and dt <= 0.5:
            # Nearest neighbours in the camera's ground plane. Each previous
            # observation can continue at most one track in the current frame.
            pairs = []
            for i, (x, z, _) in enumerate(blobs):
                for previous_index, old in enumerate(self._previous):
                    distance = math.hypot(x - old.right_m, z - old.depth_m)
                    if distance <= 0.04 + 1.5 * dt:
                        pairs.append((distance, i, previous_index))
            used = set()
            for _, index, previous_index in sorted(pairs):
                if previous_index not in used and index not in matches:
                    matches[index] = self._previous[previous_index]
                    used.add(previous_index)

        obstacles = []
        for i, (right, distance, membership) in enumerate(blobs):
            path = "unknown" if membership is None else ("inside" if membership else "outside")
            direction = "unknown"
            old = matches.get(i)
            if old is None:
                track_id = self._next_id
                self._next_id += 1
            else:
                track_id = old.id
                drift = math.atan2(right, distance) - math.atan2(old.right_m, old.depth_m)
                direction = "steady"
                if abs(drift) > math.radians(2) * dt:
                    direction = "right" if drift > 0 else "left"
                if membership is not None and old.path != "unknown":
                    was_inside = old.path in ("inside", "entered")
                    if membership != was_inside:
                        path = "entered" if membership else "exited"
            obstacles.append(Obstacle(track_id, right, distance, direction, path))
        self._previous = obstacles
        self._stamp = stamp
        self._projection = projection
        return Reading(bool(valid.any()), list(obstacles))
