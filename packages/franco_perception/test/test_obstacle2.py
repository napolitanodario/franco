import unittest

import numpy as np

from franco_perception import obstacle2


def scene(*columns):
    """Poles at 80 cm against a background at two metres."""
    depth = np.full((60, 160), 2000, dtype=np.uint16)
    for column in columns:
        depth[10:30, column - 2:column + 3] = 800
    return depth


class RelativeMotionTests(unittest.TestCase):
    def setUp(self):
        self.tracker = obstacle2.ObstacleTracker(corridor_width_m=0.20)

    def read(self, stamp, depth, command=(0.5, 0.0)):
        return self.tracker.update(depth, stamp, fx=100, fy=100, cx=80, cy=30, command=command)

    def test_tree_drifts_right_as_the_robot_turns_left(self):
        first, = self.read(1.0, scene(80)).obstacles
        second, = self.read(1.1, scene(90), (0.5, 0.5)).obstacles
        self.assertEqual((first.direction, first.path), ("unknown", "inside"))
        self.assertEqual((second.id, second.direction, second.path), (first.id, "right", "exited"))
        self.assertAlmostEqual(second.depth_m, 0.8)

    def test_crossing_and_turning_are_independent(self):
        self.read(1.0, scene(104))
        closer, = self.read(1.1, scene(93)).obstacles
        self.assertEqual((closer.direction, closer.path), ("left", "entered"))
        # The edge already overlaps the corridor although the centroid is outside.
        self.assertGreater(closer.right_m, 0.10)
        turned, = self.read(1.2, scene(93), (0.5, 0.5)).obstacles
        self.assertEqual((turned.direction, turned.path), ("steady", "exited"))

    def test_mirrored_turns_follow_the_command_sign(self):
        left, right = self.read(1.0, scene(32, 128), (0.5, 0.5)).obstacles
        self.assertEqual((left.path, right.path), ("inside", "outside"))
        left2, right2 = self.read(1.1, scene(32, 128), (0.5, -0.5)).obstacles
        self.assertEqual((left2.id, right2.id), (left.id, right.id))
        self.assertEqual((left2.path, right2.path), ("exited", "entered"))

    def test_missing_or_non_forward_command_preserves_visual_tracking(self):
        self.read(1.0, scene(80))
        for i, command in enumerate([None, (0, 0), (0, 0.5), (-0.3, 0)], 1):
            obs, = self.read(1.0 + i / 10, scene(80 + i * 2), command).obstacles
            self.assertEqual((obs.direction, obs.path), ("right", "unknown"))
        obs, = self.read(1.5, scene(90)).obstacles
        self.assertEqual(obs.path, "inside")

    def test_missing_depth_and_time_gap_do_not_create_motion(self):
        first, = self.read(1.0, scene(80)).obstacles
        empty = self.read(1.1, np.zeros((60, 160), dtype=np.uint16))
        self.assertFalse(empty.has_depth)
        new, = self.read(1.2, scene(85)).obstacles
        self.assertNotEqual(new.id, first.id)
        after_gap, = self.read(3.0, scene(88)).obstacles
        self.assertEqual((new.direction, after_gap.direction), ("unknown", "unknown"))

    def test_floor_and_isolated_speckles_do_not_form_obstacles(self):
        depth = np.full((80, 160), 2000, dtype=np.uint16)
        # At z=0.8 m the floor is 31.25 pixels below the optical centre
        # for a level camera 0.25 m high and fy=100.
        depth[61:70, 20:140] = 800
        depth[15:17, 12:14] = 300
        reading = self.read(1.0, depth)
        self.assertTrue(reading.has_depth)
        self.assertFalse(reading.obstacles)
