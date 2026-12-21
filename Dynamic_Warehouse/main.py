"""Dynamic warehouse simulator and local research viewer."""
import argparse
import json
from pathlib import Path

from src.demand import DAY, MODES, settings
from src.runner import output_dir, run


LATEST_RUN = object()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    action = p.add_mutually_exclusive_group()
    action.add_argument('--serve', action='store_true', help='Launch the interactive local viewer')
    action.add_argument('--lsmart', action='store_true', help='Prepare a static LSMART compatibility probe')
    action.add_argument('--run-lsmart', action='store_true', help='Execute a static probe in Docker')
    action.add_argument('--build-lsmart', action='store_true', help='Build the dynamic LSMART Docker image')
    action.add_argument('--lsmart-dynamic', action='store_true', help='Prepare an unassigned LSMART order feed')
    action.add_argument('--run-lsmart-dynamic', action='store_true', help='Run the online RHCR engine, default 24 h')
    action.add_argument('--verify-lsmart', type=Path, nargs='?', const=LATEST_RUN, metavar='RUN',
                        help='Audit a dynamic LSMART run, default latest completed run')
    action.add_argument('--export-lsmart', type=Path, metavar='RUN', help='Summarize a verified ARGoS run')
    action.add_argument('--replay-lsmart', type=Path, nargs='?', const=LATEST_RUN, metavar='RUN',
                        help='Replay a dynamic LSMART run, default latest completed run')
    p.add_argument('--native', action='store_true', help='Use the locally compiled Mac runtime for dynamic LSMART')
    p.add_argument('--planner', choices=['RHCR', 'PBS', 'TPBS'], help='Static probe only')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--mode', choices=MODES)
    p.add_argument('--fleet', type=int)
    p.add_argument('--seed', type=int)
    p.add_argument('--scale', type=float)
    p.add_argument('--unmatched', action='store_true', help='Keep shocks and day-to-day volume variation')
    duration = p.add_mutually_exclusive_group()
    duration.add_argument('--seconds', type=int)
    duration.add_argument('--days', type=int, default=1)
    p.add_argument('--start-hour', type=int, choices=range(24), metavar='0..23',
                   help='Cold start for batch runs or initial seek for the viewer')
    p.add_argument('--intervals', type=int, nargs='+', choices=(1, 5, 15, 30, 60))
    p.add_argument('--no-trajectories', action='store_true')
    p.add_argument('--summary-only', action='store_true', help='Keep orders, failures and summary only')
    p.add_argument('--output', type=Path, help='New run directory (default: an automatically named directory in outputs/)')
    args = p.parse_args()
    cfg = settings(mode=args.mode, seed=args.seed, fleet=args.fleet, scale=args.scale,
                   match_volume=False if args.unmatched else None)
    probe = args.lsmart or args.run_lsmart
    dynamic = args.lsmart_dynamic or args.run_lsmart_dynamic
    if (dynamic or args.replay_lsmart or args.verify_lsmart or args.build_lsmart) and (
            args.no_trajectories or args.summary_only or args.intervals):
        p.error('Dynamic runs keep physical traces. Select aggregation with --export-lsmart RUN --intervals ...')
    if (args.export_lsmart or args.replay_lsmart or args.verify_lsmart) and (
            args.mode or args.seed is not None or args.fleet is not None or args.scale is not None
            or args.unmatched or args.seconds is not None or args.days != 1):
        p.error('The recorded run already specifies the scenario and duration')
    intervals = sorted(set(args.intervals or [5]))
    if args.native and not args.run_lsmart_dynamic:
        p.error('--native requires --run-lsmart-dynamic')
    if args.planner and not probe:
        p.error('--planner selects a static probe planner. Dynamic LSMART uses RHCR.')
    if probe and (args.mode or args.scale is not None or args.unmatched or args.days != 1 or args.start_hour is not None):
        p.error('Static probes accept --seconds, --fleet, --seed and --planner only')

    def new_output(label):
        if args.output is None:
            return output_dir(label)
        if args.output.exists():
            p.error(f'Output path already exists: {args.output}. '
                    'Choose a new path or omit --output for automatic naming.')
        return args.output

    if args.verify_lsmart is LATEST_RUN or args.replay_lsmart is LATEST_RUN:
        from src.dynamic_lsmart import latest_completed_run
        try:
            directory = latest_completed_run()
        except FileNotFoundError as error:
            p.error(str(error))
        print('Using completed LSMART run:', directory, flush=True)
        if args.verify_lsmart is LATEST_RUN:
            args.verify_lsmart = directory
        else:
            args.replay_lsmart = directory

    if args.build_lsmart:
        from src.dynamic_lsmart import build
        build()
    elif args.verify_lsmart:
        from src.lsmart_report import verify
        print(json.dumps(verify(args.verify_lsmart), indent=2))
    elif args.export_lsmart:
        from src.lsmart_recording import export
        directory = new_output('lsmart-tables')
        export(args.export_lsmart, directory, intervals, not args.no_trajectories)
        print('Exported LSMART observations to', directory)
    elif args.replay_lsmart:
        from visualization.server import serve
        serve(cfg, args.port, args.start_hour, recorded=args.replay_lsmart)
    elif dynamic:
        from src.dynamic_lsmart import execute, prepare
        cfg['start_s'] = (args.start_hour or 0)*3600
        directory = new_output('dynamic-lsmart' if args.run_lsmart_dynamic else 'lsmart-order-feed')
        seconds = args.seconds if args.seconds is not None else args.days*DAY
        if args.run_lsmart_dynamic:
            print(json.dumps(execute(cfg, seconds, directory, args.native), indent=2))
        else:
            prepare(cfg, seconds, directory)
    elif args.serve:
        from visualization.server import serve
        serve(cfg, args.port, args.start_hour)
    elif probe:
        from src.lsmart import prepare
        prepare(cfg, new_output('lsmart-probe'), 90 if args.seconds is None else args.seconds,
                args.planner or 'RHCR', args.run_lsmart)
    else:
        cfg['start_s'] = (args.start_hour or 0)*3600
        directory = new_output('standalone')
        seconds = args.seconds if args.seconds is not None else args.days*DAY
        print(directory, flush=True)
        result = run(cfg, seconds, directory, [] if args.summary_only else intervals,
                     not args.no_trajectories)
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
