# Dynamic Warehouse / LSMART Simulator User Guide

[简体中文使用说明](SIMULATOR_GUIDE.zh-CN.md)

This guide covers the order generator, dynamic LSMART simulation, and experiment playback in the Phase 2 Dynamic Warehouse (64 × 48 grid). The main workflow uses Windows, Docker Desktop, and VS Code.

Clone or download this repository and open its root folder, which contains `.vscode/` and `Dynamic_Warehouse/`. The earlier 60 × 40 congestion benchmark is maintained in a separate repository. [Phase 1 Benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding)

## 1. Simulator overview and project structure

The warehouse contains six storage zones (A–F), 58 rectangular rack blocks, 116 shelf access cells, two inbound stations (I1–I2), four outbound stations (O1–O4), and 100 parking spaces. The order generator produces inbound and outbound orders with scheduled release times. LSMART dispatches robots and plans routes as orders become available, ARGoS executes robot movements, and the simulator records orders and trajectories for analysis.

```text
Project root/
├── .vscode/launch.json           # VS Code run configurations
├── Dynamic_Warehouse/
│   ├── main.py                   # Simulation entry point
│   ├── maps/floor.json           # Warehouse geometry
│   ├── config/demand.csv         # Time-dependent demand and zone shares
│   ├── config/settings.json      # Simulation, order, and station settings
│   ├── src/                      # Floor, demand, planning, and metrics
│   ├── integration/              # LSMART engine and C++ dispatch integration
│   ├── visualization/            # Browser viewer and local server
│   ├── tests/                    # Automated tests
│   └── outputs/                  # Generated orders and experiment results
├── SIMULATOR_GUIDE.en.md          # English user guide
└── SIMULATOR_GUIDE.zh-CN.md       # Chinese user guide
```

The dynamic LSMART engine uses Rolling-Horizon Collision Resolution (RHCR), Priority-Based Search (PBS), Safe Interval Path Planning (SIPP), and a server-side Priority Inheritance with Backtracking (PIBT) fallback. The independent Python simulator uses prioritized space-time A* with reservations and a safe-interval search fallback. It is useful for testing warehouse geometry, order logic, and planning changes before running larger experiments.

## 2. Initial setup and the VS Code workflow

Install Python 3.10 or later, the VS Code Python extension, and a modern web browser. Dynamic LSMART also requires Docker Desktop with the Linux container engine enabled. The first engine build needs internet access to download the pinned upstream source, base image, and compilation dependencies.

1. Open the repository root (containing `Dynamic_Warehouse/` and `.vscode/`) in VS Code.
2. Open the Command Palette, choose **Python: Select Interpreter**, and select an installed Python 3.10+ interpreter.
3. Open **Run and Debug** (`Ctrl+Shift+D`), select a run configuration, and click the green Run button or press `F5`. Start Docker Desktop before building or running LSMART.

For your first complete experiment, use the following sequence.

**0. Test order generator → Generate orders → 1. Build LSMART → 2. Run LSMART (15 minutes) → 3. Verify LSMART → 4. View LSMART**

| VS Code run configuration | Purpose |
| --- | --- |
| 0. Test order generator | Check map validity, the order distribution, reproducibility, and release logic. |
| Generate orders | Generate a 24-hour order catalog, the LSMART map, and the corresponding engine input for inspection. |
| 1. Build LSMART | Build the Docker image on first use or after changing the engine integration. |
| 2. Run LSMART (15 minutes) | Run a short evening experiment from 18:00 to 18:15 with 30 robots. |
| 3. Verify LSMART | Audit the orders, plans, and recorded trajectories of the latest completed experiment. |
| 4. View LSMART | Replay the latest completed ARGoS experiment in the browser. |
| Run LSMART (24 hours) | Simulate a complete day starting at 00:00. |
| Verify historical / View historical LSMART | Verify or replay a specific existing experiment directory. |
| Open standalone warehouse | Launch the independent Python simulator. Change the demand mode or fleet size in the browser. |

The order generator, its tests, and the standalone simulator run with Python alone. Each dynamic LSMART experiment automatically generates its own order feed. Run **Generate orders** separately when you want to inspect the input catalog. Finish one large simulation before starting another to avoid competing for computational resources.

## 3. Running the simulator from PowerShell

Open a terminal at the repository root. The examples use the Windows Python launcher, `py -3`. If your interpreter is available through `python`, substitute that command for `py -3`.

```powershell
Set-Location .\Dynamic_Warehouse
py -3 --version
py -3 -B -m unittest discover -s tests -p test_demand.py -v
```

### 3.1 Generate orders only

