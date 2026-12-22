# Obstacle2: Metric Bird's-Eye View Obstacle Segmentation

`obstacle2` turns each rectified RealSense depth frame into a list of **distinct physical obstacles** with their 3D position and size in meters, published as JSON on `/franco/obstacles`.

Unlike [obstacle.py](franco_perception/obstacle.py) (which checks one fixed 2D pixel box and publishes a single `true`/`false` stop flag), `obstacle2` projects depth points onto a top-down floor map so objects at different depths stay separate instead of merging in 2D image space. Every frame is processed independently—no RGB image, no YOLO, no `/franco/cmd_vel`, and no trajectory assumptions.

## Why Bird's-Eye View (top-down)?

In a front-facing depth image, a close box (`0.60 m`) directly in front of a wall (`1.50 m`) overlaps the wall's silhouette. Projecting points onto a flat top-down `(X, Z)` floor grid separates them by the empty floor space between them:

```text
         Z (forward)
         ▲
  1.50 m │   ████████████████████   ← wall (obstacle 2)
         │
         │         (empty floor)
         │
  0.60 m │         ████             ← box (obstacle 1)
         │
  0.00 m └──────────📷────────────► X (left / right)
                  camera
```

## Coordinate frame

- **`X` (`left_m`, `right_m`, `center_x_m`)**: lateral meters in the camera optical frame (`-` left, `+` right).
- **`Z` (`nearest_m`, `farthest_m`, `depth_m`)**: horizontal distance forward along the floor from the camera optical center.
- **`height` (`min_height_m`, `max_height_m`)**: vertical meters upward from the floor plane, corrected for `camera_height_m` and downward tilt `camera_pitch_deg` (`+` tilts toward the floor).

## Pipeline ([obstacle2.py](franco_perception/obstacle2.py))

1. **Subsample & range filter.** Reads a `16UC1` depth image (millimeters, `0` = missing), decimates by `pixel_stride`, drops readings below `min_depth_m` or past the pitch-adjusted optical depth limit, and records `has_valid_depth` / `valid_depth_ratio`.
2. **3D back-projection & vertical collision band.** Projects valid pixels with `CameraInfo` intrinsics `(fx, fy, cx, cy)` into level ground coordinates `(X, Z, height)` and keeps only points inside `[min_depth_m, max_depth_m]` and `[min_height_m, max_height_m]`. This removes both the floor and overhead clearance.
3. **Metric BEV occupancy grid.** Bins surviving points into `cell_size_m × cell_size_m` cells on the `(X, Z)` plane. Cells with fewer than `min_cell_points` hits are discarded to reject sparse RealSense flying pixels and edge noise.
4. **Exact Euclidean clustering.** Groups occupied BEV cells whose centers are within `cluster_distance_m` (4-connected when `< √2` cells, 8-connected when `< 2` cells, and exact Euclidean Union-Find merge beyond 2 cells). Clusters with fewer than `min_cluster_cells` are dropped.
5. **Obstacle bounds.** Computes each cluster's metric bounds and full-resolution pixel box `bbox_px`, filters out clusters narrower than `min_obstacle_width_m`, and sorts closest-first (`nearest_m`, then `center_x_m`).

## Output (`/franco/obstacles`)

Published as `std_msgs/String` JSON by [obstacle2_node.py](franco_perception/obstacle2_node.py):

```json
{
  "frame_id": "camera_depth_optical_frame",
  "stamp_sec": 1734900000,
  "stamp_nanosec": 123456789,
  "has_valid_depth": true,
  "valid_depth_ratio": 0.8421,
  "obstacles": [
    {
      "nearest_m": 0.60,
      "farthest_m": 0.63,
      "depth_m": 0.61,
      "left_m": -0.15,
      "right_m": 0.15,
      "center_x_m": 0.00,
      "width_m": 0.30,
      "min_height_m": 0.05,
      "max_height_m": 0.34,
      "cell_count": 6,
      "pixel_count": 412,
      "bbox_px": [260, 196, 380, 318]
    }
  ]
}
```

## Running on the bench

With the RealSense streaming depth and the workspace sourced, run with [config/obstacle2.yaml](config/obstacle2.yaml) (or override individual values with `-p`):

```bash
ros2 run franco_perception obstacle2 --ros-args --params-file \
  "$(ros2 pkg prefix franco_perception)/share/franco_perception/config/obstacle2.yaml"
```

Inspect output and diagnostics in another sourced shell:

```bash
ros2 topic echo /franco/obstacles
ros2 topic echo /diagnostics
```

## Parameters

[obstacle2.py](franco_perception/obstacle2.py) has no hidden defaults—every threshold must be passed explicitly via `SegmentationConfig`. Defaults live in [config/obstacle2.yaml](config/obstacle2.yaml) and are validated and logged by [obstacle2_node.py](franco_perception/obstacle2_node.py) at startup.

| ROS parameter | Profile value | Meaning |
| --- | --- | --- |
| `depth_topic` | `camera/camera/depth/image_rect_raw` | Rectified `16UC1` depth image topic (mm). |
| `camera_info_topic` | `camera/camera/depth/camera_info` | Matching depth `CameraInfo` topic. |
| `obstacles_topic` | `franco/obstacles` | Output JSON topic (`std_msgs/String`). |
| `result_timeout` | `2.0` s | Max accepted frame age before diagnostics warn. |
| `min_depth_m` | `0.25` m | Minimum trusted RealSense depth distance. |
| `max_depth_m` | `2.50` m | Maximum forward distance segmented. |
| `camera_height_m` | `0.25` m | Depth optical center height above the floor. |
| `camera_pitch_deg` | `0.0` deg | Downward camera tilt (`+` tilts toward floor). |
| `min_height_m` | `0.05` m | Floor exclusion margin above ground plane. |
| `max_height_m` | `0.60` m | Robot clearance ceiling; higher points are ignored. |
| `cell_size_m` | `0.05` m | Side length of each BEV `(X, Z)` cell. |
| `min_cell_points` | `4` | Minimum valid pixels to mark a BEV cell occupied. |
| `cluster_distance_m` | `0.10` m | Max Euclidean distance between cell centers in one obstacle. |
| `min_cluster_cells` | `2` | Minimum occupied BEV cells to emit an obstacle. |
| `min_obstacle_width_m` | `0.04` m | Minimum lateral width to emit an obstacle. |
| `pixel_stride` | `2` | Integer sampling stride (`1` = 640×480, `2` = 320×240). |

## Diagnostics & limits

- **Health (`/diagnostics` as `franco_obstacle2`):** Missing or mismatched `CameraInfo`, stale/future timestamps, or frames with `has_valid_depth = false` report `WARN` (never silently reported as clear). Wrong encodings or decoding failures report `ERROR`.
- **Assumptions:** Floor removal assumes a locally flat floor and accurate `camera_height_m` / `camera_pitch_deg`. Obstacles are segmented per frame with no cross-frame tracking or velocity estimation.
