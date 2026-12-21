"""Prepare a reproducible demand feed and run the clocked LSMART engine."""
import csv
import hashlib
import math
import os
import platform
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from .demand import DAY, Demand, ReleaseGate
from .floor import ROOT, Floor, read
from .docker_support import bind_mount, docker_executable
from .lsmart import geometry
from .runner import snapshot, write_json

REVISION = 'affaa43db4faf2595e2126fe26234ce475eee596'
ARCHIVE_SHA = '5178b44ac6674b3f65e9f564af9186a0c0fabb1890e0ce38320b55682cb0792e'
RUNTIME = ROOT.parent / '.runtime' / 'dynamic'
INTEGRATION = ROOT / 'integration'
TPS = 10


def latest_completed_run(output_root=None):
    output_root = Path(output_root) if output_root is not None else ROOT / 'outputs'
    runs = []
    for status_path in output_root.glob('*/status.json'):
        try:
            status = read(status_path)
            if not isinstance(status, dict) or status.get('status') != 'complete':
                continue
            manifest = read(status_path.with_name('run.json'))
            if isinstance(manifest, dict) and manifest.get('engine') == 'dynamic_warehouse':
                directory = status_path.parent
                runs.append((status_path.stat().st_mtime_ns, directory.name, directory))
        except (OSError, ValueError):
            continue
    if not runs:
        raise FileNotFoundError(f'No completed LSMART runs in {output_root}. Run LSMART first.')
    return max(runs)[2]


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def engine_version():
    files = sorted(p for p in INTEGRATION.rglob('*') if p.is_file() and
                   (p.name == 'Dockerfile' or p.suffix in ('.h', '.cpp', '.py')))
    return hashlib.sha256(''.join(p.name + digest(p) for p in files).encode()).hexdigest()


def image():
    return 'dynamic-warehouse-lsmart:' + engine_version()[:12]


def build():
    docker = docker_executable()
    upstream = RUNTIME/'upstream'
    upstream.mkdir(parents=True, exist_ok=True)
    archive = upstream/'lsmart.tar.gz'
    if not archive.exists() or digest(archive) != ARCHIVE_SHA:
        url = 'https://codeload.github.com/smart-mapf/lifelong-smart/tar.gz/' + REVISION
        with urlopen(url, timeout=180) as response:
            archive.write_bytes(response.read())
    if digest(archive) != ARCHIVE_SHA:
        raise RuntimeError('Upstream archive checksum mismatch')
    subprocess.run([docker, 'build', '--platform', 'linux/amd64', '--tag', image(),
                    '--build-context', 'upstream='+str(upstream), str(INTEGRATION)], check=True)
    print('Built', image())


def orders_for(demand, start, seconds):
    gate = ReleaseGate(demand.arrivals(start//DAY))
    gate.advance(start)
    return gate.advance(start + seconds)


def prepare(cfg, seconds, directory):
    seed, fleet, start = cfg['seed'], cfg['fleet'], cfg.get('start_s', 0)
    if not (0 <= seed < 2**31 and 1 <= seconds <= DAY and 0 <= start < DAY):
        raise ValueError('Use a seed in 0..2147483647 and 1..86400 simulation seconds')
    if any(type(cfg[k]) is not int or cfg[k] < 1 for k in ('pickup_s', 'dropoff_s')):
        raise ValueError('Service durations must be positive whole seconds')
    floor = Floor()
    starts = floor.starts(fleet, seed)
    jobs = orders_for(Demand(floor, cfg), start, seconds)
    snapshot(directory, cfg, seconds)
    write_json(directory/'warehouse.json', geometry(floor, dynamic=True))
    with (directory/'feed.txt').open('w', encoding='ascii') as feed, \
            (directory/'demand.csv').open('w', newline='', encoding='utf-8') as catalog:
        print(fleet, TPS, seconds*TPS, cfg['pickup_s']*TPS, cfg['dropoff_s']*TPS, len(jobs), file=feed)
        writer = csv.writer(catalog)
        writer.writerow(('order_id', 'release_s', 'release_tick', 'kind', 'zone', 'station',
                         'pickup', 'delivery', 'priority'))
        for j in jobs:
            tick = math.ceil((j.release_s-start)*TPS)
            print(tick, j.order_id, j.pickup, j.delivery, int(j.priority), file=feed)
            writer.writerow((j.order_id, j.release_s, tick, j.kind, j.zone, j.station,
                             j.pickup, j.delivery, int(j.priority)))
    manifest = dict(engine='dynamic_warehouse', revision=REVISION, integration_sha256=engine_version(),
                    planner='RHCR', solver='PBS', single_agent='SIPP', fallback='PIBT',
                    invocation_ticks=20, planning_window=10, ticks_per_second=TPS, starts=starts,
                    duration_ticks=seconds*TPS, simulator_seed=seed or 1, rpc_port=8182,
                    inputs={name:digest(directory/name) for name in
                            ('input.json', 'warehouse.json', 'feed.txt', 'demand.csv')})
    write_json(directory/'run.json', manifest)
    write_json(directory/'status.json', dict(status='prepared', orders=len(jobs)))
    print('Prepared', len(jobs), 'unassigned orders in', directory, flush=True)
    return manifest


def command(directory, manifest, native):
    if native:
        engine = RUNTIME/'engine'
        deps = RUNTIME/'deps'
        if not (engine/'server/build/ExecutionManager').is_file():
            raise RuntimeError('Build the native LSMART runtime first')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            manifest['rpc_port'] = sock.getsockname()[1]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (engine, RUNTIME/'python'))),
                   PATH=str(deps/'libexec')+os.pathsep+os.environ['PATH'], LSMART_CONTAINER='false',
                   DYLD_LIBRARY_PATH=str(deps/'lib/argos3'),
                   ARGOS_PLUGIN_PATH=os.pathsep.join(map(str, (deps/'lib/argos3',
                       engine/'plugins/visualizers/external_visualizer/build'))))
        manifest['native_binaries'] = {name:digest(engine/name) for name in
                                       ('server/build/ExecutionManager', 'planner/RHCR/build/lifelong')}
        return [sys.executable, '-B', str(INTEGRATION/'launch.py')], env
    docker = docker_executable()
    result = subprocess.run([docker, 'image', 'inspect', '--format', '{{.Id}}', image()],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Start Docker Desktop and run main.py --build-lsmart\n' + result.stderr)
    manifest['image_id'] = result.stdout.strip()
    return [docker, 'run', '--rm', '--init', '--network', 'none', '--platform', 'linux/amd64',
            '--mount', bind_mount(directory, '/workspace'), '--workdir', '/workspace',
            manifest['image_id'], 'python3', '-B', '/usr/project/dynamic.py'], None


def execute(cfg, seconds, directory, native=False):
    directory = Path(directory).resolve()
    m = prepare(cfg, seconds, directory)
    m.update(runtime='native' if native else 'docker', host=platform.platform())
    start = time.perf_counter()
    status = directory/'status.json'
    try:
        cmd, env = command(directory, m, native)
        write_json(directory/'run.json', m)
        write_json(status, dict(status='running'))
        subprocess.run(cmd, env=env, cwd=directory, check=True)
        elapsed = time.perf_counter()-start
        from .lsmart_report import verify
        summary = verify(directory)
        write_json(status, dict(status='complete', runtime_s=elapsed, **summary))
        return summary
    except BaseException as exc:
        state = 'interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed'
        write_json(status, dict(status=state, runtime_s=time.perf_counter()-start, error=str(exc)))
        raise
