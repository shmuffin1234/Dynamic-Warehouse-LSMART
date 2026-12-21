"""Independent checks on LSMART's server ledger and physical ARGoS samples."""
import csv
import math
import mmap
import struct
from collections import Counter
from pathlib import Path

from .demand import Demand
from .dynamic_lsmart import REVISION, TPS, digest, orders_for
from .floor import Floor, read
from .lsmart import geometry
from .runner import write_json

STAGES = ('release', 'assign', 'at_pickup', 'pickup', 'dispatch_drop', 'at_drop', 'complete')
POSE = struct.Struct('<hh')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def inputs(directory):
    m = read(directory/'run.json')
    check(m['engine'] == 'dynamic_warehouse' and m['revision'] == REVISION, 'Wrong LSMART run type')
    for name in ('input.json', 'warehouse.json', 'feed.txt', 'demand.csv'):
        check(digest(directory/name) == m['inputs'][name], f'Input changed: {name}')
    data = read(directory/'input.json')
    cfg = data['config']
    f = Floor(data['floor'])
    check(m['starts'] == f.starts(cfg['fleet'], cfg['seed']), 'Starting cells differ')
    check(m['ticks_per_second'] == TPS and m['duration_ticks'] == data['seconds']*TPS, 'Clock mismatch')
    check(geometry(f, dynamic=True) == read(directory/'warehouse.json'), 'LSMART map differs')
    demand = Demand(f, cfg, data['schedule'])
    jobs = orders_for(demand, cfg.get('start_s', 0), data['seconds'])
    with (directory/'demand.csv').open(encoding='utf-8', newline='') as file:
        rows = list(csv.DictReader(file))
    check(len(rows) == len(jobs), 'Order count differs from the seed')
    feed = (directory/'feed.txt').read_text(encoding='ascii').splitlines()
    expected = [cfg['fleet'], TPS, m['duration_ticks'], cfg['pickup_s']*TPS, cfg['dropoff_s']*TPS, len(rows)]
    check(len(feed) == len(rows)+1 and list(map(int, feed[0].split())) == expected, 'Invalid feed header')
    for job, row, line in zip(jobs, rows, feed[1:]):
        tick = math.ceil((job.release_s-cfg.get('start_s', 0))*TPS)
        expected = [tick, job.order_id, job.pickup, job.delivery, int(job.priority)]
        check(list(map(int, line.split())) == expected and
              all(str(v) == row[k] for k, v in zip(('release_tick', 'order_id', 'pickup', 'delivery', 'priority'), expected))
              and math.isclose(float(row['release_s']), job.release_s, abs_tol=1e-8, rel_tol=0)
              and (row['kind'], row['zone'], row['station']) == (job.kind, job.zone, job.station),
              f'Demand mismatch at order {job.order_id}')
    return m, demand, {job.order_id: job for job in jobs}


def events(directory):
    with (directory/'events.csv').open(encoding='ascii', newline='') as file:
        reader = csv.reader(file)
        check(next(reader, []) == ['tick', 'event', 'order_id', 'robot', 'cell', 'node'], 'Bad event header')
        for tick, name, oid, robot, cell, node in reader:
            yield int(tick), name, int(oid), int(robot), int(cell), int(node)


def check_plans(directory, stats, m):
    with (directory/'plans.csv').open(encoding='ascii', newline='') as file:
        plans = list(csv.DictReader(file))
    ticks = [int(p['request_tick']) for p in plans]
    invocations = stats['planner_invoke_ticks']
    check(ticks and len(ticks) == stats['n_planner_invokes'] == len(invocations) and invocations[0] == 0,
          'Missing planning cycle')
    for i, (t, a, p) in enumerate(zip(ticks, invocations, plans)):
        check(a <= t <= int(p['return_tick']) <= m['duration_ticks'] and
              (not i or a >= invocations[i-1]+m['invocation_ticks']) and
              (not i or t > ticks[i-1]) and p['solver'] in ('RHCR', 'PIBT') and
              1 <= int(p['accepted_states']) <= m['planning_window'] and
              0 <= float(p['turnaround_ms']) < math.inf, f'Invalid planning cycle {i}')
    # No dynamic run may silently succeed with a stream of empty joint prefixes.
    check(not any(int(p['accepted_states']) == 1 for p in plans), 'A plan could not advance safely')
    fallbacks = sum(p['solver'] == 'PIBT' for p in plans)
    trimmed = sum(int(p['accepted_states']) < m['planning_window'] for p in plans)
    check(stats['dynamic_warehouse']['plans'] == len(plans) and
          stats['dynamic_warehouse']['fallbacks'] == fallbacks and
          stats['dynamic_warehouse']['trimmed'] == trimmed, 'Planner totals differ')
    return plans, set(ticks), fallbacks, trimmed


