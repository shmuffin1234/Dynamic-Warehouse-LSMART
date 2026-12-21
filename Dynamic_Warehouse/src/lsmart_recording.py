"""Read the real ARGoS trace and order ledger, without executing a grid simulation."""
import csv
import struct
from collections import deque
from dataclasses import replace
from pathlib import Path

from .dynamic_lsmart import TPS, digest
from .floor import read
from .lsmart_report import check, inputs
from .planning import DROP, IDLE, PARK, PICK, TO_DROP, TO_PICK, WAIT
from .simulation import Robot


class Recording:
    """One-second views of the 10 Hz tape, with time relative to the cold start."""
    def __init__(self, directory):
        self.directory = Path(directory)
        self.manifest, self.demand, self.jobs = inputs(self.directory)
        self.floor, self.cfg = self.demand.floor, self.demand.cfg
        self.start = 0
        self.offset = self.cfg.get('start_s', 0)
        self.length = self.manifest['duration_ticks']//TPS
        self.frame = struct.Struct('<'+'hh'*len(self.manifest['starts']))
        self.verified = False
        self.reset()
        self.refresh()

    def reset(self):
        self.positions = {'events.csv': 0, 'plans.csv': 0}
        self.events_queue, self.plans = deque(), deque()
        self.last_plan = self.t = self.completed = 0
        self.robots = [Robot(i, p, p) for i, p in enumerate(self.manifest['starts'])]
        self.phase = [IDLE]*len(self.robots)
        self.orders, self.failures, self.events, self.pending = [], [], [], set()
        self.released, self.finished = [], []
        self.planning_ms = 0

    def append_rows(self, name, queue):
        # The engine may currently be writing a row. Defer partial lines.
        path = self.directory/name
        if not path.exists() or path.stat().st_size == self.positions[name]:
            return
        with path.open('rb') as f:
            f.seek(self.positions[name])
            raw = f.read()
        end = raw.rfind(b'\n')+1
        if end:
            rows = csv.reader(raw[:end].decode('ascii').splitlines())
            if not self.positions[name]:
                next(rows)
            for row in rows:
                queue.append((int(row[0]), *row[1:]))
            self.positions[name] += end

    def refresh(self):
        status = read(self.directory/'status.json')['status']
        if status in ('failed', 'interrupted', 'prepared'):
            raise ValueError('A running or verified dynamic LSMART trace is required')
        if not self.verified and (self.directory/'verification.json').is_file():
            report = read(self.directory/'verification.json')
            check(report['result'] == 'passed', 'Unverified recording')
            for name in ('run.json', 'events.csv', 'plans.csv', 'poses.bin', 'stats.json'):
                check(digest(self.directory/name) == report['sha256'][name], 'Trace changed: '+name)
            self.verified = True
        self.append_rows('events.csv', self.events_queue)
        self.append_rows('plans.csv', self.plans)
        if self.verified:
            self.available = self.length
        else:
            check(status == 'running', 'Run --verify-lsmart on this recording first')
            # Server flushes the ledger every 100 ticks. Only display a prefix
            # known to be closed, even if the pose writer is several ticks ahead.
            if self.plans:
                self.last_plan = int(self.plans[-1][1])
            path = self.directory/'poses.bin'
            count = path.stat().st_size//self.frame.size if path.exists() else 0
            self.available = max(0, (min(count, self.last_plan//100*100)-1)//TPS)
        return self.available

    def apply(self, tick, name, oid, robot, *_):
        oid, robot = int(oid), int(robot)
        if name == 'release':
            self.pending.add(oid)
            self.orders.append(oid)
            self.released.append(self.jobs[oid])
            return
        r = self.robots[robot]
        when = self.offset + tick/TPS
        if name == 'assign':
            self.pending.remove(oid)
            r.order = replace(self.jobs[oid], assignment_s=when, robot=robot)
            self.phase[robot] = TO_PICK
        elif name == 'at_pickup':
            self.phase[robot] = PICK
        elif name == 'pickup':
            r.order.pickup_s = when
            self.phase[robot] = WAIT
        elif name == 'dispatch_drop':
            self.phase[robot] = TO_DROP
        elif name == 'at_drop':
            self.phase[robot] = DROP
        elif name == 'complete':
            r.order.completion_s = when
            self.finished.append(r.order)
            self.completed += 1
            r.order, self.phase[robot] = None, IDLE

    def step(self):
        if self.t >= self.available:
            raise ValueError('Past the last available ARGoS frame')
        self.t += 1
        t = self.t*TPS
        self.released, self.finished, self.events = [], [], []
        while self.events_queue and self.events_queue[0][0] <= t:
            self.apply(*self.events_queue.popleft())
        self.planning_ms = 0
        while self.plans and int(self.plans[0][1]) <= t:
            _, tick, solver, _, ms = self.plans.popleft()
            self.planning_ms += float(ms)
            if solver == 'PIBT':
                self.failures.append(int(tick))
        # The external visualizer captures immediately before each step.
        # The final clock boundary uses the final available sample.
        self.trace.seek(min(t, self.length*TPS-1)*self.frame.size)
        xy = self.frame.unpack(self.trace.read(self.frame.size))
        for i, r in enumerate(self.robots):
            p = r.cell
            q = (xy[2*i+1]+50)//100*self.floor.w+(xy[2*i]+50)//100
            state = self.phase[i]
            if r.order is None:
                state = IDLE if q == r.home else PARK
            if state in (TO_PICK, TO_DROP, PARK) and p == q:
                state = WAIT
            queue = None
            if r.order and state == WAIT:
                goal = r.order.delivery if r.order.pickup_s is not None else r.order.pickup
                if goal in self.floor.bays and self.floor.distances(goal)[q] <= 5:
                    queue = self.floor.bays[goal]
            r.cell, r.state = q, state
            self.events.append((i, p, q, state, r.order.order_id if r.order else None, queue))

    def __enter__(self):
        self.trace = (self.directory/'poses.bin').open('rb')
        return self

    def __exit__(self, *_):
        self.trace.close()


def export(directory, output, intervals, trajectories):
    """Reuse window aggregates, never attach a grid travel baseline to physical runs."""
    from .metrics import Recorder
    with Recording(directory) as stream:
        check(stream.verified, 'Wait for verification before exporting')
        output.mkdir(parents=True, exist_ok=False)
        recorder = Recorder(output, stream, intervals, trajectories)
        try:
            for _ in range(stream.length):
                stream.step()
                recorder.record(stream)
        finally:
            recorder.close()
