"""Execution adapter for the optional static LSMART probe."""
import gzip
import json
import subprocess
import time
import uuid

from .docker_support import bind_mount
from .floor import read as read_json
from .runner import write_json

# The optional probe uses the separately built Phase 1 image. Its map and
# goal streams are generated from the Phase 2 floor for each run.
IMAGE = "lsmart-congestion-benchmark:0.1"
MAP_NAME = "unified_warehouse.json"
MAP_IN_DOCKER = "/benchmark_maps/" + MAP_NAME
PLANNERS = {"RHCR": "windowed", "PBS": "distinct_one_goal", "TPBS": "one_goal"}
TICKS_PER_SECOND = 10
PLANNING_WINDOW = 10


def write_task_file(path, streams):
    """LSMART task_file format, with one list of location tuples per robot."""
    with path.open("w", encoding="ascii", newline="\n") as output:
        output.write(f"{len(streams)}\n")
        for stream in streams:
            output.write(";".join(f"{cell},-1,0,0" for cell in stream) + "\n")


def read_task_file(path):
    with path.open(encoding="ascii") as source:
        count = int(next(source))
        streams = [[int(entry.split(",", 1)[0]) for entry in line.strip().split(";")] for line in source]
    if len(streams) != count:
        raise ValueError("Task file fleet size differs from the number of streams")
    return streams


def image_id(docker):
    result = subprocess.run(
        [docker, "image", "inspect", "--format", "{{.Id}}", IMAGE],
        capture_output=True, text=True, timeout=15,
    )
    if result.returncode:
        raise RuntimeError(f"The static probe requires the Phase 1 benchmark Docker image. Build it from the separate Multi-Agent-Path-Finding repository.\n{result.stderr.strip()}")
    return result.stdout.strip()


def simulator_options(manifest):
    return [
        f"--map_filepath={MAP_IN_DOCKER}", f"--num_agents={manifest['agents']}",
        f"--planner={manifest['planner']}", f"--task_assigner_type={manifest['task_assigner']}",
        f"--sim_duration={manifest['duration_ticks']}", f"--ticks_per_second={TICKS_PER_SECOND}",
        f"--sim_window_tick={manifest['invocation_interval_ticks']}", f"--planning_window={PLANNING_WINDOW}",
        f"--cutoffTime={manifest['planner_cutoff_s']}",
        f"--seed={manifest.get('simulator_seed', manifest['seed'])}",
        f"--velocity={manifest['max_speed_m_s'] * 100}",
        "--n_threads=1", "--stop_at_congestion=false", "--rotation=false",
    ]


def docker_run_args(docker, output, name, *, maps_dir):
    return [
        docker, "run", "--rm", "--init", "--platform", "linux/amd64", "--name", name,
        "--mount", bind_mount(maps_dir, "/benchmark_maps", read_only=True),
        "--mount", bind_mount(output, "/run_data"), "--env", "LSMART_BENCHMARK_RUN=/run_data",
    ]


def stop_container(docker, name):
    try:
        return subprocess.run([docker, "stop", "--time", "5", name], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None


def archive_events(output, raw_name, gzip_name, event_types):
    """Keep native event payloads verbatim, separate from simulator text logs."""
    raw = output / (raw_name + ".raw")
    if not raw.exists():
        return {}
    counts = {}
    with (raw.open(encoding="utf-8", errors="replace") as source,
          (output / (raw_name + ".log")).open("w", encoding="utf-8") as log,
          gzip.open(output / gzip_name, "wt", encoding="utf-8", compresslevel=4) as events):
        for line in source:
            data = None
            if line.startswith("{") and line.rstrip().endswith("}"):
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    pass
            if isinstance(data, dict):
                name = data.get("type")
                if name in event_types:
                    events.write(line)
                    counts[name] = counts.get(name, 0) + 1
                continue
            log.write(line)
    raw.unlink()
    return counts


def run_headless(docker, output, manifest, timeout=None, *, maps_dir):
    name = "lsmart-static-probe-" + uuid.uuid4().hex[:10]
    command = docker_run_args(docker, output, name, maps_dir=maps_dir) + [
        manifest["simulator_image_id"], "python3", "-u", "run_lifelong.py", *simulator_options(manifest),
        "--container=True", "--visualizer=web", "--save_stats=True",
    ]
    status = {"mode": "headless", "status": "running", "container": name}
    write_json(output / "status.json", status)
    start = time.monotonic()
    try:
        with (output / "simulator.log").open("wb") as log:
            result = subprocess.run(
                command, stdout=log, stderr=subprocess.STDOUT,
                timeout=timeout if timeout is not None else max(60, 4 * manifest["duration_s"]),
            )
        status["docker_exit_code"] = result.returncode
        if result.returncode:
            raise RuntimeError(f"Docker exited with code {result.returncode}. See simulator.log and server.log.")
        stats = read_json(output / "stats.json")
        if not stats["success"] or stats.get("benchmark_observed_ticks") != manifest["duration_ticks"]:
            raise RuntimeError("LSMART stopped before the requested duration")
        status["status"] = "complete"
    except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt, RuntimeError, ValueError) as error:
        stop_container(docker, name)
        status.update(status="failed", error=str(error) or type(error).__name__)
        raise
    finally:
        status["wall_time_s"] = round(time.monotonic() - start, 3)
        status["tick_events"] = archive_events(output, "argos", "ticks.jsonl.gz", {"tick"}).get("tick", 0)
        status["server_events"] = archive_events(
            output, "server", "server_events.jsonl.gz", {"goal_reached", "state_change", "stats"},
        )
        if status["status"] == "complete" and status["tick_events"] != manifest["duration_ticks"]:
            status.update(status="failed", error="The official pose stream is incomplete")
        write_json(output / "status.json", status)
    if status["status"] != "complete":
        raise RuntimeError(status["error"])
    return stats
