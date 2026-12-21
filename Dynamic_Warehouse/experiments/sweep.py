"""Run a matched factorial design, retaining a status row for every attempt."""
import argparse
import csv
import itertools
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from time import perf_counter

from src.demand import MODES, settings
from src.runner import output_dir, run

FLEETS = (10, 20, 30, 50, 75, 100)
SCALES = dict(low=0.35, medium=1.0, high=1.75)


def trial(job):
    output, start_hour, seconds, fleet, mode, seed, level = job
    cfg = settings(start_s=start_hour*3600, fleet=fleet, mode=mode, seed=seed, scale=SCALES[level],
                   match_volume=True)
    name = f'{fleet}-{mode}-{seed}-{level}'
    folder = output/name
    try:
        summary = run(cfg, seconds, folder)
    except Exception as e:
        summary = (json.loads((folder/'summary.json').read_text())
                   if (folder/'summary.json').exists() else dict(status='failed', error=repr(e)))
    return dict(run=name, fleet=fleet, mode=mode, seed=seed, level=level, scale=SCALES[level],
                start_hour=start_hour, **summary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fleets', nargs='+', type=int, choices=FLEETS, default=FLEETS)
    p.add_argument('--levels', nargs='+', choices=SCALES, default=list(SCALES))
    p.add_argument('--seeds', nargs='+', type=int, default=[42, 73])
    p.add_argument('--modes', nargs='+', choices=MODES, default=MODES)
    p.add_argument('--start-hour', type=int, default=0, choices=range(24))
    p.add_argument('--seconds', type=int, default=86400)
    p.add_argument('--workers', type=int, default=1)
    p.add_argument('--output', type=Path)
    args = p.parse_args()
    if args.seconds < 1 or args.workers < 1:
        p.error('Use a positive duration and worker count')
    axes = (args.fleets, args.modes, args.seeds, args.levels)
    if any(len(axis) != len(set(axis)) for axis in axes):
        p.error('Duplicate conditions')
    output = args.output or output_dir('sweep')
    output.mkdir(parents=True, exist_ok=False)
    jobs = [(output, args.start_hour, args.seconds, *case) for case in itertools.product(*axes)]
    print(output, len(jobs), 'conditions', flush=True)
    t = perf_counter()
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        with (output/'status.jsonl').open('w', encoding='utf-8') as status:
            futures = [pool.submit(trial, job) for job in jobs]
            for future in as_completed(futures):
                row = future.result()
                print(json.dumps(row), file=status, flush=True)
                rows.append(row)
                if row['status'] != 'complete':
                    print(row, flush=True)
    rows.sort(key=lambda r: (r["fleet"], r["mode"], r["seed"], r["scale"]))
    with (output/'runs.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, dict.fromkeys(k for r in rows for k in r))
        w.writeheader()
        w.writerows(rows)
    print('Elapsed seconds', round(perf_counter()-t, 3))
    return int(any(r['status'] != 'complete' for r in rows))


if __name__ == '__main__':
    raise SystemExit(main())
