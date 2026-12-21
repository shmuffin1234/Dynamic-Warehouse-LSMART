import unittest
from collections import Counter

from src.demand import Order, settings
from src.floor import Floor
from src.planning import DROP, IDLE, PARK, PICK, TO_DROP, TO_PICK, WAIT, NoPath, Planner, SearchLimit
from src.simulation import Robot, Simulation, validate_moves


class Execution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.floor = Floor()

    def job(self, number, t=0, z='A', dock='O1', priority=False):
        return Order(number, t, 'outbound', z, dock, self.floor.pickups[z][number%10],
                     self.floor.stations[dock][0], priority, z, dock)

    def test_no_future_assignment_and_service_times(self):
        cfg = settings(pickup_s=4, dropoff_s=7)
        order = self.job(1, 5.2)
        s = Simulation(self.floor, cfg, source=[(5.2, order)])
        for _ in range(6):
            s.step()
            self.assertIsNone(order.robot)
            self.assertFalse(s.planner.table)
        self.assertEqual(len(s.pending), 1)
        nearest = min(s.robots, key=lambda r: (self.floor.distances(order.pickup)[r.cell], r.id))
        actions = Counter()
        for _ in range(300):
            s.step()
            actions[nearest.state] += 1
        self.assertEqual(order.robot, nearest.id)
        self.assertEqual(order.assignment_s, 6)
        self.assertEqual(order.pickup_s, 6+self.floor.distances(order.pickup)[nearest.home]+4)
        self.assertEqual(order.completion_s, 6+order.free_flow_s+11)
        self.assertEqual(order.delay_s, 0)
        self.assertEqual(order.distance, order.free_flow_s)
        self.assertEqual((actions[PICK], actions[DROP]), (4, 7))
        self.assertTrue(all(actions[k] for k in [TO_PICK, TO_DROP, PARK, IDLE]))
        self.assertTrue(all(r.cell == r.home for r in s.robots))

    def test_priority_conservation_collisions_station_capacity(self):
        jobs = [self.job(i, priority=i==15) for i in range(1, 16)]
        s = Simulation(self.floor, settings(fleet=10), source=[(0, o) for o in jobs])
        s.step()
        self.assertEqual(jobs[-1].assignment_s, 0)
        self.assertIsNone(jobs[9].assignment_s)
        service = Counter()
        for _ in range(1000):
            s.step()
            positions = {r.cell for r in s.robots}
            self.assertEqual(len(positions), 10)
            self.assertTrue(positions <= self.floor.free)
            edges = {(p, q) for _, p, q, *_ in s.events if p != q}
            self.assertFalse(edges.intersection((q, p) for p, q in edges))
            docks = [q for _, p, q, state, *_ in s.events if state==DROP]
            self.assertLessEqual(len(docks), 1)
            service.update(docks)
            self.assertEqual(15, len(s.pending)+sum(bool(r.order) for r in s.robots)+s.completed)
        self.assertEqual(s.completed, 15)
        self.assertEqual(sum(service.values()), 15*20)
        self.assertTrue(all(o.status=='COMPLETED' for o in jobs))
        self.assertTrue(all(o.assignment_s+o.free_flow_s+32+o.delay_s==o.completion_s for o in jobs))

    def test_same_cell_reassignment_checks_entire_slot(self):
        # Regression for a returning robot already on a newly assigned shelf face.
        p = self.floor.pickups['A'][0]
        plan = Planner(self.floor, settings())
        plan.table[8] = {p: self.floor.adj[p][0]}
        path = plan.leg(p, p, 0, 12)
        self.assertGreater(len(path), 8)
        self.assertNotEqual(path[7], p)
        self.assertEqual(path[-1], p)

    def test_conflict_and_bad_occupancy_rejected(self):
        f = self.floor
        p = f.cell(25, 22)
        robots = [Robot(i, q, q) for i, q in enumerate((p, p+1))]
        for move in [[(p+1, PARK), (p, PARK)], [(p+1, PARK), (p+1, WAIT)], [(p+2, PARK), (p+1, WAIT)]]:
            with self.assertRaises(RuntimeError):
                validate_moves(f, robots, move)
        for q in (f.cell(5, 5), f.stations['O1'][0]):
            with self.assertRaises(RuntimeError):
                validate_moves(f, [Robot(0, q-1, q-1)], [(q, TO_DROP)])

    def test_failures_remain_pending_and_deadlock_stops(self):
        class Reject(Planner):
            def plan(self, *args):
                raise NoPath('blocked in test')
        cfg = settings(search_slack_s=2, fleet=10)
        s = Simulation(self.floor, cfg, source=[(0, self.job(1))], planner=Reject(self.floor, cfg))
        s.step()
        self.assertEqual((len(s.failures), len(s.pending), s.completed), (10, 1, 0))
        s.step()
        with self.assertRaisesRegex(RuntimeError, 'deadlock'):
            s.step()

    def test_livelock_guard(self):
        s = Simulation(self.floor, settings(), source=[])
        r = s.robots[0]
        road = next(q for q in self.floor.adj[r.home] if q in self.floor.roads)
        r.steps.extend([(road, PARK), (r.home, PARK)]*3)
        r.leg_limit = 3
        with self.assertRaisesRegex(RuntimeError, 'livelock'):
            for _ in range(4):
                s.step()

    def test_reproducible_prefix_and_cold_start(self):
        cfg = settings(mode='shocks', fleet=100, start_s=17*3600)
        first = Simulation(self.floor, cfg)
        second = Simulation(self.floor, cfg)
        for _ in range(600):
            first.step()
            second.step()
            self.assertEqual(first.events, second.events)
        self.assertGreater(len(first.orders), 0)
        self.assertEqual(first.orders, second.orders)
        self.assertTrue(all(o.release_s > cfg['start_s'] for o in first.orders))

    def test_interval_fallback_respects_service_and_reverse_edges(self):
        p = self.floor.cell(22, 22)
        goal = p+1
        plan = Planner(self.floor, settings())
        plan.table = {t: {goal: goal} for t in range(1, 41)}
        self.assertEqual(plan.interval_leg(p, goal, 0, 12), [p]*40+[goal])
        plan.table = {1: {p: goal}}
        path = plan.interval_leg(p, goal, 0, 12)
        self.assertNotIn(path[0], (p, goal))
        self.assertEqual(path[-1], goal)
        plan.table = {8: {p: p-1}}
        self.assertGreater(len(plan.interval_leg(p, p, 0, 12)), 8)

    def test_logged_fallback_completes_contended_jobs(self):
        class Exhausted(Planner):
            def leg(self, *args):
                raise SearchLimit('Injected state limit')
        cfg = settings(fleet=10)
        jobs = [(0, self.job(i)) for i in range(1, 9)]
        sim = Simulation(self.floor, cfg, source=jobs, planner=Exhausted(self.floor, cfg))
        for _ in range(600):
            sim.step()
        self.assertEqual(sim.completed, 8)
        self.assertGreaterEqual(len(sim.failures), 3*8)
        self.assertTrue(all(r.cell == r.home for r in sim.robots))
