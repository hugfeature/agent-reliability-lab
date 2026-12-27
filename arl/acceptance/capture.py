"""Only the harness produces the receipt. A failed worker cannot return a usable sample."""

import os
import re
import shutil
import tempfile
from pathlib import Path

from ..browser.process import bounded_process
from ..contracts import require
from ..input import parse_json
from .fixture import simulate
from .inventory import source
from .ledger import Recorder, bounded, digest, encode, matches


def script(visits, pages):
    require(isinstance(visits, list) and 1 <= len(visits) <= 50, 'expected 1..50 visits')
    steps = []
    for row in visits:
        require(isinstance(row, dict) and set(row) <= {'path', 'tab', 'lookup', 'actions'}
                and not ('lookup' in row and 'actions' in row),
                'only path/tab and one action format allowed, no supplied evidence')
        path, tab, lookup = row.get('path'), row.get('tab', 'main'), row.get('lookup', False)
        require(isinstance(path, str) and re.fullmatch(r'/#/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)?', path)
                and len(path) <= 128, 'expected a local hash route')
        require(isinstance(tab, str) and re.fullmatch('[A-Za-z0-9_-]{1,20}', tab)
                and type(lookup) is bool, 'invalid tab or lookup')
        actions = row.get('actions', ['lookup'] if lookup else [])
        require(isinstance(actions, list) and len(actions) <= 4 and all(
            isinstance(key, str) and re.fullmatch('[a-z][a-z0-9_-]{0,31}', key) for key in actions),
            'expected at most four control names')
        if actions:
            targets = [p for p in pages if matches(p['route'], path)]
            require(len(targets) == 1 and set(actions) <= {o['selector'] for o in targets[0]['operations']},
                    'action not declared on the requested page')
        steps.append(dict(path=path, tab=tab, actions=actions))
    require(len({s['tab'] for s in steps}) <= 4, 'at most four tabs')
    return steps


def chromium(rec, state, app, visits):
    node = shutil.which('node')
    require(node, 'Node.js required for Chromium capture')
    worker = Path(__file__).resolve().parents[1] / 'browser' / 'acceptance.cjs'
    env = os.environ.copy()
    if env.get('CODEX_PRIMARY_RUNTIME_NODE_MODULES') and not env.get('NODE_PATH'):
        env['NODE_PATH'] = env['CODEX_PRIMARY_RUNTIME_NODE_MODULES']
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / 'job.json'
        job.write_bytes(encode(dict(app=app, visits=visits, run_id=state.run_id)))
        code = bounded_process([node, str(worker), str(job), str(rec.raw)],
                               timeout=state.policy.max_seconds, env=env,
                               owned_group=env.get('ARL_OWNED_PROCESS_GROUP') == '1')
    require(code == 0, 'Chromium capture failed. Check Playwright installation and raw/browser-error.json')
    end = bounded(rec.raw / 'browser-end.json', 8192)
    receipt = parse_json(end.decode())
    data = bounded(rec.raw / 'browser.jsonl')
    require(receipt['run_id'] == state.run_id and receipt['sha256'] == digest(data)
            and receipt['count'] == data.count(b'\n') <= 1000, 'incomplete browser journal')
    entered = []
    for line in data.splitlines():
        event = parse_json(line.decode())
        require(event.pop('run_id') == state.run_id and event.pop('seq') == rec.n + 1,
                'browser event does not belong to this run')
        if event['kind'] == 'nav':
            entered.append((event['tab'], event['visit']))
        rec.record(**event)
    require(entered == [(v['tab'], str(i)) for i, v in enumerate(visits, 1)], 'missing browser navigation')
    rec.info['browser_end_sha256'] = digest(end)
    state.artifacts['browser-receipt'] = receipt


def capture(state):
    plan = state.artifacts['scope']
    root = state.output_dir
    rec = Recorder(plan, root / 'control', root / 'raw')
    complete = False
    try:
        app = source(state.base_dir, 'store.html')
        require(digest(app.encode()) == plan['build']
                and digest(source(state.base_dir, 'rules.json').encode()) == plan['rule_sha256'],
                'app or rules changed after inventory')
        visits = script(state.task.get('visits'), plan['pages'])
        if plan['mode'] == 'chromium':
            chromium(rec, state, app, visits)
        else:
            simulate(rec, plan, visits)
        complete = True
    finally:
        state.artifacts['capture-receipt'] = dict(
            run_id=state.run_id, receipt_sha256=rec.finish(complete=complete), complete=complete)
