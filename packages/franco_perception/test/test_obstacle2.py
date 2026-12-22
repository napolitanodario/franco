import math
import time
import unittest

import numpy as np
import yaml
from pathlib import Path

from franco_perception.obstacle2 import (
    Intrinsics,
    Obstacle2Health,
    SegmentationConfig,
    segment_obstacles,
)


INTRINSICS_640 = Intrinsics(fx=600.0, fy=600.0, cx=320.0, cy=240.0)


def make_config(**overrides) -> SegmentationConfig:
    params = dict(
        min_depth_m=0.25,
        max_depth_m=2.50,
        camera_height_m=0.25,
        camera_pitch_deg=0.0,
        min_height_m=0.05,
        max_height_m=0.60,
        cell_size_m=0.05,
        min_cell_points=4,
        cluster_distance_m=0.10,
        min_cluster_cells=2,
        min_obstacle_width_m=0.04,
        pixel_stride=1,
    )
    params.update(overrides)
    return SegmentationConfig(**params)


def render_box(
    depth: np.ndarray,
    intrinsics: Intrinsics,
    *,
    z_m: float,
    x_min_m: float,
    x_max_m: float,
    h_min_m: float,
    h_max_m: float,
    camera_height_m: float = 0.25,
    camera_pitch_deg: float = 0.0,
) -> None:
    """Paint a front-facing vertical rectangle at exact level-ground coordinates."""
    height_px, width_px = depth.shape
    rows, cols = np.indices((height_px, width_px), dtype=np.float64)
    pitch = math.radians(camera_pitch_deg)
    cos_p, sin_p = math.cos(pitch), math.sin(pitch)

    # Ray directions in level frame:
    # dir_opt = ((u - cx)/fx, (v - cy)/fy, 1)
    # z_ground = t * (cos_p - dir_y * sin_p)  =>  t = z_m / (cos_p - dir_y * sin_p)
    dir_x = (cols - intrinsics.cx) / intrinsics.fx
    dir_y = (rows - intrinsics.cy) / intrinsics.fy
    denom = cos_p - dir_y * sin_p
    valid = denom > 1e-6
    z_opt = np.where(valid, z_m / np.where(valid, denom, 1.0), np.inf)
    x_world = dir_x * z_opt
    y_opt = dir_y * z_opt
    h_world = camera_height_m - (y_opt * cos_p + z_opt * sin_p)

    hit = (
        valid
        & (z_opt > 0.05)
        & (x_world >= x_min_m)
        & (x_world <= x_max_m)
        & (h_world >= h_min_m)
        & (h_world <= h_max_m)
    )
    z_mm = np.where(hit, np.round(np.where(hit, z_opt, 0.0) * 1000.0), 0.0).astype(np.uint16)
    closer = hit & ((depth == 0) | (z_mm < depth))
    depth[closer] = z_mm[closer]


def render_floor(
    depth: np.ndarray,
    intrinsics: Intrinsics,
    *,
    camera_height_m: float = 0.25,
    camera_pitch_deg: float = 0.0,
    max_z_m: float = 4.0,
) -> None:
    """Paint a flat ground plane at h = 0.0 m with exact pitch projection."""
    height_px, width_px = depth.shape
    rows, cols = np.indices((height_px, width_px), dtype=np.float64)
    pitch = math.radians(camera_pitch_deg)
    cos_p, sin_p = math.cos(pitch), math.sin(pitch)

    dir_y = (rows - intrinsics.cy) / intrinsics.fy
    # h = camera_height - z_opt * (dir_y * cos_p + sin_p) = 0
    denom = dir_y * cos_p + sin_p
    valid = denom > 1e-6
    z_opt = np.where(valid, camera_height_m / np.where(valid, denom, 1.0), np.inf)
    z_ground = z_opt * (cos_p - dir_y * sin_p)
    hit = valid & (z_ground > 0.10) & (z_ground <= max_z_m) & (z_opt < 60.0)
    z_mm = np.where(hit, np.round(np.where(hit, z_opt, 0.0) * 1000.0), 0.0).astype(np.uint16)
    closer = hit & ((depth == 0) | (z_mm < depth))
    depth[closer] = z_mm[closer]