```powershell
py -3 -B main.py --lsmart-dynamic --days 1 --mode scheduled --fleet 30 --seed 42
```

The terminal prints the path to a new `outputs/lsmart-order-feed-*` directory. Inspect its `demand.csv` (order catalog), `feed.txt` (engine input), `warehouse.json` (LSMART map), and `input.json` (configuration snapshot).

Each order specifies its release time, inbound or outbound type, storage zone, station, pickup cell, delivery cell, and priority. Robots are assigned during simulation after the orders become available.

### 3.2 Build LSMART and run a 15-minute experiment

Start Docker Desktop, check the container engine, and build the image on first use.

```powershell
docker info --format '{{.OSType}}'
py -3 -B main.py --build-lsmart
```

The Docker command should report `linux`. After the build completes, run the evening experiment, verify the result, and start the viewer.

```powershell
py -3 -B main.py --run-lsmart-dynamic --start-hour 18 --seconds 900 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
py -3 -B main.py --replay-lsmart --port 8766
```

Open the [LSMART replay page (port 8766)](http://127.0.0.1:8766/) in your browser and click Play. If you work on a remote computer through VS Code Remote Tunnels, forward port 8766 privately in the **Ports** panel and open the address provided there.

Press `Ctrl+C` in the viewer terminal or click the red Stop button in VS Code to stop the web server.

### 3.3 Run a complete simulated day

```powershell
py -3 -B main.py --run-lsmart-dynamic --days 1 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
```

A complete day represents 86,400 simulated seconds, or 864,000 physics ticks at the default 10 Hz clock. Wall-clock runtime varies with the hardware, demand, and fleet size. Use the initial 15-minute experiment to validate the environment and parameters before starting a full-day run.

### 3.4 Standalone simulator and experiment parameters

```powershell
py -3 -B main.py --serve --port 8765 --start-hour 0
```

Open the [standalone simulator (port 8765)](http://127.0.0.1:8765/). The **Demand** and **Robots** controls allow you to change the scenario from the browser.

| Argument | Meaning and example |
| --- | --- |
| `--fleet 30` | Fleet size, from 10 to 100 robots. |
| `--seed 42` | Random seed. Dynamic LSMART accepts integers from 0 to 2,147,483,647. |
| `--mode scheduled` | Demand mode. Available values are uniform, scheduled, noisy, and shocks. |
| `--scale 1.75` | Order intensity multiplier. Example levels are 0.35, 1, and 1.75. |
| `--start-hour 18` | Cold start at 18:00, with robots initially in their parking cells. |
| `--seconds 900` | Simulation duration. Dynamic LSMART accepts 1 to 86,400 seconds. Use `--days 1` for a full day. |
| `--unmatched` | Retain total daily volume variations caused by noise or demand shocks. |
| `--output outputs/my_run` | Choose a custom output directory. The directory must be new. |

Choose either `--seconds` or `--days`. Run `py -3 -B main.py --help` for the full list of command-line options.

## 4. Changing the map, demand, and algorithms

The file paths in this section are relative to `Dynamic_Warehouse/`.

### 4.1 Where the warehouse map comes from and how to edit it

The fixed warehouse layout is defined in [maps/floor.json](Dynamic_Warehouse/maps/floor.json). The `Floor` class in [src/floor.py](Dynamic_Warehouse/src/floor.py) converts this specification into obstacles, traversable cells, shelf access points, parking cells, and stations. It also validates the geometry and connectivity.

The order generator selects pickup and delivery cells from this valid geometry. The `geometry()` function in `src/lsmart.py` exports the same map to each LSMART experiment's `warehouse.json`. The browser retrieves the experiment's floor data through the `/floor` endpoint to draw the map.

| Field in `maps/floor.json` | What it controls |
| --- | --- |
| `width`, `height` | Grid width and height. The defaults are 64 and 48. |
| `zones` | Rack geometry for zones A–F. `axis` sets the rack orientation, `width` sets its thickness, `lanes` lists rack row or column coordinates, and each `runs` entry contains a start position and length. |
| `pack_islands` | Rectangular packing islands in the format `[x, y, width, height]`. |
| `stations` | Coordinates of inbound stations I1–I2 and outbound stations O1–O4. |
| `parking_rows`, `parking_ranges` | Parking row coordinates and column ranges. |
| `intersections`, `region_splits` | Intersection observation areas and region boundaries. |

In Zone A, for example, `axis: "y"` specifies vertical racks. The `lanes` values give the x coordinates of the rack columns. The entry `runs: [[5,6],[14,7]]` creates two rack segments, one starting at y=5 and extending six cells, and one starting at y=14 and extending seven cells. Coordinates start from (0, 0) at the top-left corner. A cell ID is calculated as `y × width + x`.

After editing the map, validate the geometry from a terminal in `Dynamic_Warehouse/`.

```powershell
py -3 -B -c "from src.floor import Floor; f=Floor(); print(f.w, f.h, len(f.free))"
```

Service locations must be distinct, roads must be connected, and parking cells and stations must be accessible. When changing the overall dimensions, also update the hard-coded 64 × 48 drawing and coordinate logic in `visualization/app.js` and the expected geometry in the tests.

Generate a fresh order catalog to inspect the changes, then create a new simulation run. Historical replays use the map snapshot stored in that experiment's `input.json`.

### 4.2 Change the order volume and distribution

| File | What it controls |
| --- | --- |
| [config/demand.csv](Dynamic_Warehouse/config/demand.csv) | Time-dependent order rates (`orders_per_hour`), zone shares for A–F, and the inbound fraction (`inbound_fraction`). |
| [config/settings.json](Dynamic_Warehouse/config/settings.json) | Default fleet size, random seed, order intensity, station weights, pickup and delivery service durations, priority probability, and noise or shock parameters. |
| [src/demand.py](Dynamic_Warehouse/src/demand.py) | Order arrival process, selection of pickup and delivery cells, demand modes, and time-based order release. |

By default, the simulation uses 30 robots, seed 42, a 12-second pickup service, a 20-second drop-off service, and an 8% probability that an order receives priority.

For example, the schedule row `17,20,360,5,10,10,15,35,25,.08` specifies a baseline rate of 360 orders per hour from 17:00 to 20:00. Zone shares A–F are 5%, 10%, 10%, 15%, 35%, and 25%, and the inbound fraction is 8%.

Four demand modes support different research scenarios.

- **`uniform`** — A constant daily order rate and uniform demand across storage zones.
- **`scheduled`** — The hourly rates and spatial demand distribution specified in the CSV schedule.
- **`noisy`** — Scheduled demand with random fluctuations.
- **`shocks`** — Noisy demand with short demand surges that increase pressure on a particular zone and outbound station.

When comparing demand modes, hold the seed, fleet size, map, and intensity multiplier constant. Save and verify each experiment separately. Under the default matched configuration, modes have the same integrated daily order intensity. Use `--unmatched` to retain total volume fluctuations.

### 4.3 Modify robot dispatch or path-planning algorithms

| File | Algorithm or logic |
| --- | --- |
| [src/planning.py](Dynamic_Warehouse/src/planning.py) | The standalone simulator's space-time A*, safe-interval fallback, path reservations, and distance-based robot ranking. |
| [src/simulation.py](Dynamic_Warehouse/src/simulation.py) | The standalone simulator's release, dispatch, execution, and motion validation. |
| [integration/Dispatch.h](Dynamic_Warehouse/integration/Dispatch.h) | Dynamic LSMART order priorities, nearest-eligible-robot assignment, station reservations, and order state transitions. |
| [integration/WarehouseAssigner.cpp](Dynamic_Warehouse/integration/WarehouseAssigner.cpp) | LSMART server integration, returned-plan validation, and task status reporting. |
| [integration/launch.py](Dynamic_Warehouse/integration/launch.py) | The actual RHCR, PBS, SIPP, and PIBT launch parameters. |
| [src/dynamic_lsmart.py](Dynamic_Warehouse/src/dynamic_lsmart.py) | The dynamic runner, engine versioning, planning window, invocation interval, experiment manifest, and input export. |
| [integration/patch.py](Dynamic_Warehouse/integration/patch.py) and [integration/Dockerfile](Dynamic_Warehouse/integration/Dockerfile) | Apply custom changes to the pinned upstream LSMART C++ source and rebuild the engine. |

The current dynamic engine uses RHCR with a planning window of ten time steps, a default invocation interval of 20 physics ticks, PBS, SIPP, and the PIBT fallback. Its planner cutoff is one second.

The command-line `--planner` argument selects a planner for the optional static compatibility probe. Replacing the solver in the dynamic engine requires consistent changes to the launch configuration, run manifest, and verification logic. The dynamic workflow builds its own Docker image. The optional static execution probe uses the image built separately from the Phase 1 repository.

The first build downloads a pinned source archive to `.runtime/dynamic/upstream/lsmart.tar.gz` at the repository root. It contains the original search algorithm implementations, including `planner/RHCR/src/PBS.cpp` and `planner/RHCR/src/SIPP.cpp`. Apply research changes through `integration/patch.py` or the build process, then run the following command and repeat a short experiment.

```powershell
py -3 -B main.py --build-lsmart
```

For Python-level map or demand configuration edits, create a new experiment to load the updated files.

## 5. Playback and interpreting experiment results

The viewer supports Play/Pause, a one-second step, the time slider, playback speed, and the Robots, IDs, and Paths visibility controls. Click a robot to follow it, or hover to inspect its order and current state.

Dynamic LSMART playback displays the recorded physical trajectory. Create a new experiment when you change the demand mode or fleet size.

| Viewer layer or metric | Interpretation |
| --- | --- |
| Floor plan | Racks, shelf access cells, parking, stations, and monitored intersections. |
| Expected demand | Current expected proportions of orders directed to each storage zone. |
| Released orders | Spatial distribution of orders released in the last five minutes. |
| Robot traffic | Number of robot entries into each cell in the last five minutes. |
| Waits / Stationary | Stationary non-service time, a proxy for waiting and congestion. |
| Released / Pending / Active / Completed | Orders released, awaiting assignment, assigned but unfinished, and completed after drop-off service. |
| Robot utilization / Station queue | Recent fleet busy time and current queues at service stations. |

Each dynamic LSMART run creates a new `outputs/dynamic-lsmart-*` directory. The principal files are listed below.

| File | Contents |
| --- | --- |
| `input.json`, `run.json`, `warehouse.json` | Settings and map snapshots, engine and source information, input hashes, and initial robot locations. |
| `demand.csv`, `feed.txt` | The original order catalog and clocked engine release feed. |
| `orders.csv` | Per-order release, assignment, pickup, delivery, and completion times. Unfinished stages may have blank fields. |
| `events.csv` | Order and robot events, service acknowledgements, and completion events. |
| `plans.csv` | Planning requests, responses, solver selection, and turnaround time. |
| `poses.bin` | Recorded 10 Hz ARGoS physical locations, stored in centimetre precision and ordered by robot ID. |
| `stats.json`, `engine.log` | Native engine statistics and diagnostic messages. |
| `status.json`, `verification.json` | Experiment status, audit results, and reproducible evidence hashes. |

To verify, export, or replay a particular historical experiment, set `$runDirectory` to the actual path printed by the simulator.

```powershell
$runDirectory = '.\outputs\your-experiment-directory'
py -3 -B main.py --verify-lsmart $runDirectory
py -3 -B main.py --export-lsmart $runDirectory --intervals 1 5 15 30 60
py -3 -B main.py --replay-lsmart $runDirectory --port 8766
```

The export command creates a new `outputs/lsmart-tables-*` directory with demand, regional activity, robot, queue, traffic, and related research datasets at the requested minute intervals. Both playback and export use the selected experiment's saved trajectory and configuration.

### Acceptance checks for a completed experiment

- `status.json` should report `"status": "complete"`, and `verification.json` should report `"result": "passed"`.
- Order conservation requires **Released = Pending + Active + Completed**. Completed orders are counted after drop-off service finishes. The native engine's `total_finished_tasks` separately measures Action Dependency Graph (ADG) goals.
- Under the default scheduled configuration with 30 robots and seed 42, an 18:00–18:15 experiment generates 86 orders and runs for 9,000 physics ticks. A full-day experiment generates 4,826 orders and runs for 864,000 ticks. These fixed-input values help check reproducibility. Completion counts, planner timings, and physical trajectories can vary with the execution environment.

## 6. Troubleshooting

| Issue | What to check |
| --- | --- |
| The run configurations are missing in VS Code | Open the repository root containing `.vscode/launch.json` and install the Python extension. |
| The Python command fails | Install Python 3.10+, select its interpreter in VS Code, and check `py -3 --version` or `python --version` in the terminal. |
| Docker or the LSMART build fails | Confirm that Docker Desktop is running, the Linux container engine is available, and the first build has internet access. |
| No completed experiment is found | Run a dynamic LSMART experiment first and confirm its `status.json` reports `complete`. |
| The browser viewer cannot open or the port is busy | Stop the previous viewer or launch a different port, for example `--port 8767`, and use the corresponding browser address. |
| Map validation fails | Inspect the specified racks, service locations, intersections, and parking cells for overlaps or disconnected routes. |
| The simulation fails or is interrupted | Check the run's `status.json`, `engine.log`, `plans.csv`, and `events.csv`. Fix the problem and start a fresh experiment. |
| A replay still shows an earlier map after editing the settings | The replay loads the saved `input.json` of the original experiment. Generate new inputs and run a new experiment to view the updated map. |

For additional commands, detailed model assumptions, data definitions, and verification methods, see the [Windows quick start](START_HERE.md), [warehouse research documentation](Dynamic_Warehouse/README.md), and [dynamic LSMART guide](Dynamic_Warehouse/LSMART.md).
