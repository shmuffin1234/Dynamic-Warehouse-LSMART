"""Prioritized space-time A*. Only currently assigned work is visible here."""
from collections import deque
from heapq import heappop, heappush

IDLE = 'IDLE'
TO_PICK = 'TRAVEL_TO_PICKUP'
PICK = 'PICKING'
TO_DROP = 'TRAVEL_TO_DROPOFF'
DROP = 'DROPPING_OFF'
WAIT = 'WAITING'
PARK = 'RETURN_TO_PARKING'


class NoPath(RuntimeError):
    pass


class SearchLimit(NoPath):
    pass


def nearest(floor, pickup, robots):
    distance = floor.distances(pickup)
    return sorted(robots, key=lambda r: (distance[r.cell], r.id))


class Planner:
    """Each accepted route reserves the full cycle through return to a private bay."""
    def __init__(self, floor, cfg):
        self.floor, self.cfg = floor, cfg
        # End time -> {reserved cell: previous cell}. Also catches reverse edges.
        self.table = {}
        self.diagnostics = []

    def reserve(self, start, cell, steps, remove=False):
        for t, (q, _) in enumerate(steps, start+1):
            row = self.table.setdefault(t, {})
            if remove:
                if row.pop(q) != cell:
                    raise RuntimeError('Incorrect reservation rollback')
            else:
                if q in row or row.get(cell) == q:
                    raise RuntimeError(f'Invalid reservation at {q}, t={t}')
                row[q] = cell
            cell = q

    def _slot(self, goal, t, service, limit):
        """Earliest contiguous service slot with a possible departure."""
        if not service:
            return t
        while t <= limit:
            for second in range(t+service, t-1, -1):
                if goal in self.table.get(second, ()):
                    t = second+1
                    break
            else:
                row = self.table.get(t+service+1, {})
                if any(q in self.floor.roads and q not in row and row.get(goal) != q
                       for q in self.floor.adj[goal]):
                    return t
                t += 1
        raise NoPath(f'No service slot at {goal} by {limit}')

    def leg(self, source, goal, start, service):
        """Search (time, cell) with an admissible distance and service lower bound."""
        floor, table = self.floor, self.table
        dist = floor.distances(goal)
        limit = start + dist[source] + self.cfg['search_slack_s']
        earliest = self._slot(goal, start+dist[source], service, limit)
        queue = [(earliest, dist[source], start, source)]
        parent = {(start, source): None}
        while queue:
            if len(parent) > self.cfg['search_nodes']:
                raise SearchLimit(f'Search budget exceeded from {source} to {goal} at {start}')
            _, _, t, p = heappop(queue)
            if p == goal and t >= earliest:
                path = []
                while t > start:
                    path.append(p)
                    p = parent[t, p]
                    t -= 1
                path.reverse()
                return path
            nt = t+1
            reserved = table.get(nt, {})
            # Waiting on a dock after service would consume extra capacity.
            for q in (*floor.adj[p], p):
                if q != goal and q not in floor.roads and not (q == p and p in floor.parking_set):
                    continue
                if (nt+dist[q] > limit or q in reserved or reserved.get(p) == q
                        or (nt, q) in parent):
                    continue
                if q == goal:
                    if nt < earliest:
                        continue
                    earliest = self._slot(goal, nt, service, limit)
                    if nt < earliest:
                        continue
                parent[nt, q] = p
                heappush(queue, (max(earliest, nt+dist[q]), dist[q], nt, q))
        raise NoPath(f'No safe route {source} to {goal} at {start}')

    def interval_leg(self, source, goal, start, service):
        """Fallback SIPP. Earlier arrival dominates later arrivals in one safe interval."""
        dist = self.floor.distances(goal)
        limit = start + dist[source] + self.cfg['search_slack_s']
        earliest = self._slot(goal, start+dist[source], service, limit)
        if source == goal and earliest == start:
            return []
        # Sparse per-cell safe intervals. Waits are reconstructed only on success.
        occupied = {}
        for t in range(start+1, min(limit, max(self.table, default=start))+1):
            for q in self.table.get(t, ()):
                occupied.setdefault(q, []).append(t)

        intervals = {}

        def safe(p):
            if p not in intervals:
                windows = []
                lo = start+1
                for t in occupied.get(p, ()):
                    if t > lo:
                        windows.append((lo, t-1))
                    lo = t+1
                if lo <= limit:
                    windows.append((lo, limit))
                intervals[p] = windows
            return intervals[p]

        end = min(occupied.get(source, [limit+1]))-1
        if source in self.floor.bays or source == goal:
            end = start
        queue = [(earliest, dist[source], start, source, end)]
        best = {(source, end): start}
        parents = {}
        while queue:
            _, _, t, p, until = heappop(queue)
            if best[p, until] < t:
                continue
            if p == goal and t >= earliest:
                path = []
                while t > start:
                    prev, before = parents[p, t]
                    path.append(p)
                    path.extend([prev]*(t-before-1))
                    p, t = prev, before
                return path[::-1]
            if len(parents) > self.cfg['search_nodes']:
                raise NoPath(f'Interval budget exceeded from {source} to {goal} at {start}')
            for q in self.floor.adj[p]:
                if q != goal and q not in self.floor.roads:
                    continue
                for lo, hi in safe(q):
                    if lo > until+1:
                        break
                    arrival = max(t+1, lo)
                    if arrival > hi or best.get((q, hi), limit+1) <= arrival:
                        continue
                    if self.table.get(arrival, {}).get(p) == q:
                        arrival += 1
                    if q == goal:
                        try:
                            arrival = self._slot(q, arrival, service, limit)
                            # A later slot can coincide with a reverse edge.
                            if self.table.get(arrival, {}).get(p) == q:
                                arrival = self._slot(q, arrival+1, service, limit)
                        except NoPath:
                            break
                    if (arrival > min(hi, until+1, limit-dist[q]) or
                            best.get((q, hi), limit+1) <= arrival):
                        continue
                    best[q, hi] = arrival
                    parents[q, arrival] = p, t
                    heappush(queue, (max(earliest, arrival+dist[q]), dist[q], arrival, q, hi))
        raise NoPath(f'No safe interval from {source} to {goal} at {start}')

    def plan(self, t, robot, order):
        """Replace a return trip atomically. Failed searches leave it intact."""
        self.reserve(t, robot.cell, robot.steps, remove=True)
        steps = deque()
        cell = robot.cell
        try:
            for goal, travel, action, duration in (
                (order.pickup, TO_PICK, PICK, self.cfg['pickup_s']),
                (order.delivery, TO_DROP, DROP, self.cfg['dropoff_s']),
                (robot.home, PARK, None, 0),
            ):
                try:
                    path = self.leg(cell, goal, t+len(steps), duration)
                except SearchLimit as error:
                    self.diagnostics.append((t, order.order_id, robot.id, f'{error}. Trying safe intervals'))
                    path = self.interval_leg(cell, goal, t+len(steps), duration)
                for q in path:
                    steps.append((q, travel if q != cell else WAIT))
                    cell = q
                steps.extend([(goal, action)] * duration)
        except Exception:
            self.reserve(t, robot.cell, robot.steps)
            raise
        self.reserve(t, robot.cell, steps)
        return steps

    def advance(self, second):
        self.table.pop(second, None)