def check_ledger(directory, m, demand, jobs, requests, poses):
    cfg, f = demand.cfg, demand.floor
    times = {oid:{} for oid in jobs}
    owners, active = {}, {}
    agents = {}
    nodes = [-1]*cfg['fleet']
    counts = Counter()
    last = peak = max_error = 0
    last_progress = None
    max_gap = 0
    service = {'at_pickup': cfg['pickup_s']*TPS, 'at_drop': cfg['dropoff_s']*TPS}
    for t, name, oid, i, site, node in events(directory):
        msg = f'Order {oid}, {name} at tick {t}'
        check(last <= t <= m['duration_ticks'] and oid in jobs, msg + ' is outside the trace')
        last = t
        history, job = times[oid], jobs[oid]
        check(len(history) < len(STAGES) and STAGES[len(history)] == name, msg + ' out of order')
        check(site == (job.pickup if len(history)<4 else job.delivery), msg + ' at wrong site')
        if name == 'release':
            check(t == math.ceil((job.release_s-cfg.get('start_s', 0))*TPS) and i == -1, msg + ' incorrect release')
        elif name == 'assign':
            check(0 <= i < len(nodes) and i not in active and t in requests and site not in owners,
                  msg + ' double booking or wrong clock')
            owners[site] = i
            active[i] = oid
            agents[oid] = i
        else:
            check(active.get(i) == oid and agents[oid] == i, msg + ' incorrect owner')
            if name == 'dispatch_drop':
                check(t in requests and site not in owners and owners.pop(job.pickup) == i, msg + ' busy site')
                owners[site] = i
            check(owners.get(site) == i, msg + ' site ownership lost')
        if name in service:
            check(node > nodes[i] and t < m['duration_ticks'], msg + ' invalid controller node')
            nodes[i] = node
            # Check every available pose during service, including truncated service.
            row, col = divmod(site, f.w)
            for k in range(t, min(t + service[name], m['duration_ticks'])):
                x, y = POSE.unpack_from(poses, (k*len(nodes)+i)*POSE.size)
                error = max(abs(x-col*100), abs(y-row*100))
                check(error <= 4, msg + f' robot {i} away from target at tick {k}')
                max_error = max(max_error, error)
        else:
            check(node == -1, msg + ' unexpected node')
        if name in ('pickup', 'complete'):
            arrival = 'at_pickup' if name == 'pickup' else 'at_drop'
            check(t-history[arrival] == service[arrival], msg + ' incorrect dwell')
            if name == 'complete':
                del owners[site], active[i]
        history[name] = t
        counts[name] += 1
        peak = max(peak, counts['release']-counts['assign'])
        if last_progress is None and counts['release'] > counts['complete']:
            last_progress = t
        if name == 'complete':
            max_gap = max(max_gap, t-last_progress)
            last_progress = t if counts['release'] > counts['complete'] else None
    check(counts['release'] == len(jobs), 'Unreleased orders')
    for oid, history in times.items():
        for at, end in [('at_pickup', 'pickup'), ('at_drop', 'complete')]:
            if at in history and history[at]+service[at] <= m['duration_ticks']:
                check(end in history, f'Order {oid} missed service completion')
    totals = dict(ticks=m['duration_ticks'], released=len(jobs), assigned=len(agents),
                  picked=counts['pickup'], completed=counts['complete'])
    pending = len(jobs)-len(agents)
    if last_progress is not None:
        max_gap = max(max_gap, m['duration_ticks']-last_progress)
    check(len(jobs) == pending+len(active)+counts['complete'], 'Lost orders')
    return times, agents, dict(**totals, pending=pending, active=len(active), peak_pending=peak,
                               pickup_acks=counts['at_pickup'], delivery_acks=counts['at_drop'],
                               max_service_axis_error_cm=max_error,
                               longest_backlogged_gap_s=max_gap/TPS)


