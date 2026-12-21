"""Minute-resolved NHPP with separate streams for releases, marks and shocks."""
import csv
import math
import random
from dataclasses import dataclass
from functools import lru_cache

from .floor import ROOT, ZONES, read

MODES = ('uniform', 'scheduled', 'noisy', 'shocks')
DAY = 86400


def settings(**changes):
    cfg = read(ROOT / 'config/settings.json')
    cfg.update({k: v for k, v in changes.items() if v is not None})
    return cfg


def schedule(path=ROOT / 'config/demand.csv'):
    with path.open(encoding='utf-8-sig') as file:
        rows = []
        end = 0
        for row in csv.DictReader(file):
            a, b = float(row['start_hour'])*60, float(row['end_hour'])*60
            rate, inbound = float(row['orders_per_hour']), float(row['inbound_fraction'])
            shares = [float(row[z])/100 for z in ZONES]
            if not (a == end < b <= 1440 and a.is_integer() and b.is_integer()
                    and math.isfinite(rate) and rate >= 0 and 0 <= inbound <= 1
                    and min(shares) >= 0 and math.isclose(sum(shares), 1)):
                raise ValueError(f'Invalid demand segment {row}')
            rows.append((int(a), int(b), rate, shares, inbound))
            end = b
        if end != 1440:
            raise ValueError('Schedule must cover 24 hours')
        return rows


@dataclass(slots=True)
class Order:
    order_id: int
    release_s: float
    kind: str
    zone: str
    station: str
    pickup: int
    delivery: int
    priority: bool
    pickup_zone: str = ''
    delivery_station: str = ''
    status: str = 'PENDING'
    robot: int | None = None
    assignment_s: int | None = None
    pickup_s: int | None = None
    completion_s: int | None = None
    distance: int = 0
    free_flow_s: int | None = None
    wait_s: int = 0

    @property
    def fulfillment_s(self):
        if self.completion_s is not None:
            return self.completion_s - self.release_s

    @property
    def delay_s(self):
        if self.completion_s is not None:
            return self.distance + self.wait_s - self.free_flow_s


@dataclass(frozen=True, slots=True)
class Minute:
    rate: float
    shares: tuple
    inbound: float
    outbound_weights: tuple


def normalize(values):
    total = sum(values)
    return tuple(x/total for x in values)


