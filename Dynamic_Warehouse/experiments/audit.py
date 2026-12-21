"""Reconcile an exported execution trace independently of the planner."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.floor import Floor


def check(condition, message):
    if not condition:
        raise ValueError(message)


def audit(folder):
    data = json.loads((folder/'input.json').read_text())
    summary = json.loads((folder/'summary.json').read_text())
    check(summary['status']=='complete', 'Incomplete run')
    cfg = data['config']
    start = cfg.get('start_s', 0)
    end = start+data['seconds']
    f = Floor(data['floor'])
    robots = f.starts(cfg['fleet'], cfg['seed'])
    with (folder/'orders.csv').open(newline='') as file:
        orders = {int(r['order_id']):r for r in csv.DictReader(file)}
    service, distance, waits = Counter(), Counter(), Counter()
    by_hour = defaultdict(Counter)
    entries = total_wait = completed = 0
    with gzip.open(folder/'trajectories.csv.gz', 'rt', newline='') as file:
        rows = csv.reader(file)
        next(rows)
        for t in range(start+1, end+1):
            occupied = {}
            for i, previous in enumerate(robots):
                sec, robot, origin, dest, state, order, queued = next(rows)
                p, q = int(origin), int(dest)
                check(int(sec)==t and int(robot)==i and previous==p, 'Trace gap')
                check(q in f.free and (p==q or q in f.adj[p]), 'Invalid motion')
                check(q not in occupied and occupied.get(p)!=q, 'Collision')
                occupied[q] = p
                robots[i] = q
                entries += p != q
                if state == 'WAITING':
                    total_wait += 1
                    by_hour[(t-1)//3600][f.region[q]] += 1
                if order:
                    number = int(order)
                    row = orders[number]
                    check(row['robot']==robot and float(row['release_s']) <= int(row['assignment_s']) < t,
                          'Invalid assignment or release time')
                    if q in f.bays:
                        check(row['station']==f.bays[q] and dest in (row['pickup'], row['delivery']),
                              'Wrong berth')
                    distance[number] += p != q
                    waits[number] += state=='WAITING'
                    if state in ('PICKING', 'DROPPING_OFF'):
                        picking = state=='PICKING'
                        check(p==q and dest==row['pickup' if picking else 'delivery'], 'Wrong service site')
                        service[number, state] += 1
                        key = 'pickup_s' if picking else 'completion_s'
                        if row[key]:
                            stop = int(row[key])
                            check(stop-cfg['pickup_s' if picking else 'dropoff_s'] < t <= stop, 'Service time')
                else:
                    check(q not in f.bays, 'Unassigned robot in station')
            check(len(occupied)==cfg['fleet'], 'Missing robot')
        check(next(rows, None) is None, 'Extra frame')
    for number, row in orders.items():
        check(float(row['release_s'])<=end, 'Unreleased order')
        check((distance[number], waits[number])==(int(row['distance']), int(row['wait_s'])), 'Order motion')
        if row['completion_s']:
            completed += 1
            check(service[number, 'PICKING']==cfg['pickup_s'] and
                  service[number, 'DROPPING_OFF']==cfg['dropoff_s'], 'Incomplete service')
            elapsed = int(row['completion_s'])-int(row['assignment_s'])
            check(elapsed==int(row['free_flow_s'])+int(row['delay_s'])+cfg['pickup_s']+cfg['dropoff_s'],
                  'Delay mismatch')
    check(completed==summary['completed'] and total_wait==summary['robot_wait_s'], 'Summary mismatch')
    check(len(orders)==completed+summary['pending']+summary['active']==summary['released'], 'Order loss')
    sums = defaultdict(Counter)
    with (folder/'features.csv').open(newline='') as file:
        for row in csv.DictReader(file):
            sums[row['interval_s']].update({k:int(row[k]) for k in
                ('arrivals', 'completed', 'distance_cells', 'waiting_robot_s')})
    for totals in sums.values():
        check(totals==Counter(arrivals=len(orders), completed=completed, distance_cells=entries,
                              waiting_robot_s=total_wait), 'Interval aggregation mismatch')
    return dict(robot_seconds=cfg['fleet']*data['seconds'], completed=completed,
                moves=entries, wait_s=total_wait, wait_by_hour=by_hour)


def audit_sweep(folder):
    """Check matched inputs and conservation without needing compressed poses."""
    with (folder/'runs.csv').open(newline='') as file:
        rows = list(csv.DictReader(file))
    check(rows and len({r['run'] for r in rows}) == len(rows), 'Empty or duplicate sweep rows')
    streams, volumes = {}, {}
    totals = Counter()
    hashes = None
    for row in rows:
        run = folder / row['run']
        data = json.loads((run/'input.json').read_text(encoding='utf-8'))
        cfg = data['config']
        summary = json.loads((run/'summary.json').read_text(encoding='utf-8'))
        check(row['status'] == summary['status'] == 'complete', f'Incomplete run {run.name}')
        check(int(row['seconds']) == summary['seconds'] == data['seconds'], 'Truncated horizon')
        check(all(str(cfg[k]) == row[k] for k in ('mode', 'seed', 'fleet')), 'Input mismatch')
        if hashes is None:
            hashes = data['sha256']
        check(hashes == data['sha256'], 'Mixed input or simulator revisions')
        start = cfg.get('start_s', 0)
        end = start + data['seconds']
        digest = hashlib.sha256()
        counts = Counter()
        with (run/'orders.csv').open(newline='') as file:
            last_id = -1
            for order in csv.DictReader(file):
                number = int(order['order_id'])
                check(number > last_id, 'Repeated or unordered order')
                last_id = number
                fields = ('order_id', 'release_s', 'pickup', 'delivery', 'kind', 'priority', 'zone', 'station')
                digest.update(repr(tuple(order[k] for k in fields)).encode())
                release = float(order['release_s'])
                check(start <= release <= end, 'Release outside run')
                counts['released'] += 1
                if not order['assignment_s']:
                    check(order['status'] == 'PENDING', 'Missing assignment')
                    counts['pending'] += 1
                    continue
                assignment = int(order['assignment_s'])
                check(release <= assignment < end, 'Premature or out-of-range assignment')
                if not order['completion_s']:
                    check(order['status'] != 'COMPLETED', 'Missing completion')
                    counts['active'] += 1
                    continue
                finish = int(order['completion_s'])
                check(assignment < int(order['pickup_s']) < finish <= end, 'Invalid timestamps')
                travel = int(order['free_flow_s']) + int(order['delay_s'])
                check(finish-assignment == travel+cfg['pickup_s']+cfg['dropoff_s'], 'Duration mismatch')
                counts['completed'] += 1
        with (run/'planning_failures.csv').open(newline='') as file:
            for failure in csv.DictReader(file):
                counts['failed_attempts'] += 1
                counts['interval_retries'] += 'Trying safe intervals' in failure['reason']
        for key in ('active', 'pending', 'completed', 'released', 'failed_attempts'):
            check(counts[key] == int(row[key]) == summary[key], f'{run.name} disagrees on {key}')
        totals.update(counts)
        condition = (start, end, cfg['scale'], cfg['seed'])
        signature = digest.hexdigest()
        check(streams.setdefault((*condition, cfg['mode']), signature) == signature, 'Fleet-dependent demand')
        if cfg['match_volume'] and start % 86400 == end % 86400 == 0:
            check(volumes.setdefault(condition, counts['released']) == counts['released'], 'Daily volume mismatch')
    return dict(runs=len(rows), release_streams=len(streams), **totals)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    p.add_argument('--sweep', action='store_true', help='Check a matched batch of order ledgers')
    args = p.parse_args()
    print(json.dumps((audit_sweep if args.sweep else audit)(args.directory), indent=2))
