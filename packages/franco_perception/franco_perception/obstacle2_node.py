"""ROS adapter for the experimental camera-relative obstacle tracker."""

from collections import deque
from dataclasses import asdict
import json

from cv_bridge import CvBridge, CvBridgeError
from geometry_msgs.msg import Twist
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from franco_diagnostics.health import is_fresh
from franco_diagnostics.runtime import spin_until_shutdown
from franco_perception.obstacle2 import ObstacleTracker


class Obstacle2Node(Node):
    def __init__(self, **kwargs):
        super().__init__("franco_obstacle2", **kwargs)
        self._settings = {
            name: self.declare_parameter(name, default).value
            for name, default in (("range_m", 1.0), ("corridor_width_m", 0.40), ("camera_height_m", 0.25))
        }
        self._tracker = ObstacleTracker(**self._settings)
        self._bridge = CvBridge()
        self._info = None
        self._commands = deque(maxlen=128)
        self._publisher = self.create_publisher(String, "franco/obstacle_motion", 10)
        self.create_subscription(CameraInfo, "camera/camera/depth/camera_info", self._on_info, qos_profile_sensor_data)
        self.create_subscription(Image, "camera/camera/depth/image_rect_raw", self._on_depth, qos_profile_sensor_data)
        self.create_subscription(Twist, "franco/cmd_vel", self._on_command, 10)

    def _on_info(self, msg):
        if self._info is not None and msg.header.frame_id != self._info.header.frame_id:
            self._tracker = ObstacleTracker(**self._settings)
        self._info = msg

    def _on_command(self, msg):
        received = self.get_clock().now().nanoseconds / 1e9
        self._commands.append((received, (msg.linear.x, msg.angular.z)))

    def _on_depth(self, msg):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
        if not is_fresh(stamp, self.get_clock().now().nanoseconds / 1e9, 0.5):
            return
        info = self._info
        if (info is None or info.header.frame_id != msg.header.frame_id
                or (info.width, info.height) != (msg.width, msg.height)):
            self.get_logger().warning("Waiting for matching depth CameraInfo.", throttle_duration_sec=2.0)
            return
        # Twist has no header. Use the latest command received by exposure time.
        command = next((cmd for when, cmd in reversed(self._commands) if is_fresh(when, stamp, 0.5)), None)
        try:
            if msg.encoding != "16UC1":
                raise ValueError("Expected 16UC1 depth in millimetres.")
            depth = self._bridge.imgmsg_to_cv2(msg, desired_encoding="passthrough")
            reading = self._tracker.update(depth, stamp, fx=info.p[0], fy=info.p[5],
                                           cx=info.p[2], cy=info.p[6], command=command)
        except (ValueError, CvBridgeError) as exc:
            self.get_logger().warning(str(exc), throttle_duration_sec=2.0)
            return
        payload = asdict(reading)
        payload.update(frame_id=msg.header.frame_id, stamp_sec=msg.header.stamp.sec,
                       stamp_nanosec=msg.header.stamp.nanosec)
        self._publisher.publish(String(data=json.dumps(payload, allow_nan=False)))


def main():
    rclpy.init()
    spin_until_shutdown(Obstacle2Node())
