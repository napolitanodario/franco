# Obstacle2: Tracking obstacles relative to Franco’s path

A tree trunk is 80 cm in front of Franco. As Franco turns left, the trunk can appear to move right in the camera image even though it is standing still. Can Franco pass it? That depends on where the trunk’s **edge** lies relative to the turn. A wide trunk may still block part of the path after its centre has moved to one side.

The original detector, `obstacle.py`, counts nearby pixels in a fixed image window. `obstacle2` follows each visible obstacle across frames and reports two things independently. **`direction`** describes how the obstacle’s bearing changes from the camera’s point of view. **`path`** describes whether any part of the visible obstacle overlaps the corridor Franco would follow if it kept its current velocity command.

## Example: turning past a tree

The test uses a 20 cm wide corridor and two depth frames taken 0.1 seconds apart. [Tree-tracking test](test/test_obstacle2.py)

| Frame | Motion command | Observed trunk position | `direction` | `path` |
| --- | --- | --- | --- | --- |
| First | Drive straight at 0.5 m/s | Centred, 80 cm ahead | `unknown` | `inside` |
| Second | Drive at 0.5 m/s and turn left at 0.5 rad/s | 8 cm right, still 80 cm ahead | `right` | `exited` |

Viewed from above, the 8 cm and 80 cm measurements are the two perpendicular sides of a right triangle. `right_m` measures the sideways offset. Positive values mean right and negative values mean left. `depth_m` measures forward depth. In the second frame the trunk keeps its ID, its bearing shifts right, and its visible edge is clear of the newly commanded curve.

## From depth pixels to a path decision

1. **Find nearby obstacles.** The RealSense supplies a rectified depth image in millimetres. The tracker selects pixels from 10 cm up to the configured range. Using the camera calibration and mounting height, it estimates each point’s height above the floor and keeps points at least 4 cm above it. It groups adjacent pixels, including diagonal neighbours, and keeps groups of at least 50 pixels.

2. **Match observations across frames.** For each group, the tracker measures median depth and estimates the sideways offset of its centre. It compares those positions with the previous frame and matches the closest eligible pairs first. Each observation can belong to one pair. A matched group keeps its ID. Touching silhouettes can merge, and two obstacles crossing close together can exchange IDs. Losing sight of a group or receiving the next frame more than 0.5 seconds later starts a new track.

3. **Measure apparent motion.** For a matched ID, the tracker computes the bearing as `atan2(right_m, depth_m)` and compares it with the previous bearing. A change faster than 2 degrees per second yields `left` or `right`. A smaller change, including the threshold itself, yields `steady`. The first observation yields `unknown`. An obstacle coming straight towards the camera can therefore remain `steady` while its `depth_m` decreases.

4. **Check the obstacle’s footprint against the turn.** Forward speed and yaw rate determine the next `range_m` metres of the commanded path. The centreline is a straight segment or a circular arc. For a turn, the radius is forward speed divided by the absolute yaw rate. A group overlaps the corridor if **at least one of its selected depth pixels** is within half the corridor width of that centreline. This captures a trunk whose centre sits outside the corridor while one edge still protrudes into it. [Tracking and corridor calculations](franco_perception/obstacle2.py)

## Reading the result on the bench

The ROS 2 node consumes rectified depth images, matching camera calibration and velocity commands on `/franco/cmd_vel`. With the RealSense streaming and the built workspace sourced, run these commands in separate ROS terminals. [ROS 2 node](franco_perception/obstacle2_node.py)

```bash
ros2 run franco_perception obstacle2
```

```bash
ros2 topic echo /franco/obstacle_motion
```

Each message contains the camera frame ID, the image timestamp, `has_depth` and the list of tracked obstacles. For each track, `entered` and `exited` mark the frame when corridor membership changes. If the situation persists, the next frame reports `inside` or `outside`. A steering change alone can produce `exited` while the observed bearing remains `steady`.

Path evaluation requires a forward command received within the **0.5 seconds before the image was captured**. A missing or expired command, a stop, a spin in place or reverse motion yields `path = unknown`. Visual tracking can still report `direction`. If `has_depth = false`, the entire image lacks a depth measurement that meets the 10 cm minimum.

| ROS parameter | Default | Physical meaning |
| --- | --- | --- |
| `range_m` | 1.00 m | Maximum depth considered and length of the path segment evaluated. |
| `corridor_width_m` | 0.40 m | Full corridor width. Set it from Franco’s width and the clearance needed on each side. |
| `camera_height_m` | 0.25 m | Height of the camera’s optical centre above the floor, used for floor filtering. |

The model assumes a level, centred, forward-facing camera over a flat floor. The corridor follows the commanded motion. Synthetic frames exercise the calculations and ROS output. The camera mounting and the agreement between the calculated corridor and the space swept by the physical robot during a turn still need to be checked on Franco.
