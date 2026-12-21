# Dynamic Warehouse

[Windows quick start](../START_HERE.md) · [LSMART run guide](LSMART.md) · [Phase 1 congestion benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding)

This is the primary Phase 2 environment. The standalone simulator and [dynamic LSMART engine](LSMART.md) share the warehouse, demand generator, starts and viewer. The LSMART engine dispatches orders inside the execution server and records controller acknowledgements and ARGoS positions. Phase 3 exports are available. Forecasting and predictive routing remain future work.

![Scheduled demand and observed execution at 19:02:30](visualization/warehouse.png)

## Getting started

Use Python 3.10+ and a modern browser. The simulator, tests, batch runner and local web server use the Python standard library. Run commands below inside this directory, except when changing into it from the repository root.

### macOS

1. Open the repository root in Terminal or the VS Code terminal. Check `python3 --version`. If needed, install Python from [python.org](https://www.python.org/downloads/).
2. Run the following commands. The short run prints a new output directory and a JSON summary.

```sh
cd Dynamic_Warehouse
python3 -B -m unittest discover -s tests -v
python3 main.py --seconds 900
python3 main.py --serve
```

3. Open [the viewer](http://127.0.0.1:8765/). Use Ctrl+C in Terminal to stop the server. If that port is busy, add `--port 8766` and use the address printed by the server.

### Windows and VS Code Remote Tunnels

1. Open this repository's root. For a remote experiment computer, connect through VS Code Remote Tunnels and open its checkout.
2. In a PowerShell terminal on Windows, check `py -3 --version`. Install Python 3.10+ if needed. If only `python` works, use that command in place of `py -3`.

```powershell
Set-Location Dynamic_Warehouse
py -3 -B -m unittest discover -s tests -v
py -3 main.py --seconds 900
py -3 main.py --serve
```

3. On the remote desktop open the printed loopback address. From the Mac, forward port 8765 privately through the VS Code **Ports** panel and open its local address. Stop the server with Ctrl+C. Use Docker Desktop on Windows for [dynamic LSMART](LSMART.md) or the separate [static probe](#lsmart-compatibility).
4. For a batch, record the Git revision and any local edits. Keep outputs on the experiment computer. Share reviewed summaries via the private repository.

## Viewer

The single-session server simulates from midnight to 19:02:30 for the opening view. Use `--serve --start-hour 0` to open at midnight. The time slider covers one day. Seeking backward or changing mode or fleet replays the run from midnight. Large seeks can take several seconds. The viewer holds data in memory. Use the batch command to save datasets.

- **Play**, **pause**, **step** one simulated second, **reset** to midnight or select a speed from 1× to 900×. High speeds draw sampled frames while the simulator checks every intermediate move.
- **Robots**, **IDs** and **Paths** control visibility. Lines trace up to 25 recent positions. Hover for state and order details. Select a robot to follow it and highlight its next location. Select it again to clear.
- **Floor plan** shows storage racks, colored pickup dots, parking P, inbound I1–I2, outbound O1–O4 and hatched intersection observation areas.
- **Expected demand** shows the current synthetic storage-zone shares. **Released orders** counts actual orders at their storage sites over the last five minutes, including inbound put-away. **Robot traffic** counts executed cell entries over that window. **Waits** shows stationary, non-service waiting seconds per cell over five minutes or since midnight. Scales use the current layer maximum. Compare numerical values across runs.
- Zone **In** and **Out** count robot crossings. Station bars and fleet utilization cover the last five minutes or the shorter elapsed time. Station queues are instantaneous. Pending orders await dispatch. Active orders already have a robot.

## Runs and calibration

```sh
python3 main.py --help
python3 main.py --intervals 1 5 15 30 60 --output outputs/day-example
python3 -m experiments.audit outputs/day-example
python3 main.py --mode shocks --unmatched --days 2 --seed 73 --summary-only
python3 main.py --fleet 10 --start-hour 17 --seconds 3600 --scale 1.75
python3 -m experiments.sweep --start-hour 17 --seconds 3600 --workers 3
```

On Windows, for example, use the following full-day sweep.

```powershell
py -3 -m experiments.sweep --workers 3 --seeds 42 73 --output outputs/windows-batch
py -3 -m experiments.audit --sweep outputs/windows-batch
```

The [sweep](experiments/sweep.py) crosses fleets 10, 20, 30, 50, 75 and 100 with low (0.35×), medium (1×) and high (1.75×) loads, four modes and two seeds. Each combination gets a summary, order ledger and retry log. The batch also writes `status.jsonl` and `runs.csv`. The sweep audit checks order ledgers, matched release streams, timing and conservation without needing pose traces. Narrow a sweep with `--fleets`, `--modes`, `--levels` or `--seeds`. Defaults are a full day and one worker. A batch `--start-hour` starts with parked robots, skipping earlier demand. A viewer seek retains that history. Compare operating modes on whole matched days since equal daily demand can imply unequal hourly loads.

Use the 30-robot, 1× scheduled weekday as a provisional moderate case. Two seeds showed measurable delay with at most three orders pending and no end-of-day pending queue. The research register on the Mac reports the low, severe and overload conditions. This calibration describes the chosen simulator and service times.

## Model and assumptions

### Floor and movement

[Floor specification](maps/floor.json) · [Graph and checks](src/floor.py) · [Execution](src/simulation.py) · [Planner](src/planning.py)

The new 64 × 48 grid contains 58 rectangular racks, 116 shelf access cells, two packing islands, six stations, 100 parking spaces and 2,050 traversable cells. Cell IDs equal `y * 64 + x` with the origin at the top left. A movement covers one cell per second on a four-neighbor grid. Cells have no calibrated physical scale. Turns, acceleration and continuous dynamics are outside the model.

| Zone | Operational design |
| --- | --- |
| A | Mixed-width vertical picking aisles near I1 and the west packing island |
| B | Short horizontal racks with a central transverse lane and broad access to the shared spine |
| C | Six closely spaced rack columns with long one-cell aisles |
| D | Wider bulk blocks and short lateral connections to the west island |
| E | Split vertical runs serving the two main crossings |
| F | Staggered horizontal aisles near I2 and O4 |

One- and two-cell storage aisles connect through cross-aisles, three- and four-cell main lanes and peripheral bypasses. Station service and opposing traffic compete for approach space. There are no imposed stoppages. The validator checks the connected road network with all parking and station bays excluded, repeats the check with both junctions removed, and verifies disjoint, accessible facilities and shelf adjacency. Junction removal is a validation check only.

The [settings](config/settings.json) define a 12-second pickup and 20-second drop-off for either direction. Each station has one berth by default. Its list of distinct cells defines capacity. A multi-berth configuration draws a berth on release. Parking and berths are terminal cells. Every robot has its own randomly sampled home.

At each clock boundary, the dispatcher considers priority orders first, then release time and ID. Idle and returning robots are eligible. It tries the nearest by traversable breadth-first distance, breaking ties by robot ID. Assignment commits only after a route succeeds. The planner reserves a complete pickup, service, delivery, service and parking trip using prioritized space-time A*. It replans a returning robot on new assignment, restoring the previous reservations on an unsuccessful search. Other committed trips retain their reservations. Replace the release source, assignment callable or planner independently through `Simulation`.

Reservations prevent vertex collisions and edge swaps. A separate check validates simultaneous actions, station use and service before completion. Each leg has a distance plus 2,400-second search allowance. When space-time A* exceeds 60,000 states, a local safe-interval search retries the leg under its own state budget. It keeps the earliest reachable time in each uninterrupted free interval and expands waits into checked one-second actions. This fallback uses the same reservations and is independent of official LSMART. Both budget exhaustion and unsuccessful robot assignments are logged. If the route still fails, dispatch tries the next candidate. When none succeeds, the order stays pending for retry at the next tick. Persistent dispatch failure, excessive stationary time and travel beyond the leg bound stop the run with diagnostics. These guards detect stalls and cycles by bounds. The planner has no global optimality or completeness guarantee. Priority and head-of-queue blocking can affect delay.

### Demand and the release boundary

[Daily schedule](config/demand.csv) · [Settings](config/settings.json) · [Generator](src/demand.py)

The eight supplied rate and zone rows imply 4,800 expected orders per weekday. A non-homogeneous Poisson process integrates minute-level intensities using exponential increments in cumulative intensity. The model linearly blends neighboring profiles over 30 minutes centered on each boundary, including midnight. The exact schedule can be recovered with `transition_min` set to zero. Release times are continuous. The gate exposes each order at the first integer second at or after release. Only released orders enter the queue. The assignment and planning interfaces receive no future order stream.

- **uniform** uses a constant daily rate, equal zone shares, uniform sites within each zone and equal station weights within each direction.
- **scheduled** uses the CSV rates, zone shares and time-varying inbound fractions. A seeded popularity rank weights sites within each zone. Separate weights control outbound and inbound stations.
- **noisy** adds independent fluctuations every 15 minutes, initially within ±20%.
- **shocks** adds five sampled surges per day to noisy demand. Each applies a 1.5–3× rate multiplier for 10–30 minutes and boosts one zone and one outbound station. Overlapping surges use the first event.

The default Monday start uses weekday indices 0–6. Weekend volume is 80% and scheduled shares mix 25% uniform demand. Inbound orders travel from I1 or I2 to a shelf. Outbound orders travel from a shelf to O1–O4. Their combined rate is the CSV total. Priority probability is 8%. All operational values beyond the requested profile are synthetic assumptions.

In matched mode, daily integrated intensity is normalized to the same target across modes. A common seeded Poisson clock pairs totals while retaining different release times and destinations. With `--unmatched`, noisy and shock days retain an independent ±15% daily multiplier, fluctuations and extra surge volume. Separate random streams handle clock, marks, parking, site ranks, shocks and noise. Reuse the same settings and Python version for exact comparisons. Wall-clock timing varies.

## Datasets

[Writer](src/metrics.py) · [Run metadata](src/runner.py) · [Independent trace audit](experiments/audit.py)

Each batch or individual run creates a fresh, automatically named directory under ignored `outputs/` unless `--output` names a new directory. The prefix identifies standalone runs, dynamic LSMART runs, order catalogs, static probes or exported tables. Existing directories are never overwritten. Five minutes is the default interval. Use `--no-trajectories` to skip the largest trace or `--summary-only` for the manifest, summary, orders and planning failures. The export format is CSV with JSON metadata.

| Files | Contents and units |
| --- | --- |
| `input.json`, `summary.json` | Settings, floor, schedule, source hashes, software, status, elapsed simulated seconds, wall time, planning milliseconds and completed-order summaries |
| `orders.csv` | Release, assignment, end of pickup and end of drop service in seconds, sites, zone, station, priority, robot, final status, distances, waiting and delay. Missing times indicate unfinished work |
| `planning_failures.csv` | Clock, order, robot and cause for each unsuccessful route attempt, including A* budget exhaustion followed by a successful safe-interval search |
| `trajectories.csv.gz` | Every robot each second, origin, destination, executed state, active order and queued station. Robot IDs start at zero |
| `features.csv`, `regions.csv`, `robots.csv` | Releases, completions per hour, queues, busy fraction, busy seconds, waits, moves, regional occupancy, inflow, outflow and planner time |
| `od.csv`, `flows.csv` | All 36 regional pickup-to-delivery counts at release and sparse directed crossings during execution |
| `cells.csv`, `edges.csv` | Sparse cell occupancy and waiting in seconds and directed edge traversal counts. Missing cells and edges have zero observations |
| `intersections.csv`, `stations.csv` | Occupied cell-seconds per available cell-second for junctions, service seconds per available berth-second for stations, mean and peak approach queues |
| `targets.csv` | Observed waits, peak pending orders, completions, regional waits and station peak queues during the following complete interval |

Every tick must satisfy **released = pending + active + completed**. Backlog is pending plus active. Busy time includes assignment through final service, including waits. Waiting counts stationary travel actions, including parking travel, and excludes idle and service. The approach queue counts waiting robots within five traversable steps of their current station target. It excludes moving robots, service and distant waits.

Free-flow seconds equal the two static shortest-path distances from assignment through pickup and delivery. Order delay equals actual travel seconds including waits minus free-flow seconds. It includes detours and station contention. It excludes both service times, parking and pre-assignment queueing. Fulfillment includes everything from release through completion. Completed-order means and nearest-rank p95 exclude unfinished work. Interpret them alongside backlog. Planning milliseconds measure route attempts, excluding dispatch ranking.

For a feature ending at `t`, the observation window is `(start_s, t]`. Join `end_s` to `as_of_s` with identical run and `interval_s`. The label window is `(t, target_end_s]`. Only full adjacent windows get labels. Partial trailing observations remain identifiable by duration. Keep final order rows, run summaries, generator parameters and future target columns out of historical predictors. Split by independent runs or days and purge labels that cross a split boundary. Check run status before analysis. Failed or interrupted data may be partial.

## LSMART compatibility

For dynamic orders use [the Mac and Alienware run guide](LSMART.md). The command `--run-lsmart-dynamic` defaults to one simulated day. Use `--verify-lsmart` to audit the latest completed run and `--replay-lsmart` to inspect its recording. Both also accept an explicit run path. Use `--export-lsmart RUN` for observation tables. The following compatibility commands retain the earlier static behavior.

[Static adapter](src/lsmart.py) · [Static execution support](src/static_probe.py) · [Phase 1 integration](https://github.com/shmuffin1234/Multi-Agent-Path-Finding/tree/main/LSMART_Congestion_Benchmark/integration)

Prepare the new geometry, hashed inputs and starts without Docker using `python3 main.py --lsmart`. The probe marks pick faces as endpoints and station bays as workstations. It supplies **static alternating test goals**. These do not encode releases, service times, dispatch, parking rules or dynamic throughput. The static execution support mounts each probe's generated Phase 2 map read-only. Executing the static probe uses the separately built Phase 1 Docker image.

On Windows, start Docker Desktop with Linux containers. For the optional static execution probe, build the image from a separate checkout of the [Phase 1 benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding). In that checkout's `LSMART_Congestion_Benchmark` directory:

```powershell
.\setup.ps1
```

Return to this repository's `Dynamic_Warehouse` directory and execute the static probe:

```powershell
py -3 main.py --run-lsmart --planner RHCR --seconds 90 --fleet 30 --seed 42
```

The dynamic LSMART build and runs use this repository's integration and its own Docker image.

The [official Python API](https://smart-mapf.github.io/lifelong-smart/api_py.html) describes RHCR with windowed replanning, PBS as the multi-agent solver, SIPP for individual paths and PIBT fallback. The probe reuses the legacy ten-step planning window and 20-tick invocation interval at ten ticks per second. Standalone PBS uses distinct one-goal assignment. TPBS uses one-goal assignment. Only input preparation has been checked here. Validate runtime and physical arrivals on Windows.

The static patch pops a per-robot goal without checking a release clock. The separate [dynamic assigner](integration/WarehouseAssigner.cpp) consumes a clock-gated unassigned feed, retains committed actions and holds service sites until verified acknowledgements and dwell. Keep native action-dependency graph counts separate from verified physical arrivals.
