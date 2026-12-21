# Dynamic Warehouse / LSMART (Phase 2)

An independent 64 × 48 warehouse simulator with time-dependent inbound and outbound orders, robot dispatch, multi-agent path planning, ARGoS execution and recorded experiment replay.

**[English user guide](SIMULATOR_GUIDE.en.md)** · **[中文使用说明](SIMULATOR_GUIDE.zh-CN.md)** · [Windows quick start](START_HERE.md) · [Model and research datasets](Dynamic_Warehouse/README.md) · [Dynamic LSMART guide](Dynamic_Warehouse/LSMART.md)

![Dynamic Warehouse viewer](Dynamic_Warehouse/visualization/warehouse.png)

## Quick start

Open this repository's root in VS Code. Select a Python 3.10+ interpreter. The Run and Debug menu includes order tests, 24-hour order generation, the LSMART build, a 15-minute test, the full-day experiment, verification, and replay.

On Windows, start Docker Desktop with the Linux container engine, then run in PowerShell.

```powershell
Set-Location .\Dynamic_Warehouse
py -3 -B -m unittest discover -s tests -v
py -3 -B main.py --build-lsmart
py -3 -B main.py --run-lsmart-dynamic --start-hour 18 --seconds 900 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
py -3 -B main.py --replay-lsmart --port 8766
```

Open the [LSMART replay](http://127.0.0.1:8766/). For Python-only order generation use `--lsmart-dynamic`, and for the interactive standalone simulator use `--serve --port 8765`.

## Project files

| File | Purpose |
| --- | --- |
| [Warehouse floor](Dynamic_Warehouse/maps/floor.json) | Rack, station, parking and zone geometry |
| [Demand schedule](Dynamic_Warehouse/config/demand.csv) | Orders per hour and storage-zone distribution |
| [Settings](Dynamic_Warehouse/config/settings.json) | Fleet, demand, service times and station weights |
| [Python code](Dynamic_Warehouse/src/) | Floor, demand, standalone simulator, dynamic LSMART launcher and verification |
| [LSMART integration](Dynamic_Warehouse/integration/) | Order dispatcher, C++ adapter, engine patches and Docker build |
| [Viewer](Dynamic_Warehouse/visualization/) | Browser-based playback and map layers |
| [Tests](Dynamic_Warehouse/tests/) | Order, simulation, launcher and evidence checks |

The dynamic workflow builds its own pinned LSMART engine and generates inputs from this repository. The build runtime and experiment outputs are local and ignored by Git. The optional static probe can also use the historical image built independently from the [Phase 1 congestion benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding).