def check_motion(poses, floor, starts):
    """Scan every 10 Hz pose. Rounded grid conflicts are diagnostics, not a physics proof."""
    fleet = len(starts)
    previous = list(starts)
    xy = [(p % floor.w * 100, p // floor.w * 100) for p in starts]
    moves = shared = swaps = 0
    min_shared = math.inf
    unpack = struct.Struct('<'+'hh'*fleet)
    width = floor.w
    for tick in range(len(poses)//unpack.size):
        frame = unpack.unpack_from(poses, tick*unpack.size)
        occupied, edges = {}, set()
        for i in range(fleet):
            x, y = frame[2*i], frame[2*i+1]
            px, py = xy[i]
            if (tick == 0 and (x, y) != (px, py)) or (px-x)**2+(py-y)**2 > 22**2:
                raise ValueError(f'Pose discontinuity at {tick} for robot {i}')
            xy[i] = x, y
            p = previous[i]
            q = (y+50)//100*width+(x+50)//100
            if q in occupied:
                shared += 1
                a, b = occupied[q]
                min_shared = min(min_shared, math.hypot(x-a, y-b))
                check(min_shared > 18, f'Close contact in projected cell {q} at tick {tick}')
            occupied[q] = xy[i]
            if p != q:
                if q not in floor.adj[p]:
                    raise ValueError(f'Invalid projected edge at {tick} for robot {i}')
                swaps += (q, p) in edges
                edges.add((p, q))
                previous[i] = q
                moves += 1
    check(swaps == 0, 'Projected edge swap detected')
    return dict(robot_samples=len(poses)//POSE.size, projected_moves=moves,
                min_shared_cell_separation_cm=round(min_shared, 2) if shared else None,
                shared_cell_samples=shared, projected_edge_swaps=swaps)


def export_orders(directory, demand, jobs, times, agents):
    start = demand.cfg.get('start_s', 0)
    with (directory/'orders.csv').open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(['order_id', 'kind', 'zone', 'station', 'pickup', 'delivery', 'priority',
                         'release_s', 'robot', 'assignment_s', 'pickup_ack_s', 'pickup_s',
                         'dispatch_drop_s', 'drop_ack_s', 'completion_s', 'fulfillment_s', 'status'])
        for oid, j in jobs.items():
            h = times[oid]
            elapsed = start+h['complete']/TPS-j.release_s if 'complete' in h else None
            writer.writerow([oid, j.kind, j.zone, j.station, j.pickup, j.delivery, j.priority,
                             j.release_s, agents.get(oid),
                             *(start+h[k]/TPS if k in h else None for k in STAGES[1:]), elapsed,
                             ('COMPLETED' if elapsed is not None else 'ACTIVE' if oid in agents else 'PENDING')])


def verify(directory):
    directory = Path(directory)
    m, demand, jobs = inputs(directory)
    stats = read(directory/'stats.json')
    check(stats['success'] and stats['dynamic_warehouse']['ticks'] == m['duration_ticks'],
          'LSMART did not complete the requested clock')
    plans, requests, fallbacks, trimmed = check_plans(directory, stats, m)
    size = m['duration_ticks']*len(m['starts'])*POSE.size
    check((directory/'poses.bin').stat().st_size == size, 'Missing or extra ARGoS samples')
    with (directory/'poses.bin').open('rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as poses:
        times, agents, totals = check_ledger(directory, m, demand, jobs, requests, poses)
        motion = check_motion(poses, demand.floor, m['starts'])
    for key in ('ticks', 'released', 'assigned', 'picked', 'completed'):
        check(totals[key] == stats['dynamic_warehouse'][key], 'Server ledger mismatch: ' + key)
    summary = dict(**totals, **motion, plans=len(plans), fallbacks=fallbacks, trimmed=trimmed,
                   native_adg_tasks=stats['total_finished_tasks'],
                   simulated_s=m['duration_ticks']/TPS)
    report = directory/'verification.json'
    if not report.is_file():
        export_orders(directory, demand, jobs, times, agents)
    hashes = {name:digest(directory/name) for name in
              ('run.json', 'events.csv', 'plans.csv', 'poses.bin', 'stats.json', 'orders.csv')}
    if report.is_file():
        check(read(report)['sha256'] == hashes, 'Recorded evidence changed since previous verification')
    else:
        write_json(report, dict(result='passed', summary=summary, sha256=hashes))
    return summary