class SegmentationTests(unittest.TestCase):
    def test_low_box_in_front_of_continuous_wall_stays_two_obstacles(self):
        """Overlapping 2D silhouettes at different depths must not merge in BEV."""
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640)
        # Background wall at 1.50 m spanning [-0.80, +0.80] m, visible above the low box.
        render_box(depth, INTRINSICS_640, z_m=1.50, x_min_m=-0.80, x_max_m=0.80, h_min_m=0.0, h_max_m=0.60)
        # Low box directly in front of the wall at 0.60 m (top at 0.34 m => shadow reaches 0.475 m < 0.60 m).
        render_box(depth, INTRINSICS_640, z_m=0.60, x_min_m=-0.15, x_max_m=0.15, h_min_m=0.0, h_max_m=0.34)

        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config())
        self.assertTrue(result.has_valid_depth)
        self.assertEqual(len(result.obstacles), 2)

        box, wall = result.obstacles
        self.assertAlmostEqual(box.nearest_m, 0.60, delta=0.01)
        self.assertAlmostEqual(box.left_m, -0.15, delta=0.02)
        self.assertAlmostEqual(box.right_m, 0.15, delta=0.02)
        self.assertAlmostEqual(box.width_m, 0.30, delta=0.03)
        self.assertAlmostEqual(box.max_height_m, 0.34, delta=0.02)

        self.assertAlmostEqual(wall.nearest_m, 1.50, delta=0.01)
        self.assertGreater(wall.width_m, 1.40)

    def test_tall_chair_occluding_wall_separates_chair_from_both_wall_wings(self):
        """A tall foreground obstacle splits the occluded background wall into two wings and never merges."""
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640)
        render_box(depth, INTRINSICS_640, z_m=1.50, x_min_m=-0.80, x_max_m=0.80, h_min_m=0.0, h_max_m=0.90)
        render_box(depth, INTRINSICS_640, z_m=0.60, x_min_m=-0.15, x_max_m=0.15, h_min_m=0.0, h_max_m=0.50)

        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config())
        self.assertTrue(result.has_valid_depth)
        self.assertEqual(len(result.obstacles), 3)

        chair, left_wall, right_wall = result.obstacles
        self.assertAlmostEqual(chair.nearest_m, 0.60, delta=0.01)
        self.assertAlmostEqual(chair.width_m, 0.30, delta=0.03)
        self.assertAlmostEqual(chair.max_height_m, 0.50, delta=0.02)
        self.assertAlmostEqual(left_wall.nearest_m, 1.50, delta=0.01)
        self.assertLess(left_wall.right_m, -0.30)
        self.assertAlmostEqual(right_wall.nearest_m, 1.50, delta=0.01)
        self.assertGreater(right_wall.left_m, 0.30)

    def test_floor_and_overhead_obstacles_are_excluded(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640)
        # Low bump (3 cm tall, below min_height_m = 0.05)
        render_box(depth, INTRINSICS_640, z_m=0.80, x_min_m=-0.20, x_max_m=0.20, h_min_m=0.0, h_max_m=0.03)
        # Overhead table/branch (0.70 m to 1.00 m high, above max_height_m = 0.60)
        render_box(depth, INTRINSICS_640, z_m=1.00, x_min_m=-0.40, x_max_m=0.40, h_min_m=0.70, h_max_m=1.00)

        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config())
        self.assertTrue(result.has_valid_depth)
        self.assertGreater(result.valid_depth_ratio, 0.2)
        self.assertEqual(result.obstacles, [])

    def test_pitched_camera_filters_floor_and_preserves_exact_horizontal_distance(self):
        pitch_deg = 18.0
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640, camera_height_m=0.30, camera_pitch_deg=pitch_deg)
        render_box(
            depth,
            INTRINSICS_640,
            z_m=1.20,
            x_min_m=-0.20,
            x_max_m=0.10,
            h_min_m=0.0,
            h_max_m=0.35,
            camera_height_m=0.30,
            camera_pitch_deg=pitch_deg,
        )

        # With exact pitch configured, only the box is detected at exact 1.20 m horizontal distance.
        cfg = make_config(camera_height_m=0.30, camera_pitch_deg=pitch_deg)
        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=cfg)
        self.assertEqual(len(result.obstacles), 1)
        obs = result.obstacles[0]
        self.assertAlmostEqual(obs.nearest_m, 1.20, delta=0.015)
        self.assertAlmostEqual(obs.farthest_m, 1.20, delta=0.015)
        self.assertAlmostEqual(obs.left_m, -0.20, delta=0.02)
        self.assertAlmostEqual(obs.right_m, 0.10, delta=0.02)
        self.assertAlmostEqual(obs.max_height_m, 0.35, delta=0.02)

    def test_pitched_camera_wall_right_at_max_depth_is_not_clipped(self):
        pitch_deg = 20.0
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_box(
            depth,
            INTRINSICS_640,
            z_m=1.98,
            x_min_m=-0.20,
            x_max_m=0.20,
            h_min_m=0.06,
            h_max_m=0.50,
            camera_height_m=0.40,
            camera_pitch_deg=pitch_deg,
        )
        cfg = make_config(
            max_depth_m=2.00,
            camera_height_m=0.40,
            camera_pitch_deg=pitch_deg,
        )
        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=cfg)
        self.assertEqual(len(result.obstacles), 1)
        self.assertAlmostEqual(result.obstacles[0].nearest_m, 1.98, delta=0.02)
        self.assertLessEqual(result.obstacles[0].farthest_m, 2.00)

    def test_cluster_distance_separates_or_merges_precisely(self):
        """Two poles separated by 12 cm empty gap (17 cm center-to-center) respond to cluster_distance_m."""
        depth = np.zeros((480, 640), dtype=np.uint16)
        # Left pole [-0.20, -0.06], right pole [+0.06, +0.20] => 12 cm clear gap between edges
        render_box(depth, INTRINSICS_640, z_m=1.00, x_min_m=-0.20, x_max_m=-0.06, h_min_m=0.08, h_max_m=0.45)
        render_box(depth, INTRINSICS_640, z_m=1.00, x_min_m=0.06, x_max_m=0.20, h_min_m=0.08, h_max_m=0.45)

        # With cluster_distance_m = 0.10 m (bridges <= 1 empty 5 cm cell), 12 cm gap stays 2 obstacles.
        separate = segment_obstacles(
            depth,
            intrinsics=INTRINSICS_640,
            config=make_config(cell_size_m=0.05, cluster_distance_m=0.10),
        )
        self.assertEqual(len(separate.obstacles), 2)

        # With cluster_distance_m = 0.20 m, the 12 cm gap merges into 1 obstacle.
        merged = segment_obstacles(
            depth,
            intrinsics=INTRINSICS_640,
            config=make_config(cell_size_m=0.05, cluster_distance_m=0.20),
        )
        self.assertEqual(len(merged.obstacles), 1)
        self.assertAlmostEqual(merged.obstacles[0].width_m, 0.40, delta=0.03)

    def test_sparse_realsense_flying_pixels_do_not_bridge_foreground_and_background(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_box(depth, INTRINSICS_640, z_m=0.60, x_min_m=-0.12, x_max_m=0.12, h_min_m=0.08, h_max_m=0.34)
        render_box(depth, INTRINSICS_640, z_m=1.40, x_min_m=-0.50, x_max_m=0.50, h_min_m=0.08, h_max_m=0.58)

        # Inject sparse intermediate "flying pixels" (1-2 hits per cell) between 0.65 m and 1.35 m
        for i, z_mm in enumerate(range(650, 1360, 50)):
            depth[220 + (i % 5), 320 + (i % 3)] = z_mm

        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config(min_cell_points=4))
        self.assertEqual(len(result.obstacles), 2)
        self.assertAlmostEqual(result.obstacles[0].nearest_m, 0.60, delta=0.015)
        self.assertAlmostEqual(result.obstacles[1].nearest_m, 1.40, delta=0.015)

    def test_stride_2_matches_full_resolution_geometry_and_original_bbox_coords(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_box(depth, INTRINSICS_640, z_m=0.90, x_min_m=0.10, x_max_m=0.35, h_min_m=0.08, h_max_m=0.45)

        full = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config(pixel_stride=1, min_cell_points=4))
        half = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config(pixel_stride=2, min_cell_points=2))

        self.assertEqual(len(full.obstacles), 1)
        self.assertEqual(len(half.obstacles), 1)
        f, h = full.obstacles[0], half.obstacles[0]
        self.assertAlmostEqual(f.nearest_m, h.nearest_m, delta=0.01)
        self.assertAlmostEqual(f.left_m, h.left_m, delta=0.02)
        self.assertAlmostEqual(f.right_m, h.right_m, delta=0.02)
        # Pixel bbox must stay in full 640x480 coordinates (not halved!)
        for f_coord, h_coord in zip(f.bbox_px, h.bbox_px):
            self.assertAlmostEqual(f_coord, h_coord, delta=4)

    def test_obstacles_are_sorted_closest_first(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_box(depth, INTRINSICS_640, z_m=2.00, x_min_m=-0.70, x_max_m=-0.40, h_min_m=0.08, h_max_m=0.45)
        render_box(depth, INTRINSICS_640, z_m=0.75, x_min_m=0.15, x_max_m=0.35, h_min_m=0.08, h_max_m=0.45)
        render_box(depth, INTRINSICS_640, z_m=1.30, x_min_m=-0.20, x_max_m=0.00, h_min_m=0.08, h_max_m=0.45)

        result = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config())
        distances = [obs.nearest_m for obs in result.obstacles]
        self.assertEqual(len(distances), 3)
        self.assertEqual(distances, sorted(distances))
        self.assertAlmostEqual(distances[0], 0.75, delta=0.02)
        self.assertAlmostEqual(distances[1], 1.30, delta=0.02)
        self.assertAlmostEqual(distances[2], 2.00, delta=0.02)

    def test_blind_frame_vs_clear_far_room(self):
        blind = segment_obstacles(
            np.zeros((480, 640), dtype=np.uint16),
            intrinsics=INTRINSICS_640,
            config=make_config(),
        )
        self.assertFalse(blind.has_valid_depth)
        self.assertEqual(blind.valid_depth_ratio, 0.0)
        self.assertEqual(blind.obstacles, [])

        # All readings valid at 4.0 m (beyond max_depth_m = 2.5 m) -> valid sensor, clear path!
        far_room = segment_obstacles(
            np.full((480, 640), 4000, dtype=np.uint16),
            intrinsics=INTRINSICS_640,
            config=make_config(),
        )
        self.assertTrue(far_room.has_valid_depth)
        self.assertAlmostEqual(far_room.valid_depth_ratio, 1.0)
        self.assertEqual(far_room.obstacles, [])

    def test_min_depth_boundary_avoids_float_rounding_off_by_one(self):
        # 0.14 * 1000.0 is 140.00000000000003 in IEEE-754; 140 mm must still count as valid.
        depth = np.full((20, 20), 140, dtype=np.uint16)
        cfg = make_config(min_depth_m=0.14, max_depth_m=1.00)
        res = segment_obstacles(depth, intrinsics=Intrinsics(100.0, 100.0, 10.0, 10.0), config=cfg)
        self.assertTrue(res.has_valid_depth)

    def test_min_obstacle_width_filter(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        # Thin 6 cm pole vs wide 30 cm box
        render_box(depth, INTRINSICS_640, z_m=1.00, x_min_m=-0.30, x_max_m=-0.24, h_min_m=0.08, h_max_m=0.45)
        render_box(depth, INTRINSICS_640, z_m=1.00, x_min_m=0.10, x_max_m=0.40, h_min_m=0.08, h_max_m=0.45)

        strict = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=make_config(min_obstacle_width_m=0.10))
        self.assertEqual(len(strict.obstacles), 1)
        self.assertAlmostEqual(strict.obstacles[0].width_m, 0.30, delta=0.03)

    def test_invalid_inputs_and_configs_fail_explicitly(self):
        with self.assertRaises(ValueError):
            Intrinsics(fx=0.0, fy=600.0, cx=320.0, cy=240.0)
        with self.assertRaises(ValueError):
            Intrinsics(fx=math.nan, fy=600.0, cx=320.0, cy=240.0)
        with self.assertRaises(ValueError):
            make_config(min_depth_m=1.5, max_depth_m=1.0)
        with self.assertRaises(ValueError):
            make_config(min_height_m=0.70, max_height_m=0.50)
        with self.assertRaises(ValueError):
            make_config(camera_pitch_deg=95.0)
        with self.assertRaises(ValueError):
            make_config(cell_size_m=0.05, cluster_distance_m=0.02)
        with self.assertRaises(ValueError):
            make_config(pixel_stride=0)
        with self.assertRaises(ValueError):
            make_config(min_cell_points=True)

        cfg = make_config()
        with self.assertRaises(ValueError):
            segment_obstacles(np.zeros((10, 10), dtype=np.float32), intrinsics=INTRINSICS_640, config=cfg)
        with self.assertRaises(ValueError):
            segment_obstacles(np.zeros((10, 10, 3), dtype=np.uint16), intrinsics=INTRINSICS_640, config=cfg)
        with self.assertRaises(ValueError):
            segment_obstacles(np.zeros((0, 10), dtype=np.uint16), intrinsics=INTRINSICS_640, config=cfg)

    def test_yaml_profile_loads_directly_into_segmentation_config(self):
        yaml_path = Path(__file__).resolve().parents[1] / "config" / "obstacle2.yaml"
        data = yaml.safe_load(yaml_path.read_text())
        params = data["franco_obstacle2"]["ros__parameters"]
        cfg = SegmentationConfig(
            min_depth_m=params["min_depth_m"],
            max_depth_m=params["max_depth_m"],
            camera_height_m=params["camera_height_m"],
            camera_pitch_deg=params["camera_pitch_deg"],
            min_height_m=params["min_height_m"],
            max_height_m=params["max_height_m"],
            cell_size_m=params["cell_size_m"],
            min_cell_points=params["min_cell_points"],
            cluster_distance_m=params["cluster_distance_m"],
            min_cluster_cells=params["min_cluster_cells"],
            min_obstacle_width_m=params["min_obstacle_width_m"],
            pixel_stride=params["pixel_stride"],
        )
        self.assertGreater(cfg.max_depth_m, cfg.min_depth_m)

    def test_health_state_machine(self):
        health = Obstacle2Health()
        self.assertEqual(health.status(10.0, 2.0)[0], 1)
        health.waiting_for_info = False
        self.assertEqual(health.status(10.0, 2.0)[0], 1)
        health.result_stamp = 9.5
        self.assertEqual(health.status(10.0, 2.0)[0], 1)
        health.has_valid_depth = True
        level, msg = health.status(10.0, 2.0)
        self.assertEqual(level, 0)
        self.assertIn("Clear", msg)
        health.obstacle_count = 2
        health.nearest_m = 0.62
        level, msg = health.status(10.0, 2.0)
        self.assertEqual(level, 0)
        self.assertIn("0.62", msg)
        # Stale frame -> WARN
        self.assertEqual(health.status(15.0, 2.0)[0], 1)
        # Error overrides everything -> ERROR
        health.error = "bad encoding"
        self.assertEqual(health.status(10.0, 2.0), (2, "bad encoding"))

    def test_realistic_d415_noise_dropouts_and_angled_corridor_wall(self):
        """Simulate D415 z^2 noise, 8% depth=0 dropouts, flying pixels, and a slanted wall."""
        rng = np.random.default_rng(42)
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640)

        # Slanted left corridor wall from z=0.70 m to z=1.90 m inside left FOV (x in [-0.35, -0.25])
        for step in range(25):
            z_slice = 0.70 + step * 0.05
            render_box(
                depth,
                INTRINSICS_640,
                z_m=z_slice,
                x_min_m=-0.35,
                x_max_m=-0.25,
                h_min_m=0.0,
                h_max_m=0.55,
            )
        # Right pole at z=1.10 m, x in [0.15, 0.35]
        render_box(depth, INTRINSICS_640, z_m=1.10, x_min_m=0.15, x_max_m=0.35, h_min_m=0.0, h_max_m=0.50)
        # Overhead overhanging beam above robot height (ignored)
        render_box(depth, INTRINSICS_640, z_m=0.85, x_min_m=-0.40, x_max_m=0.40, h_min_m=0.72, h_max_m=0.95)

        # Add D415-like quadratic stereo noise (sigma ~ 0.01 * z^2) and 8% random zero dropouts
        nonzero = depth > 0
        z_m = depth[nonzero].astype(np.float64) * 0.001
        noise_mm = rng.normal(0.0, 10.0 * (z_m ** 2))
        noisy = np.clip(np.round(depth[nonzero].astype(np.float64) + noise_mm), 1, 65535).astype(np.uint16)
        depth[nonzero] = noisy
        depth[rng.random(depth.shape) < 0.08] = 0

        # Add 60 random flying pixels across the image
        fy = rng.integers(50, 380, size=60)
        fx = rng.integers(50, 590, size=60)
        depth[fy, fx] = rng.integers(350, 2200, size=60, dtype=np.uint16)

        result = segment_obstacles(
            depth,
            intrinsics=INTRINSICS_640,
            config=make_config(pixel_stride=2, min_cell_points=4, cluster_distance_m=0.10),
        )
        self.assertTrue(result.has_valid_depth)
        self.assertEqual(len(result.obstacles), 2)

        wall, pole = result.obstacles
        # Slanted wall starts near 0.70 m and stretches back to ~1.90 m as ONE obstacle
        # (at 1.90 m, 10*z^2 mm Gaussian stereo noise has sigma ~ 36 mm, so max reaches ~1.98 m).
        self.assertAlmostEqual(wall.nearest_m, 0.70, delta=0.03)
        self.assertAlmostEqual(wall.farthest_m, 1.90, delta=0.10)
        self.assertLess(wall.right_m, -0.18)
        # Separate pole on the right at ~1.10 m (median stays exact; min reflects ~3.5-sigma jitter)
        self.assertAlmostEqual(pole.depth_m, 1.10, delta=0.015)
        self.assertAlmostEqual(pole.nearest_m, 1.10, delta=0.05)
        self.assertAlmostEqual(pole.left_m, 0.15, delta=0.03)
        self.assertAlmostEqual(pole.right_m, 0.35, delta=0.03)

    def test_4_connectivity_vs_8_connectivity_on_diagonal_cells(self):
        """cluster_distance_m == cell_size_m uses 4-connectivity; sqrt(2)*cell_size merges diagonals."""
        from franco_perception.obstacle2 import _cluster_bev_grid

        diag = np.array([[1, 0], [0, 1]], dtype=np.uint8)
        n4, _ = _cluster_bev_grid(diag, cell_size_m=0.05, cluster_distance_m=0.05)
        n8, _ = _cluster_bev_grid(diag, cell_size_m=0.05, cluster_distance_m=0.08)
        # n includes background label 0 => 3 means 2 separate clusters, 2 means 1 merged cluster.
        self.assertEqual(n4, 3)
        self.assertEqual(n8, 2)

        # 2-cell diagonal jump (dx=2, dz=1 => sqrt(5)*0.05 = 0.1118 m)
        far_diag = np.array([[1, 0, 0], [0, 0, 1]], dtype=np.uint8)
        n_sep, _ = _cluster_bev_grid(far_diag, cell_size_m=0.05, cluster_distance_m=0.10)
        n_mrg, _ = _cluster_bev_grid(far_diag, cell_size_m=0.05, cluster_distance_m=0.12)
        self.assertEqual(n_sep, 3)
        self.assertEqual(n_mrg, 2)

    def test_segmentation_config_has_no_hidden_defaults(self):
        """Calling SegmentationConfig without explicit values must fail instead of falling back."""
        with self.assertRaises(TypeError):
            SegmentationConfig()  # type: ignore[call-arg]

    def test_yaml_profile_matches_all_node_declared_parameters(self):
        """Every parameter in config/obstacle2.yaml must be declared in obstacle2_node.py."""
        import re

        pkg_root = Path(__file__).resolve().parents[1]
        yaml_params = set(
            yaml.safe_load((pkg_root / "config" / "obstacle2.yaml").read_text())["franco_obstacle2"]["ros__parameters"]
        )
        node_src = (pkg_root / "franco_perception" / "obstacle2_node.py").read_text()
        declared = set(re.findall(r'declare_parameter\("([^"]+)"', node_src))
        self.assertEqual(yaml_params, declared)

    def test_full_640x480_frame_performance_budget(self):
        depth = np.zeros((480, 640), dtype=np.uint16)
        render_floor(depth, INTRINSICS_640)
        render_box(depth, INTRINSICS_640, z_m=0.60, x_min_m=-0.15, x_max_m=0.15, h_min_m=0.0, h_max_m=0.34)
        render_box(depth, INTRINSICS_640, z_m=1.50, x_min_m=-0.80, x_max_m=0.80, h_min_m=0.0, h_max_m=0.60)

        cfg = make_config(pixel_stride=2, min_cell_points=4)
        # Warm-up
        segment_obstacles(depth, intrinsics=INTRINSICS_640, config=cfg)
        t0 = time.perf_counter()
        for _ in range(20):
            res = segment_obstacles(depth, intrinsics=INTRINSICS_640, config=cfg)
        avg_ms = (time.perf_counter() - t0) * 1000.0 / 20.0
        self.assertEqual(len(res.obstacles), 2)
        self.assertLess(avg_ms, 50.0)


if __name__ == "__main__":
    unittest.main()
