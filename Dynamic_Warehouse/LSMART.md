# Dynamic Warehouse on LSMART

[Windows quick start](../START_HERE.md) · [Warehouse](README.md) · [Engine patches](integration/patch.py) · [Dispatcher](integration/Dispatch.h) · [Audit](src/lsmart_report.py)

The dynamic engine uses the 64 × 48 warehouse, its configured order process and starts, a release-aware LSMART execution server, RHCR with PBS and SIPP, the server's PIBT fallback, and ARGoS foot-bots. The [standalone simulator](README.md#getting-started) and [static geometry probe](README.md#lsmart-compatibility) have separate commands. Nothing here requires a Git push.

## Alienware with Windows and Docker Desktop

The VS Code Run and Debug options in the project root support order tests, catalog generation, LSMART execution, verification and replay. Repeat either LSMART run option to create a fresh result directory automatically. The numbered Verify and View options select the most recently completed dynamic LSMART run.

1. Clone or download this [Dynamic-Warehouse-LSMART repository](https://github.com/shmuffin1234/Dynamic-Warehouse-LSMART) into its own project folder and open the root in VS Code.
2. Start Docker Desktop with the **Linux containers** engine. Open a **PowerShell terminal on the Alienware**. Through a VS Code Remote Tunnel, check the machine name with `hostname`. Run the following from the repository root. Use Python 3.10 or newer. Substitute `python` for `py -3` throughout if that is your Python 3 command.

```powershell
Set-Location .\Dynamic_Warehouse
py -3 --version
docker info --format '{{.OSType}}'
py -3 -B -m unittest discover -s tests -v
```

The Docker check should print `linux`. Build on the first use or after changing the integration sources.

```powershell
py -3 -B main.py --build-lsmart
```

The build needs internet access to download the pinned source, base image and compiler packages. The host C++ test can skip on Windows without a compiler. Docker compiles and runs it before building the engine. The dynamic image has its own name and leaves the historical image untouched.

3. Start with a 15-minute evening run. A new directory is created on every execution, and its path is printed in the terminal.

```powershell
py -3 -B main.py --run-lsmart-dynamic --start-hour 18 --seconds 900 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
py -3 -B main.py --replay-lsmart --port 8766
```

For a particular experiment, append its existing path to `--verify-lsmart` or `--replay-lsmart`. A custom `--output` path must be new.

Open [the replay](http://127.0.0.1:8766/) on the Alienware. From the Mac, forward **8766** privately in VS Code's **Ports** panel and use the address shown there. Press Play, drag the timeline to 18:15 and compare the order totals with the report. Use Ctrl+C in the viewer terminal to stop serving. Changing fleet or demand requires a new run. The standalone viewer still supports those controls at [port 8765](http://127.0.0.1:8765/).

4. Run the whole weekday after the short check passes. Keep the computer awake. A day means 86,400 simulated seconds. It does not require waiting 24 wall-clock hours. Leave the simulation terminal running.

```powershell
py -3 -B main.py --run-lsmart-dynamic --days 1 --mode scheduled --seed 42 --fleet 30
py -3 -B main.py --verify-lsmart
```

To export observation tables, pass the full run path printed by the simulation to `--export-lsmart` followed by `--intervals 1 5 15 30 60`. The export creates a new output directory automatically.

To inspect progress during execution, use a second terminal in `Dynamic_Warehouse` once the first poses and planning records exist. Assign the printed run path to `$runDirectory` in that terminal, then use the following command. The same command replays the finished run.

```powershell
py -3 -B main.py --replay-lsmart $runDirectory --port 8766 --start-hour 18
```

During a run the viewer limits requests to a saved prefix, usually a little behind the engine. Drag to the right edge and press Play to follow new data. A live trace is provisional. Reopen the page after verification to check the final totals.

## Acceptance checks

- Require exit code zero and `status.json` with `status` equal to `complete`. Automatic verification runs after execution. The separate verification command repeats the checks and compares the saved evidence hashes.
- For the commands above, the Mac reference had **86 releases and 9,000 ticks** for the evening run and **4,826 releases and 864,000 ticks** for the full day. At 30 robots that gives 270,000 and 25,920,000 robot samples. The 18:00 start clears prior work and preserves the original order IDs. The full day starts at midnight.
- Check `released = pending + active + completed`. The verifier checks release ticks, identity, exclusive service ownership, ordered acknowledgements, every recorded service pose, dwell lengths and movement continuity. The final active and pending work remains censored. Throughput and planner timings may differ across machines and even repeats because planning and physics communicate asynchronously.
- Review `fallbacks`, `trimmed`, `longest_backlogged_gap_s`, `shared_cell_samples` and `projected_edge_swaps`. A projected shared cell can contain two distinct continuous poses. The verifier flags a shared-cell separation at or below 18 cm for investigation. The recorded positions have 1 cm precision. These sample checks cannot certify collision freedom between samples. Review unusual gaps or unexpectedly few completions before using a run as research evidence.
- For an idle control use `--run-lsmart-dynamic --scale 0 --seconds 180 --fleet 10`. Expect zero orders and zero projected moves. For stress testing try `--mode shocks --unmatched --scale 4 --start-hour 18 --fleet 100 --seed 73 --seconds 600`. The default output naming creates a separate directory.
- On failure inspect `status.json`, `engine.log`, `plans.csv` and `events.csv`. A stopped Docker daemon, insufficient memory, an unavailable mount or a missing build can prevent startup. A failed or interrupted run retains partial evidence. Start a new run in a different directory after fixing the problem.

## Mac development

In Terminal inside `Dynamic_Warehouse`, the local native build uses the following commands. The existing Mac runtime can go directly to execution. A new installation needs the Xcode Command Line Tools, Python 3.10–3.13 with pip and an internet connection for the first build.

```sh
bash integration/build_mac.sh
python3 -B main.py --run-lsmart-dynamic --native --start-hour 18 --seconds 900
python3 -B main.py --verify-lsmart
python3 -B main.py --replay-lsmart --port 8766
```

The optional native build stores sources, tools, libraries and binaries under the ignored `../.runtime/dynamic/`. It builds ARGoS beta59 without Qt, uses the upstream differential-drive controller and loop functions, and links the external visualizer to the bundled fmt headers. Rebuild after moving the directory or changing engine code. Docker targets Linux amd64. The Windows workflow above uses the same pinned engine integration.

## Execution and measurement

The [upstream instance generator interface](https://smart-mapf.github.io/lifelong-smart/tutorials/instance_generator.html) and [Python runner](https://smart-mapf.github.io/lifelong-smart/api_py.html) are used at [revision affaa43](https://github.com/smart-mapf/lifelong-smart/tree/affaa43db4faf2595e2126fe26234ce475eee596). The derivative is isolated in [integration](integration/). The source download is checked by SHA-256. The Docker build pins its base image by digest.

1. `--lsmart-dynamic` prepares only the map, starts, manifest and time-ordered demand. The same generator supports `uniform`, `scheduled`, `noisy` and `shocks`. Dynamic runs accept 1–86,400 seconds. Times in `feed.txt` are elapsed ticks, rounded upward from continuous releases. No robot is preassigned. The clock gate buffers only the next timestamp. The complete catalog exists on disk for reproducibility. The planner receives only the current starts and goals over local RPC.
2. Every 20 physics ticks by default, the server assigns eligible released orders by priority and FIFO, skipping occupied pickup sites. It selects the nearest free agent using the LSMART grid heuristic from the committed start, with robot ID breaking ties. An idle robot returns to its own parking cell and can be reassigned on the way. Service sites have one owner. A loaded robot holds its pickup until it can reserve its destination. Reserving a berth throughout its approach can limit throughput. Unoccupied ports in LSMART remain traversable, unlike the standalone terminal-only rule.
3. The planning horizon is ten grid states, the physics clock is 10 Hz and the configured speed limit is 2 m/s. PBS has a 1 s cutoff. The derivative initializes RHCR time, makes single-goal waiting safe in SIPP and checks plan starts, adjacency, vertex and swap conflicts, and goal identity for both solvers. The server holds each goal through the window. An unsafe departure truncates the whole joint prefix and is recorded. An empty movement prefix fails verification. Idle windows may trigger the upstream congestion flag, so it does not stop the run.
4. An ADG commit cut can precede execution. It suppresses duplicate station actions only. A new controller station acknowledgement must match the assigned robot, leg and cell. The controller's own station action includes 20 ticks before acknowledgement. The configured **12 s pickup and 20 s drop** clocks then run on server ticks. Service is checked against physical poses within 4 cm on each axis. Only completed drop service counts as a fulfilled order. The native `total_finished_tasks` field counts ADG goals and is reported separately.

## Output files

| File | Interpretation |
| --- | --- |
| `run.json`, `input.json`, `warehouse.json` | Revision, engine identity, starts, settings, schedule, source and input hashes |
| `demand.csv`, `feed.txt` | Full unassigned catalog and server input. Exclude these from online features |
| `events.csv` | Release, assignment, pickup acknowledgement, pickup end, drop dispatch, drop acknowledgement and completion. Node IDs accompany acknowledgements |
| `orders.csv` | Order-level times in seconds from midnight, service status, owner and fulfillment. Empty fields denote unfinished stages |
| `plans.csv` | Request and response ticks, accepted states, RHCR or PIBT and server turnaround in ms. This includes communication and fallback work |
| `poses.bin` | ARGoS pre-step samples, tick-major then robot ID. Each pair is little-endian signed 16-bit column and row in cm. The 30-robot day occupies 103,680,000 bytes |
| `stats.json`, `engine.log` | Native server metrics and engine diagnostics |
| `verification.json`, `status.json` | Audit counts, output hashes, engine wall time in seconds and completion or failure state |

The [exporter](src/lsmart_recording.py) and viewer sample the recorded poses at one-second boundaries. The final boundary uses the last pre-step pose. Time in the interval tables is elapsed from the cold start. The [warehouse tables](README.md#datasets) use these samples for cell entries, crossings, occupancy and utilization. Stationary non-service time includes turns, controller stops and loaded robots awaiting destination access. This is a proxy for waiting. The station queue counts these agents within five grid steps of their target station. Planning failures in the tables count RHCR fallbacks. Grid-only free-flow and delay fields remain blank. Separate future targets require a complete following window. Use the 10 Hz tape for subsecond analysis.
