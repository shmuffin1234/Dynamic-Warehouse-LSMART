"""Grid geometry. All interfaces use row-major cell IDs."""
import json
from collections import deque
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[1]
ZONES = 'ABCDEF'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


class Floor:
    def __init__(self, spec=None):
        self.spec = spec or read(ROOT / 'maps/floor.json')
        m = self.spec
        self.w, self.h = m['width'], m['height']
        self.blocks, self.pickups = {}, {}
        self.obstacles = set()
        for zone in ZONES:
            data = m['zones'][zone]
            vertical, width = data['axis'] == 'y', data['width']
            blocks, sites = [], []
            for lane in data['lanes']:
                for start, length in data['runs']:
                    rect = (lane, start, width, length) if vertical else (start, lane, length, width)
                    blocks.append(rect)
                    self.block(rect)
                    # Offset the two pick faces so shared aisles have distinct sites.
                    for edge, offset in [(lane-1, 1), (lane+width, length-2)]:
                        x, y = edge, start+offset
                        sites.append(self.cell(x, y) if vertical else self.cell(y, x))
            self.blocks[zone], self.pickups[zone] = blocks, sites
        for rect in m['pack_islands']:
            self.block(rect)
        self.stations = {k: [self.cell(*p) for p in bays] for k, bays in m['stations'].items()}
        self.bays = {p: k for k, bays in self.stations.items() for p in bays}
        self.parking = [self.cell(x, y) for y in m['parking_rows']
                        for a, b in m['parking_ranges'] for x in range(a, b+1)]
        self.intersections = {k: self.rect(*r) for k, r in m['intersections'].items()}
        self.junction = {p: k for k, cells in self.intersections.items() for p in cells}
        size = self.w * self.h
        self.free = self.rect(1, 1, self.w-2, self.h-2) - self.obstacles
        self.parking_set = set(self.parking)
        self.ports = self.parking_set | self.bays.keys()
        self.roads = self.free - self.ports
        self.adj = [()] * size
        self.region = [None] * size
        a, b, c = m['region_splits']
        for p in self.free:
            self.adj[p] = tuple(q for q in self.around(p) if q in self.free)
            x, y = p % self.w, p // self.w
            self.region[p] = ZONES[(x >= a)+(x >= b)+3*(y >= c)]
        self._distance = {}
        self.validate()

    def cell(self, x, y):
        if not (0 <= x < self.w and 0 <= y < self.h):
            raise ValueError(f'Outside floor at {x}, {y}')
        return y*self.w+x

    def around(self, p):
        return p-1, p+1, p-self.w, p+self.w

    def rect(self, x, y, w, h):
        return {self.cell(i, j) for i in range(x, x+w) for j in range(y, y+h)}

    def block(self, rect):
        cells = self.rect(*rect)
        if not cells or cells & self.obstacles:
            raise ValueError(f'Invalid fixture {rect}')
        self.obstacles.update(cells)

    def validate(self):
        sites = self.parking + sum(self.stations.values(), []) + sum(self.pickups.values(), [])
        if len(sites) != len(set(sites)) or not set(sites) <= self.free:
            raise ValueError('Repeated or unreachable service or parking site')
        if (set(self.stations) != {'O1', 'O2', 'O3', 'O4', 'I1', 'I2'}
                or not all(self.stations.values()) or len(self.parking) < 100):
            raise ValueError('Insufficient station capacity or parking')
        for z, points in self.pickups.items():
            if not points or any(self.region[p] != z or
                                 self.obstacles.isdisjoint(self.around(p)) for p in points):
                raise ValueError(f'Invalid pick face in {z}')
        if not self.junction.keys() <= self.roads:
            raise ValueError('Obstruction in crossing')
        # Even with every berth occupied, all roads must connect. Repeat
        # without both junctions to check the bypasses (validation only).
        for allowed in (self.roads, self.roads - self.junction.keys()):
            seen = {min(allowed)}
            stack = list(seen)
            while stack:
                for q in self.adj[stack.pop()]:
                    if q in allowed and q not in seen:
                        seen.add(q)
                        stack.append(q)
            if seen != allowed or any(seen.isdisjoint(self.adj[p]) for p in self.ports):
                raise ValueError('Disconnected road, parking exit or service berth')

    def starts(self, fleet, seed):
        if not 10 <= fleet <= 100:
            raise ValueError('Use 10 to 100 robots')
        return Random(f'{seed}/parking').sample(self.parking, fleet)

    def distances(self, goal):
        """Static shortest paths. Docks and parking are terminals, never shortcuts."""
        if goal not in self._distance:
            dist = [-1] * len(self.adj)
            dist[goal] = 0
            queue = deque([goal])
            while queue:
                p = queue.popleft()
                for q in self.adj[p]:
                    if dist[q] < 0:
                        dist[q] = dist[p] + 1
                        if q in self.roads:
                            queue.append(q)
            self._distance[goal] = dist
        return self._distance[goal]
