import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from experiments.audit import audit
from src.demand import Order, settings
from src.floor import Floor
from src.lsmart import prepare
from src.runner import run
from src.simulation import Simulation
from src.static_probe import docker_run_args
from visualization.server import Replay


def table(folder, name, width=None):
    with (folder/f'{name}.csv').open(newline='') as file:
        return [r for r in csv.DictReader(file) if width is None or int(r['interval_s'])==width]


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'test'

    def test_audit_units_and_cutoffs(self):
        cfg = settings(start_s=17*3600, fleet=20)
        summary = run(cfg, 721, self.folder, [1, 5, 15, 30, 60])
        totals = audit(self.folder)
        self.assertEqual(totals['robot_seconds'], 721*20)
        self.assertGreater(totals['wait_s'], 0)
        for width, n in [(60, 13), (300, 3), (900, 1), (1800, 1), (3600, 1)]:
            features = table(self.folder, 'features', width)
            self.assertEqual(len(features), n)
            self.assertEqual(sum(int(r['occupancy_s']) for r in table(self.folder, 'cells', width)), 721*20)
            self.assertEqual(sum(int(r['crossings']) for r in table(self.folder, 'edges', width)), totals['moves'])
            self.assertEqual(sum(int(r['orders']) for r in table(self.folder, 'od', width)), summary['released'])
            self.assertTrue(all(0<=float(r['utilization'])<=1 for name in ('stations', 'intersections')
                                for r in table(self.folder, name, width)))
            targets = table(self.folder, 'targets', width)
            self.assertEqual(len(targets), max(0, n-2))
            for i, row in enumerate(targets):
                self.assertEqual(row['as_of_s'], features[i]['end_s'])
                self.assertEqual(row['next_wait_robot_s'], features[i+1]['waiting_robot_s'])
                self.assertEqual(int(row['target_end_s'])-int(row['as_of_s']), width)
                self.assertFalse(set(features[i]).intersection(k for k in row if k.startswith('next_')))

    def test_future_suffix_does_not_change_history(self):
        cfg = settings(start_s=9*3600)
        run(cfg, 300, self.folder, [5])
        other = self.folder.parent/'long'
        run(cfg, 600, other, [5])
        for name in ('features', 'cells', 'od', 'stations', 'regions', 'flows', 'edges', 'robots', 'intersections'):
            prefix = table(self.folder, name)
            extended = table(other, name)[:len(prefix)]
            for row in prefix+extended:
                row.pop('planning_ms', None)
            self.assertEqual(prefix, extended)
        self.assertFalse(table(self.folder, 'targets'))
        self.assertEqual(len(table(other, 'targets')), 1)

    def test_failed_and_interrupted_runs_retain_evidence(self):
        for exc, status in [(RuntimeError('injected failure'), 'failed'), (KeyboardInterrupt(), 'interrupted')]:
            folder = self.folder/status
            with patch.object(Simulation, 'step', side_effect=exc), self.assertRaises(type(exc)):
                run(settings(), 60, folder, [1])
            self.assertEqual(json.loads((folder/'summary.json').read_text())['status'], status)
            self.assertTrue((folder/'orders.csv').exists())

    def test_actual_wait_hotspot_moves_between_stations(self):
        # Two released batches with different destinations. No artificial holds.
        f = Floor()
        source = []
        for time, dock, z in [(0, 'O1', 'A'), (600, 'O4', 'F')]:
            for i in range(10):
                job = Order(len(source)+1, time, 'outbound', z, dock, f.pickups[z][i],
                            f.stations[dock][0], False, z, dock)
                source.append((time, job))
        s = Simulation(f, settings(), source=source)
        for expected in ('O1', 'O4'):
            wait = Counter()
            for _ in range(600):
                s.step()
                for _, _, q, state, *_ in s.events:
                    if state=='WAITING':
                        for dock in ('O1', 'O4'):
                            if f.distances(f.stations[dock][0])[q] <= 5:
                                wait[dock] += 1
            self.assertGreater(wait[expected], 0)
            self.assertEqual(wait.most_common(1)[0][0], expected)
        self.assertEqual(s.completed, 20)

    def test_replay_seek_matches_sequential_execution(self):
        f, cfg = Floor(), settings()
        first, second = Replay(f, cfg), Replay(f, cfg)
        for t in (12, 270, 310, 500, 900):
            first.frame(t)
        a, b = first.frame(1000), second.frame(1000)
        self.assertEqual(a, b)
        self.assertEqual(sum(a['layers']['history'].values()), first.sim.wait_s)
        self.assertEqual(sum(a['arrivals'].values()), sum(o.release_s>700 for o in first.sim.orders))
        self.assertEqual(a['completed']+a['active']+a['pending'], a['released'])

    def test_static_probe_inputs_and_mount(self):
        f = Floor()
        for planner, assigner in [('RHCR', 'windowed'), ('PBS', 'distinct_one_goal'), ('TPBS', 'one_goal')]:
            directory = self.folder/planner
            manifest = prepare(settings(seed=0), directory, duration=5, planner=planner)
            self.assertFalse(manifest['dynamic_releases'])
            self.assertEqual(manifest['task_assigner'], assigner)
            self.assertEqual(manifest['simulator_seed'], 1)
            self.assertEqual(manifest['starts'], f.starts(30, 0))
            layout = ''.join(json.loads((directory/'maps'/manifest['map']).read_text())['layout'])
            self.assertEqual((layout.count('e'), layout.count('w')), (116, 6))
            lines = (directory/'tasks.txt').read_text().splitlines()
            self.assertEqual(len(lines)-1, 30)
            for row in lines[1:]:
                self.assertTrue(all(layout[int(v.split(',')[0])] in 'we' for v in row.split(';')))
            args = docker_run_args('docker', directory, 'test', maps_dir=directory/'maps')
            self.assertIn(str((directory/'maps').resolve()), ' '.join(args))
