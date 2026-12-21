"""Offline contracts. No Docker or ARGoS results are inferred from these fixtures."""
import csv
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from main import main as run_cli
from src.demand import DAY, MODES, settings
from src.dynamic_lsmart import TPS, command, latest_completed_run, prepare
from src.floor import ROOT, Floor
from src.lsmart_recording import Recording, export
from src.lsmart_report import check_ledger, check_motion, inputs, verify
from src.runner import output_dir, write_json
from visualization.server import Replay


class DynamicLSMART(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run_dir = self.root/'run'

    def test_default_output_names_are_unique(self):
        with patch('src.runner.datetime') as clock:
            clock.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
            first = output_dir('dynamic-lsmart')
            second = output_dir('dynamic-lsmart')
        self.assertNotEqual(first, second)
        self.assertEqual(first.parent, ROOT/'outputs')
        self.assertTrue(first.name.startswith('dynamic-lsmart-20260101'))

    def test_latest_completed_run_ignores_other_outputs(self):
        for name, state, engine, stamp in (
                ('older', 'complete', 'dynamic_warehouse', 1000),
                ('latest', 'complete', 'dynamic_warehouse', 2000),
                ('failed', 'failed', 'dynamic_warehouse', 3000),
                ('feed', 'prepared', 'dynamic_warehouse', 4000),
                ('probe', 'complete', 'static_probe', 5000)):
            directory = self.root/name
            directory.mkdir()
            write_json(directory/'run.json', dict(engine=engine))
            status = directory/'status.json'
            write_json(status, dict(status=state))
            os.utime(status, (stamp, stamp))
        broken = self.root/'broken'
        broken.mkdir()
        (broken/'status.json').write_text('{', encoding='utf-8')
        self.assertEqual(latest_completed_run(self.root), self.root/'latest')
        with self.assertRaisesRegex(FileNotFoundError, 'Run LSMART first'):
            latest_completed_run(self.root/'empty')

    def test_cli_latest_and_explicit_replay_and_verify(self):
        for flag in ('--verify-lsmart', '--replay-lsmart'):
            for explicit in (False, True):
                argv = ['main.py', flag] + ([str(self.run_dir)] if explicit else [])
                with self.subTest(flag=flag, explicit=explicit), \
                        patch.object(sys, 'argv', argv), \
                        patch('src.dynamic_lsmart.latest_completed_run', return_value=self.run_dir) as latest, \
                        patch('src.lsmart_report.verify', return_value={}) as verify_run, \
                        patch('visualization.server.serve') as serve, redirect_stdout(io.StringIO()):
                    run_cli()
                    if explicit:
                        latest.assert_not_called()
                    else:
                        latest.assert_called_once_with()
                    if flag == '--verify-lsmart':
                        verify_run.assert_called_once_with(self.run_dir)
                    else:
                        self.assertEqual(serve.call_args.kwargs['recorded'], self.run_dir)

    def test_cli_reports_an_existing_output_before_writing(self):
        self.run_dir.mkdir()
        argv = ['main.py', '--lsmart-dynamic', '--seconds', '1', '--output', str(self.run_dir)]
        with patch.object(sys, 'argv', argv), redirect_stderr(io.StringIO()) as error:
            with self.assertRaises(SystemExit) as raised:
                run_cli()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn('Output path already exists', error.getvalue())
        self.assertIn('omit --output for automatic naming', error.getvalue())
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_dynamic_docker_command_uses_its_own_mount(self):
        manifest = {}
        result = subprocess.CompletedProcess(['docker'], 0, 'sha256:test\n', '')
        with patch('src.dynamic_lsmart.docker_executable', return_value='docker'), \
                patch('src.dynamic_lsmart.subprocess.run', return_value=result):
            args, env = command(self.run_dir, manifest, native=False)
        self.assertIsNone(env)
        self.assertEqual(manifest['image_id'], 'sha256:test')
        self.assertIn(str(self.run_dir.resolve()), args[args.index('--mount') + 1])
        self.assertIn('target=/workspace', args[args.index('--mount') + 1])
        self.assertEqual(args[-3:], ['python3', '-B', '/usr/project/dynamic.py'])

    def test_full_day_unassigned_and_reproducible(self):
        for mode in MODES:
            directory = self.root/mode
            m = prepare(settings(mode=mode, seed=42, start_s=0), DAY, directory)
            self.assertEqual(m['duration_ticks'], 864000)
            self.assertNotIn('robot', (directory/'demand.csv').read_text().splitlines()[0])
            m, demand, jobs = inputs(directory)
            self.assertEqual(len(jobs), 4826)
            self.assertEqual(set(o.kind for o in jobs.values()), {'inbound', 'outbound'})
            self.assertEqual(len(set(m['starts'])), 30)
            self.assertTrue(set(m['starts']) <= demand.floor.parking_set)
            self.assertFalse((directory/'tasks.txt').exists())

    def test_no_future_lookahead(self):
        cfg = settings(start_s=64800, mode='shocks', fleet=100)
        prepare(cfg, 300, self.run_dir)
        prepare(dict(cfg, fleet=10), 600, self.root/'long')
        short = (self.run_dir/'feed.txt').read_text().splitlines()[1:]
        long = (self.root/'long'/'feed.txt').read_text().splitlines()[1:]
        self.assertTrue(short)
        self.assertEqual(short, [s for s in long if int(s.split()[0]) <= 300*TPS])
        with self.assertRaises(FileExistsError):
            prepare(cfg, 300, self.run_dir)
        with self.assertRaises(ValueError):
            prepare(cfg, 0, self.root/'bad')

    def test_tamper_detection(self):
        prepare(settings(), 9, self.run_dir)
        (self.run_dir/'feed.txt').write_text('bad')
        with self.assertRaisesRegex(ValueError, 'Input changed'):
            inputs(self.run_dir)

    def test_ledger_rejects_early_release_and_wrong_cell(self):
        m = prepare(settings(start_s=64800, fleet=10), 4, self.run_dir)
        _, d, jobs = inputs(self.run_dir)
        j = next(iter(jobs.values()))
        log = self.run_dir/'events.csv'
        header = 'tick,event,order_id,robot,cell,node\n'
        log.write_text(header + f'0,release,{j.order_id},-1,{j.pickup},-1\n')
        with self.assertRaisesRegex(ValueError, 'incorrect release'):
            check_ledger(self.run_dir, m, d, jobs, {20}, b'')
        log.write_text(header + f'4,release,{j.order_id},-1,{j.pickup},-1\n'
                       f'20,assign,{j.order_id},0,{j.pickup},-1\n'
                       f'35,at_pickup,{j.order_id},0,{j.pickup},9\n')
        with self.assertRaisesRegex(ValueError, 'away from target'):
            check_ledger(self.run_dir, m, d, jobs, {20}, bytes(40*10*4))

    def test_bad_pose(self):
        floor = Floor()
        p = floor.parking[0]
        with self.assertRaisesRegex(ValueError, 'Pose discontinuity'):
            check_motion(bytes(4), floor, [p])

    def test_idle_trace_and_replay(self):
        m = prepare(settings(scale=0, fleet=10), 4, self.run_dir)
        starts = m['starts']
        frame = b''.join(struct.pack('<hh', p % 64*100, p//64*100) for p in starts)
        (self.run_dir/'poses.bin').write_bytes(frame*40)
        (self.run_dir/'events.csv').write_text('tick,event,order_id,robot,cell,node\n')
        (self.run_dir/'plans.csv').write_text('request_tick,return_tick,solver,accepted_states,turnaround_ms\n'
                                                '0,0,RHCR,10,1\n20,21,RHCR,10,2\n')
        totals = dict(ticks=40, released=0, assigned=0, picked=0, completed=0, plans=2, fallbacks=0, trimmed=0)
        write_json(self.run_dir/'stats.json', dict(success=True, planner_invoke_ticks=[0, 20],
                   n_planner_invokes=2, total_finished_tasks=19, dynamic_warehouse=totals))
        write_json(self.run_dir/'status.json', dict(status='complete'))
        self.assertEqual(verify(self.run_dir)['completed'], 0)
        with Recording(self.run_dir) as trace:
            frame = Replay(trace.floor, trace.cfg, trace).frame(4)
            self.assertEqual(frame['completed'], 0)
            self.assertEqual([r['cell'] for r in frame['robots']], starts)
        export(self.run_dir, self.root/'tables', [1], False)
        with (self.root/'tables/features.csv').open() as file:
            self.assertEqual(next(csv.DictReader(file))['arrivals'], '0')
        (self.run_dir/'poses.bin').write_bytes(bytes(8))
        with self.assertRaisesRegex(ValueError, 'ARGoS samples'):
            verify(self.run_dir)

    @unittest.skipUnless(shutil.which('c++'), 'The container build also runs this C++ test')
    def test_actual_cpp_dispatch(self):
        binary = self.root/'dispatch'
        subprocess.run(['c++', '-std=c++17', str(ROOT/'integration/tests/dispatch.cpp'), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
