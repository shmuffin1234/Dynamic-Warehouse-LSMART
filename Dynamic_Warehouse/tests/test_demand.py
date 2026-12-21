import copy
import unittest
from collections import Counter

from src.demand import DAY, MODES, Demand, ReleaseGate, schedule, settings
from src.floor import Floor, ZONES


class Inputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.floor = Floor()

    def test_map_and_alternatives(self):
        f = self.floor
        self.assertEqual((f.w, f.h, len(f.free)), (64, 48, 2050))
        self.assertEqual(sum(map(len, f.pickups.values())), 116)
        for n in (10, 20, 30, 50, 75, 100):
            starts = f.starts(n, 42)
            self.assertEqual(len(set(starts)), n)
            self.assertTrue(set(starts) <= f.parking_set)
        for site in sum(f.pickups.values(), []):
            self.assertTrue(all(f.distances(bay)[site] > 0 for bay in f.bays))
        # Removing both central junctions must still leave a route to all bays.
        allowed = f.roads.difference(f.junction)
        seen, stack = set(), [min(allowed)]
        while stack:
            p = stack.pop()
            if p not in seen:
                seen.add(p)
                stack.extend(q for q in f.adj[p] if q in allowed)
        self.assertEqual(seen, allowed)
        self.assertTrue(all(seen.intersection(f.adj[p]) for p in f.bays))

    def test_invalid_floor_and_settings(self):
        for bays in ([], [[5, 1]], [[5, 6]], [[1, 11]], [[64, 2]]):
            spec = copy.deepcopy(self.floor.spec)
            spec['stations']['O1'] = bays
            with self.assertRaises(ValueError):
                Floor(spec)
        with self.assertRaises(ValueError):
            self.floor.starts(101, 42)
        for bad in [dict(scale=-1), dict(transition_min=61), dict(inbound_weights={}),
                    dict(priority_probability=2), dict(fluctuation=-1)]:
            with self.assertRaises(ValueError):
                Demand(self.floor, settings(**bad))

    def test_profile_transition_and_weekend(self):
        d = Demand(self.floor, settings())
        self.assertEqual(d.base_volume, 4800)
        for a, b, rate, shares, inbound in schedule():
            minute = d.day(0)[(a+b)//2]
            self.assertAlmostEqual(minute.rate, rate)
            self.assertEqual(minute.shares, tuple(shares))
            self.assertEqual(minute.inbound, inbound)
        rates = [d.day(0)[i].rate for i in range(345, 375)]
        self.assertTrue(all(60 < a < b < 180 for a, b in zip(rates, rates[1:])))
        self.assertAlmostEqual(sum(x.rate/60 for x in d.day(5)), 3840)
        self.assertLess(d.day(5)[600].shares[0], d.day(0)[600].shares[0])

    def test_modes_and_matching(self):
        counts = []
        for mode in MODES:
            d = Demand(self.floor, settings(mode=mode))
            self.assertAlmostEqual(sum(x.rate for x in d.day(0))/60, 4800)
            orders = ReleaseGate(d.arrivals()).advance(DAY)
            counts.append(len(orders))
            self.assertEqual(orders, ReleaseGate(d.arrivals()).advance(DAY))
            self.assertLess(abs(len(orders)-4800), 5*4800**.5)
            if mode == 'uniform':
                self.assertEqual(len(set(d.day(0))), 1)
            if mode == 'shocks':
                a, b, surge, z, station = d.shocks(0)[0]
                self.assertTrue(10 <= b-a <= 30 and 1.5 <= surge <= 3)
                base = Demand(self.floor, settings(mode='noisy')).day(0)[a]
                self.assertGreater(d.day(0)[a].shares[z], base.shares[z])
                self.assertGreater(d.day(0)[a].outbound_weights[station], base.outbound_weights[station])
        self.assertEqual(len(set(counts)), 1)
        unmatched = Demand(self.floor, settings(mode='noisy', match_volume=False, fluctuation=0))
        total = sum(m.rate/60 for m in unmatched.day(0))
        self.assertTrue(4080 <= total <= 5520 and abs(total-4800) > 1)

    def test_sampled_spatial_distribution_and_order_marks(self):
        rows = schedule()
        by_hour = {a: Counter() for a, *_ in rows}
        sites, priorities, total = Counter(), 0, 0
        for seed in range(6):
            d = Demand(self.floor, settings(seed=seed, transition_min=0))
            arrivals = ReleaseGate(d.arrivals()).advance(DAY)
            for o in arrivals:
                total += 1
                priorities += o.priority
                self.assertEqual(o.pickup_zone, self.floor.region[o.pickup])
                site, bay = (o.pickup, o.delivery) if o.kind == 'outbound' else (o.delivery, o.pickup)
                self.assertIn(site, self.floor.pickups[o.zone])
                self.assertEqual(self.floor.bays[bay], o.station)
                sites[d.sites[o.zone][0].index(site)] += 1
                a = next(a for a, b, *_ in rows if a <= o.release_s/60 < b)
                by_hour[a][o.zone] += 1
        self.assertGreater(sites[0], sites[5]*4)
        self.assertAlmostEqual(priorities/total, .08, delta=.01)
        for a, b, rate, shares, _ in rows:
            n = sum(by_hour[a].values())
            expected = (b-a)*rate/60*6
            self.assertLess(abs(n-expected), 5*expected**.5)
            for z, prob in zip(ZONES, shares):
                self.assertLess(abs(by_hour[a][z]-prob*n), 5*(n*prob*(1-prob))**.5)

    def test_gate_zero_rate_and_midnight(self):
        gate = ReleaseGate(Demand(self.floor, settings(scale=0)).arrivals())
        self.assertEqual(gate.advance(2*DAY), [])
        with self.assertRaises(ValueError):
            gate.advance(DAY)
        gate = ReleaseGate(Demand(self.floor, settings()).arrivals())
        first = gate.advance(DAY)
        following = gate.advance(DAY+600)
        self.assertGreater(following[0].release_s, DAY)
        self.assertEqual(following[0].order_id, first[-1].order_id+1)
