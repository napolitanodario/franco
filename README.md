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

### Camera-relative obstacle tracking

For the geometry behind the detector and a worked example of turning past a tree, see the [Obstacle2 guide](packages/franco_perception/README_obstacle2.md).

With the bench streaming depth, build the workspace and run the experimental
tracker in a second, sourced ROS shell. Set the camera height above the floor
and the full corridor width (robot width plus desired clearance), in metres.
The example assumes a level camera centred on the robot and facing forward.

```bash
ros2 run franco_perception obstacle2 --ros-args -p camera_height_m:=0.25 -p corridor_width_m:=0.40
# In another sourced shell
ros2 topic echo /franco/obstacle_motion
```

The node groups connected depth pixels within `range_m` (default 1 m), excluding
the lowest 4 cm above the floor. Each JSON message contains the depth frame ID,
source timestamp and observed tracks. Each track reports its ID, median depth
and lateral position in metres. `direction` describes the apparent drift of
its bearing (`left`, `right`, `steady`, or `unknown` on first observation).
`path` reports overlap with the next `range_m` metres of the commanded arc.
`entered` and `exited` mark a change from the previous observed frame.
`inside` and `outside` report current membership.

A forward command on `/franco/cmd_vel` must have been received in the 0.5 s
before the frame for path evaluation. Missing commands, stops, turns in place
and reverse yield `path: unknown`. A frame without usable depth reports
`has_depth: false`. Track IDs are local to consecutive observations. Touching
silhouettes can merge. A gap over 0.5 s starts new tracks.
