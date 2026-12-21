"""One-second synchronous execution with an independent movement validator."""
import heapq
from collections import deque
from dataclasses import dataclass, field
from time import perf_counter

from .demand import DAY, Demand, Order, ReleaseGate
from .planning import DROP, IDLE, PARK, PICK, TO_DROP, TO_PICK, WAIT, NoPath, Planner, nearest


@dataclass(slots=True)
class Robot:
    id: int
    home: int
    cell: int
    steps: deque = field(default_factory=deque)
    order: Order | None = None
    state: str = IDLE
    wait_s: int = 0
    busy_s: int = 0
    distance: int = 0
    service_s: int = 0
    stopped_s: int = 0
    leg_s: int = 0
    leg_limit: int = 0


def validate_moves(floor, robots, actions):
    if len(actions) != len(robots):
        raise RuntimeError('Missing robot move')
    occupied = {}
    for r, (q, state) in zip(robots, actions):
        p = r.cell
        if q not in floor.free or (p != q and q not in floor.adj[p]):
            raise RuntimeError(f'Invalid move {p} to {q}')
        if q in occupied or occupied.get(p) == q:
            raise RuntimeError(f'Vertex or edge-swap conflict at {q}')
        occupied[q] = p
        if state not in (WAIT, IDLE, PARK, TO_PICK, TO_DROP, PICK, DROP):
            raise RuntimeError('Unknown robot action')
        if state == IDLE and (q != r.home or r.order is not None):
            raise RuntimeError('Idle robot outside its parking bay or with an active order')
        if q in floor.parking_set and q != r.home:
            raise RuntimeError('Another robot owns this parking bay')
        if q in floor.bays:
            o = r.order
            if (not o or floor.bays[q] != o.station or
                    (q, state) not in ((o.pickup, TO_PICK), (o.pickup, PICK),
                                       (o.delivery, TO_DROP), (o.delivery, DROP))):
                raise RuntimeError('Invalid station occupancy')
        if state in (PICK, DROP):
            if not r.order or p != q or q != (r.order.pickup if state == PICK else r.order.delivery):
                raise RuntimeError('Invalid service location')
        elif (p == q) != (state in (WAIT, IDLE)):
            raise RuntimeError('Movement and state disagree')