class Demand:
    def __init__(self, floor, cfg, rows=None):
        self.floor, self.cfg = floor, cfg
        self.rows = schedule() if rows is None else rows
        self.validate()
        self.base_volume = sum((b-a)*rate/60 for a, b, rate, *_ in self.rows)
        self.uniform_inbound = sum((b-a)*rate*f/60 for a, b, rate, _, f in self.rows) / (self.base_volume or 1)
        self.sites = {}
        for z, cells in floor.pickups.items():
            # Stable SKU popularity ranks, independent of order marks and fleet.
            pool = cells.copy()
            random.Random(f"{cfg['seed']}/sku/{z}").shuffle(pool)
            skew = 0 if cfg['mode'] == 'uniform' else cfg['pickup_skew']
            self.sites[z] = (pool, [(1+i)**-skew for i in range(len(pool))])
        self.day = lru_cache(maxsize=2)(self._day)

    def validate(self):
        c = self.cfg
        if (any(type(c[k]) is not int for k in ('start_weekday', 'noise_period_min', 'surges_per_day'))
                or any(type(m) is not int for m in c['surge_minutes'])
                or not all(math.isfinite(v) for v in [c['weekend_scale'], c['pickup_skew'],
                                                      c['zone_spike'], c['station_spike'], *c['surge_factor']])
                or c['mode'] not in MODES or not math.isfinite(c['scale']) or c['scale'] < 0
                or c['start_weekday'] not in range(7) or c['weekend_scale'] < 0
                or not 0 <= c['transition_min'] <= min(b-a for a, b, *_ in self.rows)
                or c['pickup_skew'] < 0 or c['noise_period_min'] < 1
                or c['surges_per_day'] < 0 or min(c['zone_spike'], c['station_spike']) < 1
                or not 1 <= c['surge_minutes'][0] <= c['surge_minutes'][1] <= 1440
                or not 1 <= c['surge_factor'][0] <= c['surge_factor'][1]
                or not all(0 <= c[k] <= 1 for k in ('daily_variation', 'fluctuation',
                                                     'priority_probability', 'weekend_mix_uniform'))):
            raise ValueError('Invalid demand configuration')
        for k, prefix in [('station_weights', 'O'), ('inbound_weights', 'I')]:
            weights = c[k]
            if (set(weights) != {s for s in self.floor.stations if s.startswith(prefix)}
                    or not all(math.isfinite(w) and w >= 0 for w in weights.values())
                    or sum(weights.values()) <= 0):
                raise ValueError(f'Invalid {k}')

    def _baseline(self, weekend):
        c = self.cfg
        if c['mode'] == 'uniform':
            yield from [(self.base_volume/24, (1/6,)*6, self.uniform_inbound)] * 1440
            return
        half = c['transition_min']/2
        mix = c['weekend_mix_uniform'] if weekend else 0
        for i, (a, b, rate, shares, inbound) in enumerate(self.rows):
            for minute in range(a, b):
                # Blend at bin midpoints around each boundary, including midnight.
                offset = minute + 0.5
                if min(offset-a, b-offset) < half:
                    neighbor = i-1 if offset-a < half else (i+1) % len(self.rows)
                    _, _, rate2, shares2, inbound2 = self.rows[neighbor]
                    w = (half-min(offset-a, b-offset))/(2*half)
                    r = rate*(1-w)+rate2*w
                    probs = [x*(1-w)+y*w for x, y in zip(shares, shares2)]
                    f = inbound*(1-w)+inbound2*w
                else:
                    r, probs, f = rate, shares, inbound
                yield r, tuple(x*(1-mix)+mix/6 for x in probs), f

    def shocks(self, day):
        if self.cfg['mode'] != 'shocks':
            return []
        c = self.cfg
        rng = random.Random(f"{c['seed']}/shocks/{day}")
        events = []
        for _ in range(c['surges_per_day']):
            duration = rng.randint(*c['surge_minutes'])
            start = rng.randrange(1441-duration)
            events.append((start, start+duration, rng.uniform(*c['surge_factor']),
                           rng.randrange(6), rng.randrange(4)))
        return events

    def _day(self, day):
        c = self.cfg
        weekend = (day+c['start_weekday']) % 7 >= 5
        target = self.base_volume*c['scale']*(c['weekend_scale'] if weekend else 1)
        noise = random.Random(f"{c['seed']}/noise/{day}")
        shocks = self.shocks(day)
        noisy = c['mode'] in ('noisy', 'shocks')
        factor = 1
        if noisy and not c['match_volume']:
            factor += noise.uniform(-1, 1)*c['daily_variation']
        weights = tuple(c['station_weights'].values()) if c['mode'] != 'uniform' else (1,)*4
        minutes = []
        fluctuation = 1
        for m, (rate, shares, inbound) in enumerate(self._baseline(weekend)):
            if noisy and m % c['noise_period_min'] == 0:
                fluctuation = 1 + noise.uniform(-1, 1)*c['fluctuation']
            rate *= fluctuation
            stations = weights
            for a, b, surge, z, s in shocks:
                if a <= m < b:
                    rate *= surge
                    shares = normalize([p*c['zone_spike'] if i == z else p for i, p in enumerate(shares)])
                    stations = normalize([p*c['station_spike'] if i == s else p for i, p in enumerate(stations)])
                    break
            minutes.append(Minute(rate, shares, inbound, stations))
        volume = sum(x.rate for x in minutes)/60 if c['match_volume'] else self.base_volume
        scale = target*factor/(volume or 1)
        return [Minute(x.rate*scale, x.shares, x.inbound, x.outbound_weights) for x in minutes]

    def at(self, second):
        return self.day(second//DAY)[second % DAY // 60]

    def arrivals(self, day=0):
        """Private generator. Only the release gate consumes this stream.

        Include minute watermarks so zero-rate days never require unbounded lookahead.
        """
        c = self.cfg
        number = 0
        while True:
            clock = random.Random(f"{c['seed']}/clock/{day}")
            marks = random.Random(f"{c['seed']}/marks/{day}")
            remaining = clock.expovariate(1)
            for minute, info in enumerate(self.day(day)):
                start = day*DAY + minute*60
                mass = info.rate/60
                while mass and remaining <= mass:
                    number += 1
                    t = start+60*remaining/mass
                    z = marks.choices(ZONES, info.shares)[0]
                    site = marks.choices(*self.sites[z])[0]
                    inbound = marks.random() < info.inbound
                    if inbound:
                        w = c['inbound_weights']
                        station = marks.choices(list(w), (1, 1) if c['mode']=='uniform' else list(w.values()))[0]
                    else:
                        station = marks.choices(list(c['station_weights']), info.outbound_weights)[0]
                    bay = marks.choice(self.floor.stations[station])
                    yield t, Order(number, t, 'inbound' if inbound else 'outbound', z, station,
                                   bay if inbound else site, site if inbound else bay,
                                   marks.random() < c['priority_probability'],
                                   self.floor.region[bay] if inbound else z,
                                   f'Storage-{z}' if inbound else station)
                    remaining += clock.expovariate(1)
                remaining -= mass
                yield start+60, None
            day += 1


class ReleaseGate:
    def __init__(self, source):
        self._source = iter(source)
        self._next = next(self._source, None)
        self.time = -1

    def advance(self, second):
        if second < self.time:
            raise ValueError('Clock moved backwards')
        self.time = second
        released = []
        while self._next is not None and self._next[0] <= second:
            _, order = self._next
            if order is not None:
                if order.release_s > second:
                    raise ValueError('Premature order disclosure')
                released.append(order)
            self._next = next(self._source, None)
        return released
