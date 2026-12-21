"""Python 3.8 compatible entry point inside the LSMART engine, cwd = run directory."""
import hashlib
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import threading
import time

import run_lifelong as upstream


def capture(pipe, manifest, log, progress):
    """Stream the official external visualizer. Clock t is sampled before update t."""
    fleet = len(manifest['starts'])
    pack = struct.Struct('<' + 'hh' * fleet)
    with open('poses.bin', 'xb') as trace:
        for line in pipe:
            if not line.startswith(b'{"type":"tick",'):
                log.write(line)
                continue
            frame = json.loads(line)
            agents = frame['agents']
            tick = progress[0]
            if frame['clock'] != tick or len(agents) != fleet:
                raise ValueError('Missing or unordered ARGoS frame at tick %s' % tick)
            values = []
            for i, pose in enumerate(agents):
                if pose['id'] != i:
                    raise ValueError('Robot identity changed in the ARGoS trace')
                # ARGoS x = -row, y = -column. Store cm with the supplied precision.
                values.extend((round(-pose['y'] * 100), round(-pose['x'] * 100)))
            trace.write(pack.pack(*values))
            progress[0] += 1
            if progress[0] % 6000 == 0:
                trace.flush()
                print('ARGoS ticks %d / %d' % (progress[0], manifest['duration_ticks']), flush=True)


def supervise(args, manifest):
    server, client, planner = args
    # ARGoS splits option values containing spaces, including absolute paths.
    client[client.index('-c') + 1] = 'output.argos'
    # Only the ARGoS process needs to emit web frames. The server writes
    # event and planner CSVs directly, avoiding a second unbounded raw log.
    server = ['--visualizer=none' if arg.startswith('--visualizer=') else arg for arg in server]
    server.append('--task_file=feed.txt')
    processes, errors, progress = [], [], [0]
    with open('engine.log', 'xb', buffering=0) as log:
        def start(cmd, pipe=False):
            process = subprocess.Popen(cmd, stdout=subprocess.PIPE if pipe else log, stderr=log)
            processes.append(process)
            return process

        def consume():
            try:
                capture(argos.stdout, manifest, log, progress)
            except BaseException as exc:
                errors.append(exc)

        try:
            manager = start(server)
            time.sleep(1)
            argos = start(client, True)
            reader = threading.Thread(target=consume, daemon=True)
            reader.start()
            rhcr = start(planner)
            last, last_time = -1, time.monotonic()
            while argos.poll() is None:
                if errors:
                    raise errors[0]
                if progress[0] != last:
                    last, last_time = progress[0], time.monotonic()
                if time.monotonic() - last_time > 180:
                    raise RuntimeError('ARGoS clock stalled at %d. Inspect engine.log' % last)
                if manager.poll() is not None or rhcr.poll() is not None:
                    # On normal shutdown the server exits before ARGoS.
                    argos.wait(timeout=30)
                time.sleep(0.1)
            reader.join(timeout=20)
            if errors:
                raise errors[0]
            if argos.returncode or reader.is_alive() or progress[0] != manifest['duration_ticks']:
                raise RuntimeError('Incomplete ARGoS trace (%d ticks). Inspect engine.log' % progress[0])
            if manager.wait(timeout=120) or not Path('stats.json').is_file():
                raise RuntimeError('ExecutionManager failed. Inspect engine.log')
        finally:
            for proc in reversed(processes):
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


def main():
    m = json.loads(Path('run.json').read_text(encoding='utf-8'))
    for name, expected in m['inputs'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != expected:
            raise ValueError('Modified input ' + name)

    def initial(layout, num_agents):
        starts = m['starts']
        if num_agents != len(set(starts)) or len(starts) != num_agents:
            raise ValueError('Invalid starting cells')
        return [(str(p % len(layout[0])), str(p // len(layout[0]))) for p in starts]

    upstream.init_start_locations = initial
    upstream.run_simulator = lambda args, **kwargs: supervise(args, m)
    upstream.run_lifelong_argos(
        map_filepath='warehouse.json', num_agents=len(m['starts']), visualizer='web',
        save_stats=True, stats_name='stats.json', port_num=m['rpc_port'],
        sim_duration=m['duration_ticks'], ticks_per_second=m['ticks_per_second'],
        stop_at_congestion=False, planner='RHCR', solver='PBS', single_agent_solver='SIPP',
        backup_solver='PIBT', task_assigner_type='dynamic_warehouse',
        planning_window=m['planning_window'], sim_window_tick=m['invocation_ticks'],
        seed=m['simulator_seed'], cutoffTime=1, velocity=200.0, rotation=False,
        container=os.environ.get('LSMART_CONTAINER') == 'true')


if __name__ == '__main__':
    def stop(*_):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, stop)
    main()
