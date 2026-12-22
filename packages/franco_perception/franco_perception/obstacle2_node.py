# ROS 2 node for BEV depth obstacle segmentation (franco_obstacle2).
#
# Subscribes to rectified 16UC1 depth + matching CameraInfo, publishes JSON
# obstacle geometry on franco/obstacles, and reports health on /diagnostics.

from __future__ import annotations

from dataclasses import asdict
import json
import math
import threading

from cv_bridge import CvBridge, CvBridgeError
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from franco_diagnostics.health import is_fresh
from franco_diagnostics.runtime import spin_until_shutdown
from franco_perception.obstacle2 import (
    Intrinsics,
    Obstacle2Health,
    SegmentationConfig,
    segment_obstacles,
)


class Obstacle2Node(Node):
    """ROS 2 wrapper around stateless BEV depth obstacle segmentation."""

    def __init__(self, **kwargs) -> None:
        super().__init__("franco_obstacle2", **kwargs)

        depth_topic = str(self.declare_parameter("depth_topic", "camera/camera/depth/image_rect_raw").value)
        info_topic = str(self.declare_parameter("camera_info_topic", "camera/camera/depth/camera_info").value)
        obstacles_topic = str(self.declare_parameter("obstacles_topic", "franco/obstacles").value)
        self._timeout = float(self.declare_parameter("result_timeout", 2.0).value)
        if not math.isfinite(self._timeout) or self._timeout <= 0.0:
            raise ValueError("result_timeout must be finite and positive.")

        self._config = SegmentationConfig(
            min_depth_m=float(self.declare_parameter("min_depth_m", 0.25).value),
            max_depth_m=float(self.declare_parameter("max_depth_m", 2.50).value),
            camera_height_m=float(self.declare_parameter("camera_height_m", 0.25).value),
            camera_pitch_deg=float(self.declare_parameter("camera_pitch_deg", 0.0).value),
            min_height_m=float(self.declare_parameter("min_height_m", 0.05).value),
            max_height_m=float(self.declare_parameter("max_height_m", 0.60).value),
            cell_size_m=float(self.declare_parameter("cell_size_m", 0.05).value),
            min_cell_points=int(self.declare_parameter("min_cell_points", 4).value),
            cluster_distance_m=float(self.declare_parameter("cluster_distance_m", 0.10).value),
            min_cluster_cells=int(self.declare_parameter("min_cluster_cells", 2).value),
            min_obstacle_width_m=float(self.declare_parameter("min_obstacle_width_m", 0.04).value),
            pixel_stride=int(self.declare_parameter("pixel_stride", 2).value),
        )

        self._bridge = CvBridge()
        self._lock = threading.Lock()
        self._info: CameraInfo | None = None
        self._health = Obstacle2Health()

        self._publisher = self.create_publisher(String, obstacles_topic, 10)
        self._status_publisher = self.create_publisher(DiagnosticArray, "diagnostics", 10)
        # Best effort accepts both best-effort and reliable sensor publishers.
        self.create_subscription(CameraInfo, info_topic, self._on_info, qos_profile_sensor_data)
        self.create_subscription(Image, depth_topic, self._on_depth, qos_profile_sensor_data)
        self.create_timer(1.0, self._publish_status)

        self.get_logger().info(
            "Obstacle2 listening on %s (info: %s) -> %s | config=%s"
            % (depth_topic, info_topic, obstacles_topic, json.dumps(asdict(self._config)))
        )

    def _on_info(self, msg: CameraInfo) -> None:
        self._info = msg

    def _on_depth(self, msg: Image) -> None:
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
        now = self.get_clock().now().nanoseconds / 1e9
        if not is_fresh(stamp, now, self._timeout):
            return

        info = self._info
        if info is None or info.header.frame_id != msg.header.frame_id or (info.width, info.height) != (msg.width, msg.height):
            with self._lock:
                self._health.waiting_for_info = True
            self.get_logger().warning("Waiting for matching depth CameraInfo.", throttle_duration_sec=2.0)
            return

        try:
            if msg.encoding != "16UC1":
                raise ValueError("Expected 16UC1 depth in millimeters; got %r." % msg.encoding)
            intrinsics = Intrinsics(fx=float(info.p[0]), fy=float(info.p[5]), cx=float(info.p[2]), cy=float(info.p[6]))
            depth = np.asarray(self._bridge.imgmsg_to_cv2(msg, desired_encoding="passthrough"))
            result = segment_obstacles(depth, intrinsics=intrinsics, config=self._config)
        except (ValueError, CvBridgeError, IndexError) as exc:
            self._record_error("Depth segmentation failed: %s" % exc)
            return

        with self._lock:
            self._health.error = None
            self._health.waiting_for_info = False
            self._health.result_stamp = stamp
            self._health.has_valid_depth = result.has_valid_depth
            self._health.obstacle_count = len(result.obstacles)
            self._health.nearest_m = result.obstacles[0].nearest_m if result.obstacles else None

        payload = {
            "frame_id": msg.header.frame_id,
            "stamp_sec": msg.header.stamp.sec,
            "stamp_nanosec": msg.header.stamp.nanosec,
            "has_valid_depth": result.has_valid_depth,
            "valid_depth_ratio": round(result.valid_depth_ratio, 4),
            "obstacles": [asdict(obs) for obs in result.obstacles],
        }
        self._publisher.publish(String(data=json.dumps(payload, allow_nan=False)))

    def _record_error(self, message: str) -> None:
        with self._lock:
            changed = self._health.error != message
            self._health.error = message
        if changed:
            self.get_logger().error(message)

    def _publish_status(self) -> None:
        """Own the franco_obstacle2 diagnostic status."""
        now = self.get_clock().now()
        with self._lock:
            level, message = self._health.status(now.nanoseconds / 1e9, self._timeout)
            count, nearest, has_valid = self._health.obstacle_count, self._health.nearest_m, self._health.has_valid_depth

        status = DiagnosticStatus()
        status.name = "franco_obstacle2"
        status.level = (DiagnosticStatus.OK, DiagnosticStatus.WARN, DiagnosticStatus.ERROR)[level]
        status.message = message
        status.values = [
            KeyValue(key="obstacle_count", value=str(count)),
            KeyValue(key="has_valid_depth", value=str(has_valid).lower()),
            KeyValue(key="min_depth_m", value=f"{self._config.min_depth_m:.3f}"),
            KeyValue(key="max_depth_m", value=f"{self._config.max_depth_m:.3f}"),
            KeyValue(key="min_height_m", value=f"{self._config.min_height_m:.3f}"),
            KeyValue(key="max_height_m", value=f"{self._config.max_height_m:.3f}"),
            KeyValue(key="cell_size_m", value=f"{self._config.cell_size_m:.3f}"),
            KeyValue(key="cluster_distance_m", value=f"{self._config.cluster_distance_m:.3f}"),
        ]
        if nearest is not None:
            status.values.append(KeyValue(key="nearest_m", value=f"{nearest:.3f}"))

        array = DiagnosticArray()
        array.header.stamp = now.to_msg()
        array.status = [status]
        self._status_publisher.publish(array)


def main() -> None:
    """Start the obstacle2 segmentation node and spin until asked to stop."""
    rclpy.init()
    spin_until_shutdown(Obstacle2Node())


if __name__ == "__main__":
    main()
