"""Loopback-only viewer for the standalone simulator and recorded ARGoS poses."""
import json
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from src.demand import DAY, MODES
from src.floor import Floor
from src.planning import DROP, PICK, WAIT
from src.simulation import Simulation

ASSETS = Path(__file__).parent
WINDOW = 300
TRAIL = 25


class Replay:
    def __init__(self, floor, config, recording=None):
        self.sim = recording if recording is not None else Simulation(floor, config)
        self.history = Counter()
        self.samples = deque()
        self.paths = [deque([r.cell], maxlen=TRAIL) for r in self.sim.robots]
        self.traffic, self.waits, self.service = Counter(), Counter(), Counter()
        self.entries, self.exits = Counter(), Counter()
        self.busy = 0

    def collect(self, events, sign):
        f = self.sim.floor
        for _, p, q, state, order, _ in events:
            if p != q:
                self.traffic[q] += sign
                if f.region[p] != f.region[q]:
                    self.entries[f.region[q]] += sign
                    self.exits[f.region[p]] += sign
            if state == WAIT:
                self.waits[q] += sign
            if state in (PICK, DROP) and q in f.bays:
                self.service[f.bays[q]] += sign
            self.busy += sign if order is not None else 0

    def frame(self, target):
        s = self.sim
        f = s.floor
        if not s.t <= target <= DAY:
            raise ValueError('Invalid time')
        for _ in range(s.t, target):
            s.step()
            for i, _, q, state, *_ in s.events:
                if state == WAIT:
                    self.history[q] += 1
                if s.t > target-TRAIL:
                    self.paths[i].append(q)
            if s.t > target-WINDOW:
                self.collect(s.events, 1)
                self.samples.append((s.t, s.events, s.released))
        while self.samples and self.samples[0][0] <= s.t-WINDOW:
            self.collect(self.samples.popleft()[1], -1)
        info = s.demand.at(getattr(s, 'offset', 0) + min(s.t, DAY-1))
        zones, picks = Counter(), Counter()
        for _, _, released in self.samples:
            for order in released:
                zones[order.zone] += 1
                picks[order.pickup if order.kind == 'outbound' else order.delivery] += 1
        queue = Counter(e[-1] for e in s.events if e[-1])
        length = max(1, len(self.samples))
        return dict(time=s.t, mode=s.cfg['mode'], rate=info.rate, expected=info.shares,
                    released=len(s.orders), completed=s.completed, pending=len(s.pending),
                    active=len(s.orders)-s.completed-len(s.pending), busy=self.busy/length/len(s.robots),
                    arrivals=zones, entries=self.entries, exits=self.exits, queue=queue,
                    service={k:self.service[k]/length/len(bays) for k, bays in f.stations.items()},
                    layers=dict(releases=picks, traffic=+self.traffic, waits=+self.waits, history=self.history),
                    robots=[dict(id=r.id, cell=r.cell, state=r.state, path=list(self.paths[r.id]),
                                 order=r.order.order_id if r.order else None,
                                 goal=(r.order.delivery if r.order.pickup_s is not None else r.order.pickup)
                                 if r.order else r.home) for r in s.robots],
                    failed=len(s.failures))


def serve(config, port=8765, hour=None, recorded=None):
    source = None
    if recorded is not None:
        from src.lsmart_recording import Recording
        source = Recording(recorded)
        floor, config = source.floor, source.cfg
        initial = min(source.available, ((hour*3600-source.offset) % DAY)
                      if hour is not None else min(150, source.available))
    else:
        floor = Floor()
        initial = 19*3600+150 if hour is None else hour*3600
    metadata = dict(spec=floor.spec, blocks=floor.blocks, pickups=floor.pickups, parking=floor.parking,
                    bays=floor.bays, seed=config['seed'], fleet=config['fleet'], mode=config['mode'],
                    scale=config['scale'], initial=initial, recorded=bool(source),
                    duration=source.length if source else DAY, offset=source.offset if source else 0)
    allowed = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
               '/style.css': ('style.css', 'text/css')}
    replay = None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, mime='application/json', code=200):
            raw = data if isinstance(data, bytes) else json.dumps(data, separators=(',', ':')).encode()
            self.send_response(code)
            self.send_header('Content-Type', mime+'; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            nonlocal replay
            url = urlsplit(self.path)
            if url.path in allowed:
                name, mime = allowed[url.path]
                return self.reply((ASSETS/name).read_bytes(), mime)
            if url.path == '/floor':
                return self.reply(metadata)
            if url.path != '/frame':
                return self.send_error(404)
            try:
                params = parse_qs(url.query)
                mode, fleet, target = params['mode'][0], int(params['fleet'][0]), int(params['time'][0])
                if mode not in MODES or not 10 <= fleet <= 100 or not 0 <= target <= DAY:
                    raise ValueError('Invalid scenario')
                cfg = dict(config, mode=mode, fleet=fleet)
                if source:
                    if mode != config['mode'] or fleet != config['fleet'] or target > source.length:
                        raise ValueError('Cannot change the recorded scenario')
                    if not replay or source.t > target:
                        source.reset()
                        replay = Replay(floor, config, source)
                    with source:
                        frame = replay.frame(min(target, source.refresh()))
                    frame.update(verified=source.verified, available=source.available)
                else:
                    if not replay or replay.sim.cfg != cfg or replay.sim.t > target:
                        replay = Replay(floor, cfg)
                    frame = replay.frame(target)
            except (ValueError, KeyError, RuntimeError, OSError) as error:
                replay = None
                return self.reply(dict(error=str(error)), code=400)
            self.reply(frame)

    with HTTPServer(('127.0.0.1', port), Handler) as server:
        print(f'Open http://127.0.0.1:{server.server_port}/   Press Ctrl+C to stop.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
