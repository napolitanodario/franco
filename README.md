# Franco

ROS 2 autonomy software, currently focused on a Raspberry Pi 4 / RealSense perception bench.

Packages live under `packages/`. Planned packages are added when their implementation starts.

| Package | Responsibility | Status |
| --- | --- | --- |
| `franco_perception` | Object detection and inference | Current |
| `franco_diagnostics` | Component health and shared lifecycle helpers | Current |
| `franco_tools` | Camera preview and bench utilities | Current |
| `franco_bringup` | Launch files and hardware profiles | Current |
| `franco_description` | Robot model, sensor mounting and TF frames | Planned |
| `franco_base` | Motor-controller interface, encoders and wheel odometry | Planned |
| `franco_localization` | Pose estimation and sensor fusion | Planned |
| `franco_navigation` | Navigation goals and path planning | Planned |
| `franco_control` | Trajectory following and velocity commands | Planned |
| `franco_motion_guard` | Command arbitration, timeouts and motion enable | Planned |
| `franco_interfaces` | Custom ROS interfaces when standard types are insufficient | As needed |

Project packages share this repository. The RealSense driver, SDK and model weights are external.

With ROS Jazzy, the driver/SDK and ONNX weights available:

```bash
./scripts/franco doctor       # Check dependencies and model
./scripts/franco build
./scripts/franco test         # Isolated ROS domain; no hardware tests
./scripts/franco run bench    # Foreground development; service must be stopped
./scripts/franco start bench  # Start the installed release
./scripts/franco status       # Service and fresh ROS data
./scripts/franco logs
./scripts/franco preview      # Print preview URLs
./scripts/franco stop         # Also available: restart, check, rollback
```

Enable the shared pre-push hook in each clone with `git config --local core.hooksPath .githooks`.
It requires Docker and runs the CI test suite against the commits being pushed.
Require the **CI / test** check on `main` to enforce tests for every contributor.

CI runs on GitHub ARM64 runners. Manual **Bench** accepts a successful main CI run;
it builds only unless `activate` is selected, then checks live data and rolls back on failure.
One-time service setup and release behavior: [bench setup](docs/design.md#bench-setup).
The installed `config/bench.yaml` defines the bench; `FRANCO_CONFIG` can override it.

### Metric depth obstacle segmentation (`obstacle2`)

For the segmentation pipeline, parameters, and output fields, see the [Obstacle2 guide](packages/franco_perception/README_obstacle2.md).

With the bench streaming depth, build the workspace and run the stateless BEV
obstacle segmenter in a second, sourced ROS shell using the explicit parameter
profile [obstacle2.yaml](packages/franco_perception/config/obstacle2.yaml) (or
override individual parameters with `-p`):

```bash
ros2 run franco_perception obstacle2 --ros-args --params-file \
  "$(ros2 pkg prefix franco_perception)/share/franco_perception/config/obstacle2.yaml"
# In another sourced shell
ros2 topic echo /franco/obstacles
```

Each frame is processed independently without subscribing to `/franco/cmd_vel`
or assuming a robot trajectory. Valid depth pixels inside `[min_depth_m, max_depth_m]`
and the robot height band `[min_height_m, max_height_m]` (corrected for
`camera_pitch_deg`) are projected onto a metric Bird's-Eye View `(X, Z)` grid
and clustered by Euclidean distance (`cluster_distance_m`). Each JSON message
reports the source camera `frame_id`, timestamp, `has_valid_depth`,
`valid_depth_ratio`, and the segmented obstacles sorted closest-first with
`nearest_m`, `farthest_m`, `depth_m`, `left_m`, `right_m`, `width_m`,
`min_height_m`, `max_height_m`, and `bbox_px`. Node health is published on
`/diagnostics` as `franco_obstacle2`.
