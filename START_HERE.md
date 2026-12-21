# Dynamic Warehouse on Windows

Open this repository's root in VS Code and select a Python 3.10+ interpreter. Use **Run and Debug** (Ctrl+Shift+D), select an option, and click the green Run button.

## Daily workflow

| Run option | What it does |
| --- | --- |
| 0. Test order generator | Runs the six automated order generation tests. |
| Generate orders | Produces a synthetic 24-hour order catalog in a new result folder. |
| 1. Build LSMART | Builds the Docker image on first use or after engine changes. |
| 2. Run LSMART (15 minutes) | Runs a 30-robot evening test from 18:00 to 18:15. |
| 3. Verify LSMART | Audits the most recently completed dynamic LSMART experiment. |
| 4. View LSMART | Opens the most recently completed recording at [port 8766](http://127.0.0.1:8766/). |
| Run LSMART (24 hours) | Runs the full simulated day. |
| Open standalone warehouse | Opens the independent simulator at [port 8765](http://127.0.0.1:8765/). |

Start Docker Desktop before building or running LSMART. A fresh output directory is generated automatically each time. The terminal prints its full path, and the Run command includes verification.

To view an earlier recording, select **View historical LSMART** and enter its existing directory under `Dynamic_Warehouse/outputs/`. Use **Verify historical LSMART** to recheck an earlier experiment. Stop a viewer with the red Stop button in VS Code before opening another viewer on the same port.

## Files

- [English user guide](SIMULATOR_GUIDE.en.md)
- [中文使用说明](SIMULATOR_GUIDE.zh-CN.md)
- [Warehouse source, configuration and tests](Dynamic_Warehouse/README.md)
- [LSMART commands and evidence guide](Dynamic_Warehouse/LSMART.md)
- [Separate Phase 1 congestion benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding)

The dynamic warehouse builds its own LSMART engine. Experiment output folders include the input snapshot and verification evidence for each run. The optional static compatibility test can use the Phase 1 image built from the separate repository.

Existing historical experiment directories can be copied to `Dynamic_Warehouse/outputs/` for local replay or verification.