class Simulation:
    def __init__(self, floor, cfg, *, source=None, planner=None, assign=nearest):
        self.floor, self.cfg = floor, cfg
        if any(type(cfg[k]) is not int or cfg[k] < 1 for k in ('pickup_s', 'dropoff_s', 'search_slack_s', 'search_nodes')):
            raise ValueError('Service durations and search slack must be positive integer seconds')
        self.demand = Demand(floor, cfg)
        self.t = self.start = cfg.get('start_s', 0)
        if source is None:
            source = self.demand.arrivals(self.start//DAY)
            if self.start:
                source = (pair for pair in source if pair[0] > self.start)
        self.gate = ReleaseGate(source)
        self.planner, self.assign = planner or Planner(floor, cfg), assign
        self.robots = [Robot(i, p, p) for i, p in enumerate(floor.starts(cfg['fleet'], cfg['seed']))]
        self.orders, self.pending, self.failures = [], [], []
        self.completed = self.wait_s = self.peak_pending = 0
        self.planning_ms = self.total_planning_ms = 0.0
        self.events, self.finished = [], []
        self.dispatch_stall = 0
        self.release()

    def release(self):
        self.released = self.gate.advance(self.t)
        for order in self.released:
            heapq.heappush(self.pending, (not order.priority, order.release_s, order.order_id, order))
        self.orders.extend(self.released)
        self.peak_pending = max(self.peak_pending, len(self.pending))

    def dispatch(self):
        if not self.pending:
            return
        available = [r for r in self.robots if r.order is None]
        while available and self.pending:
            order = self.pending[0][-1]
            if order.release_s > self.t:
                raise RuntimeError('Assignment before release')
            for r in self.assign(self.floor, order.pickup, available):
                start = perf_counter()
                try:
                    steps = self.planner.plan(self.t, r, order)
                except NoPath as e:
                    self.failures.append((self.t, order.order_id, r.id, str(e)))
                    continue
                finally:
                    ms = (perf_counter()-start)*1000
                    if getattr(self.planner, 'diagnostics', None):
                        self.failures.extend(self.planner.diagnostics)
                        self.planner.diagnostics.clear()
                    self.planning_ms += ms
                    self.total_planning_ms += ms
                heapq.heappop(self.pending)
                available.remove(r)
                order.robot, order.assignment_s, order.status = r.id, self.t, 'ASSIGNED'
                order.free_flow_s = (self.floor.distances(order.pickup)[r.cell]
                                     + self.floor.distances(order.delivery)[order.pickup])
                r.steps, r.order = steps, order
                r.stopped_s = r.leg_s = self.dispatch_stall = 0
                r.leg_limit = self.floor.distances(order.pickup)[r.cell] + self.cfg['search_slack_s']
                break
            else:
                self.dispatch_stall += 1
                if self.dispatch_stall > self.cfg['search_slack_s']:
                    raise RuntimeError('Dispatch deadlock. See planning failures')
                break

    def step(self):
        self.planning_ms = 0.0
        self.dispatch()
        actions = [r.steps[0] if r.steps else (r.cell, IDLE) for r in self.robots]
        validate_moves(self.floor, self.robots, actions)
        self.t += 1
        self.planner.advance(self.t)
        self.events, self.finished = [], []
        active = 0
        for r, (q, state) in zip(self.robots, actions):
            p, o = r.cell, r.order
            if r.steps:
                r.steps.popleft()
            r.cell, r.state = q, state
            r.distance += p != q
            queued = None
            if state == WAIT:
                r.wait_s += 1
                self.wait_s += 1
                r.stopped_s += 1
                if r.stopped_s > self.cfg['search_slack_s']:
                    raise RuntimeError(f'Suspected deadlock for robot {r.id}')
            else:
                r.stopped_s = 0
            if state in (TO_PICK, TO_DROP, WAIT, PARK):
                r.leg_s += 1
                if r.leg_s > r.leg_limit:
                    raise RuntimeError(f'Suspected livelock for robot {r.id}')
            if o:
                r.busy_s += 1
                o.distance += p != q
                o.wait_s += state == WAIT
                target = o.delivery if o.pickup_s is not None else o.pickup
                if state == WAIT and target in self.floor.bays and self.floor.distances(target)[q] <= 5:
                    queued = o.station
                if state in (PICK, DROP):
                    if (state == PICK) != (o.pickup_s is None):
                        raise RuntimeError('Service out of sequence')
                    o.status = state
                    r.service_s += 1
                    if not r.steps or r.steps[0][1] != state:
                        required = self.cfg['pickup_s' if state == PICK else 'dropoff_s']
                        if r.service_s != required:
                            raise RuntimeError('Incorrect service duration')
                        r.service_s = 0
                        if state == PICK:
                            o.pickup_s, o.status = self.t, 'IN_TRANSIT'
                            goal = o.delivery
                        else:
                            o.completion_s, o.status = self.t, 'COMPLETED'
                            self.completed += 1
                            self.finished.append(o)
                            r.order, goal = None, r.home
                        r.leg_s = 0
                        r.leg_limit = self.floor.distances(goal)[q] + self.cfg['search_slack_s']
                active += r.order is not None
            if not r.steps and (r.cell != r.home or r.order is not None):
                raise RuntimeError(f'Plan ended prematurely for robot {r.id}')
            self.events.append((r.id, p, q, state, o.order_id if o else None, queued))
        self.release()
        if len(self.orders) != len(self.pending) + active + self.completed:
            raise RuntimeError('Order conservation failed')

    def summary(self):
        done = [o for o in self.orders if o.completion_s is not None]
        def mean(attr):
            return round(sum(getattr(o, attr) for o in done)/len(done), 3) if done else None
        elapsed = self.t - self.start
        p95 = sorted(o.fulfillment_s for o in done)[(95*len(done)-1)//100] if done else None
        return dict(seconds=elapsed, released=len(self.orders), pending=len(self.pending),
                    peak_pending=self.peak_pending, active=sum(r.order is not None for r in self.robots),
                    completed=self.completed, completed_per_hour=round(self.completed*3600/(elapsed or 1), 3),
                    robot_wait_s=self.wait_s, busy_fraction=round(sum(r.busy_s for r in self.robots)/
                                                                 ((elapsed or 1)*len(self.robots)), 5),
                    p95_fulfillment_s=round(p95, 3) if done else None,
                    mean_fulfillment_s=mean('fulfillment_s'), mean_free_flow_s=mean('free_flow_s'),
                    mean_delay_s=mean('delay_s'), mean_order_wait_s=mean('wait_s'),
                    planning_ms=round(self.total_planning_ms, 3), failed_attempts=len(self.failures))
