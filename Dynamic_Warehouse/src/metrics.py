"""Streaming CSV observations. Snapshots contain only events through their cutoff."""
import csv
import gzip
from collections import Counter
from contextlib import ExitStack

from .floor import ZONES
from .planning import DROP, PICK, WAIT

COLUMNS = {
    'features': 'arrivals inbound priority completed completed_per_hour pending_mean pending_peak '
                'pending_end active_end backlog_end busy_fraction waiting_robot_s distance_cells '
                'mean_fulfillment_s mean_free_flow_s mean_delay_s planning_ms failed_attempts',
    'regions': 'zone releases occupancy_robot_s wait_robot_s inflow outflow',
    'od': 'pickup_region delivery_region orders',
    'flows': 'from_region to_region crossings',
    'cells': 'cell occupancy_s wait_s',
    'edges': 'from_cell to_cell crossings',
    'intersections': 'name occupied_cell_s utilization',
    'stations': 'station service_s utilization mean_queue peak_queue',
    'robots': 'robot distance_cells busy_s wait_s',
}


class Window:
    """Small per-minute counters, mergeable into longer intervals."""
    def __init__(self):
        self.sums = Counter()
        self.peaks = Counter()
        self.cells = Counter()
        self.wait = Counter()
        self.edges = Counter()
        self.flows = Counter()
        self.od = Counter()

    def absorb(self, other):
        for key, counts in vars(other).items():
            if key == 'peaks':
                self.peaks |= counts
            else:
                getattr(self, key).update(counts)

    def tick(self, sim):
        f = sim.floor
        c = self.sums
        c['duration'] += 1
        c['planning'] += sim.planning_ms
        c['pending'] += len(sim.pending)
        self.peaks['pending'] = max(self.peaks['pending'], len(sim.pending))
        for o in sim.released:
            self.od[f.region[o.pickup], f.region[o.delivery]] += 1
            c['arrivals'] += 1
            c['inbound'] += o.kind == 'inbound'
            c['priority'] += o.priority
            c['zone', o.zone] += 1
        for o in sim.finished:
            c['done'] += 1
            c['fulfillment'] += o.fulfillment_s
            if o.free_flow_s is not None:
                c['free_flow'] += o.free_flow_s
                c['delay'] += o.delay_s
        queue = Counter()
        for i, p, q, state, order, station in sim.events:
            self.cells[q] += 1
            if p != q:
                self.edges[p, q] += 1
                c['move', i] += 1
                if f.region[p] != f.region[q]:
                    self.flows[f.region[p], f.region[q]] += 1
            if order is not None:
                c['busy', i] += 1
            if state == WAIT:
                self.wait[q] += 1
                c['wait', i] += 1
            if state in (PICK, DROP) and q in f.bays:
                c['service', f.bays[q]] += 1
            if station:
                queue[station] += 1
        for name, size in queue.items():
            c['queue', name] += size
            self.peaks[name] = max(self.peaks[name], size)


class Recorder:
    def __init__(self, directory, sim, intervals, trajectories=True):
        self.files = ExitStack()
        self.sim = sim
        self.writers = {}
        self.windows = {m*60: Window() for m in intervals}
        self.minute = Window()
        self.failures = 0
        try:
            for name, cols in COLUMNS.items():
                file = self.files.enter_context((directory/f'{name}.csv').open('w', newline='', encoding='utf-8'))
                self.writers[name] = csv.writer(file)
                self.writers[name].writerow(['interval_s', 'start_s', 'end_s', *cols.split()])
            self.targets = csv.writer(self.files.enter_context(
                (directory/'targets.csv').open('w', newline='', encoding='utf-8')))
            self.targets.writerow(['interval_s', 'as_of_s', 'target_end_s', 'next_wait_robot_s',
                                   'next_peak_pending', 'next_completed',
                                   *[f'next_wait_{z}_s' for z in ZONES],
                                   *[f'next_peak_queue_{s}' for s in sim.floor.stations]])
            self.trajectory = None
            if trajectories:
                file = self.files.enter_context(gzip.open(directory/'trajectories.csv.gz', 'wt',
                                                         encoding='utf-8', newline='', compresslevel=2))
                self.trajectory = csv.writer(file)
                self.trajectory.writerow(['time_s', 'robot', 'from_cell', 'cell', 'state', 'order_id', 'queued_station'])
        except Exception:
            self.files.close()
            raise

    def record(self, sim):
        if self.trajectory:
            self.trajectory.writerows((sim.t, *e) for e in sim.events)
        self.minute.tick(sim)
        self.minute.sums['failures'] += len(sim.failures)-self.failures
        self.failures = len(sim.failures)
        if (sim.t-sim.start) % 60 == 0:
            self.flush()

    def flush(self, final=False):
        for width, w in self.windows.items():
            w.absorb(self.minute)
            if w.sums['duration'] and (final or w.sums['duration'] == width):
                self.export(width, w)
                self.windows[width] = Window()
        self.minute = Window()

    def close(self):
        try:
            self.flush(final=True)
        finally:
            self.files.close()

    def export(self, width, w):
        sim = self.sim
        c, f = w.sums, sim.floor
        duration = c['duration']
        start = sim.t-duration
        prefix = (width, start, sim.t)

        def put(dataset, *values):
            self.writers[dataset].writerow((*prefix, *values))

        def mean(key):
            return c[key]/c['done'] if c['done'] and key in c else None

        busy = sum(c['busy', r.id] for r in sim.robots)
        backlog = len(sim.orders)-sim.completed
        waiting = sum(w.wait.values())
        put('features', c['arrivals'], c['inbound'], c['priority'], c['done'], c['done']*3600/duration,
            c['pending']/duration, w.peaks['pending'], len(sim.pending), backlog-len(sim.pending), backlog,
            busy/(duration*len(sim.robots)), waiting, sum(w.edges.values()), mean('fulfillment'),
            mean('free_flow'), mean('delay'), c['planning'], c['failures'])
        population, waits, inflow, outflow = Counter(), Counter(), Counter(), Counter()
        for p, ticks in w.cells.items():
            population[f.region[p]] += ticks
            waits[f.region[p]] += w.wait[p]
            put('cells', p, ticks, w.wait[p])
        for (p, q), count in w.edges.items():
            put('edges', p, q, count)
        for (a, b), count in w.flows.items():
            inflow[b] += count
            outflow[a] += count
            put('flows', a, b, count)
        for z in ZONES:
            put('regions', z, c['zone', z], population[z], waits[z], inflow[z], outflow[z])
            for destination in ZONES:
                put('od', z, destination, w.od[z, destination])
        for name, area in f.intersections.items():
            occupied = sum(w.cells[p] for p in area)
            put('intersections', name, occupied, occupied/(duration*len(area)))
        for name, bays in f.stations.items():
            service = c['service', name]
            put('stations', name, service, service/(duration*len(bays)), c['queue', name]/duration, w.peaks[name])
        for r in sim.robots:
            put('robots', r.id, c['move', r.id], c['busy', r.id], c['wait', r.id])
        # Only close a target when a full following interval has actually elapsed.
        if duration == width and start >= sim.start+width:
            self.targets.writerow([width, start, sim.t, waiting, w.peaks['pending'], c['done'],
                                   *[waits[z] for z in ZONES], *[w.peaks[s] for s in f.stations]])
