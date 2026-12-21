"""Reproducible runs. Diagnostics survive an incomplete horizon."""
import csv
import hashlib
import json
import platform
from dataclasses import astuple, fields
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .demand import Order, schedule
from .floor import ROOT, Floor
from .simulation import Simulation


def output_dir(label):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    return ROOT / 'outputs' / f'{label}-{stamp}-{uuid4().hex[:12]}'


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def snapshot(directory, cfg, seconds):
    directory.mkdir(parents=True, exist_ok=False)
    files = [*sorted((ROOT / 'src').glob('*.py')), ROOT / 'main.py', ROOT / 'experiments/sweep.py',
             ROOT / 'maps/floor.json',
             ROOT / 'config/demand.csv', ROOT / 'config/settings.json']
    write_json(directory / 'input.json', dict(
        config=cfg, seconds=seconds, schedule=schedule(), floor=json.loads((ROOT / 'maps/floor.json').read_text(encoding='utf-8-sig')),
        python=platform.python_version(), platform=platform.platform(),
        sha256={f.relative_to(ROOT).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    ))


def records(directory, sim):
    with (directory/'orders.csv').open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow([f.name for f in fields(Order)] + ['fulfillment_s', 'delay_s'])
        for o in sim.orders:
            writer.writerow((*astuple(o), o.fulfillment_s, o.delay_s))
    with (directory/'planning_failures.csv').open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(('time_s', 'order_id', 'robot', 'reason'))
        writer.writerows(sim.failures)


def run(cfg, seconds, directory, intervals=(), trajectories=True):
    if seconds < 1 or cfg.get('start_s', 0) < 0:
        raise ValueError('Use a positive duration and nonnegative start')
    directory = Path(directory)
    start = perf_counter()
    snapshot(directory, cfg, seconds)
    summary = dict(status='running')
    write_json(directory/'summary.json', summary)
    sim = recorder = None
    try:
        sim = Simulation(Floor(), cfg)
        if intervals:
            from .metrics import Recorder
            recorder = Recorder(directory, sim, intervals, trajectories)
        for _ in range(seconds):
            sim.step()
            if recorder:
                recorder.record(sim)
        summary.update(status='complete')
    except BaseException as error:
        summary.update(status='interrupted' if isinstance(error, KeyboardInterrupt) else 'failed',
                       error=repr(error))
        raise
    finally:
        try:
            if sim is not None:
                summary.update(sim.summary())
                records(directory, sim)
            if recorder:
                recorder.close()
        except BaseException as error:
            summary.update(status='failed', export_error=repr(error))
            raise
        finally:
            summary.update(wall_s=round(perf_counter()-start, 4))
            write_json(directory/'summary.json', summary)
    return summary
