"""LSMART map export and the optional static geometry probe."""
import hashlib
import random

from . import static_probe
from .docker_support import docker_executable
from .floor import Floor
from .runner import write_json


def geometry(f, dynamic=False):
    # RHCR precomputes heuristics for endpoint and workstation targets.
    endpoints = sum(f.pickups.values(), []) + (f.parking if dynamic else [])
    tiles = ['.' if p in f.free else '@' for p in range(f.w*f.h)]
    for p in endpoints:
        tiles[p] = 'e'
    for p in f.bays:
        tiles[p] = 'w'
    return dict(name='dynamic_warehouse' if dynamic else 'dynamic_floor_static_probe',
                weight=False, n_row=f.h, n_col=f.w, n_endpoint=len(endpoints),
                n_agent_loc=0, maxtime=2000,
                layout=[''.join(tiles[i:i+f.w]) for i in range(0, len(tiles), f.w)])


def prepare(cfg, directory, duration=90, planner='RHCR', execute=False):
    f = Floor()
    seed, fleet = cfg['seed'], cfg['fleet']
    starts = f.starts(fleet, seed)
    if not 0 <= seed < 2**31 or duration < 1:
        raise ValueError('LSMART requires seed 0..2147483647 and a positive horizon')
    endpoints = sum(f.pickups.values(), [])
    directory.mkdir(parents=True, exist_ok=False)
    maps = directory/'maps'
    maps.mkdir()
    path = maps/static_probe.MAP_NAME
    write_json(path, geometry(f))
    ticks = duration*static_probe.TICKS_PER_SECOND
    count = ticks+2*static_probe.PLANNING_WINDOW+8
    rng = random.Random(f'{seed}/probe')
    bays = sorted(f.bays)
    streams = [[rng.choice(bays if j%2 else endpoints) for j in range(count)] for _ in starts]
    task_path = directory/'tasks.txt'
    static_probe.write_task_file(task_path, streams)
    if static_probe.read_task_file(task_path) != streams:
        raise ValueError('Static goal serialization mismatch')
    manifest = dict(case='static_geometry_probe', dynamic_releases=False, service_model=False,
                    map=path.name, map_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    tasks_sha256=hashlib.sha256(task_path.read_bytes()).hexdigest(),
                    planner=planner, task_assigner=static_probe.PLANNERS[planner], agents=fleet,
                    seed=seed, simulator_seed=seed or 1, starts=starts, duration_s=duration,
                    duration_ticks=ticks, ticks_per_second=static_probe.TICKS_PER_SECOND, invocation_interval_ticks=20,
                    planning_window=static_probe.PLANNING_WINDOW, planner_cutoff_s=1, max_speed_m_s=2,
                    stop_at_congestion=False, simulator_image_name=static_probe.IMAGE)
    write_json(directory/'run.json', manifest)
    print('Prepared static LSMART probe', directory, flush=True)
    if execute:
        try:
            docker = docker_executable()
            manifest['simulator_image_id'] = static_probe.image_id(docker)
        except Exception as error:
            write_json(directory/'status.json', dict(status='failed', stage='docker_setup', error=str(error)))
            raise
        write_json(directory/'run.json', manifest)
        static_probe.run_headless(docker, directory, manifest, maps_dir=maps)
        print('Static probe finished. Inspect status.json, stats.json and the event archives.')
    return manifest
