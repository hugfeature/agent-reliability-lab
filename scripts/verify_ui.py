"""Real browser smoke tests. Missing dependencies fail; no simulated fallback."""

import json
import argparse
from contextlib import nullcontext
import subprocess
import sys
import tempfile
import threading
import time
import os
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.execution import ToolSession, inspect_session
from arl.processes import owned_processes
from scripts.demo_domain_tools import build_request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="preserve browser evidence in a new directory")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
    scenarios = [("pass", "NEEDS_REVIEW", {"passed": 2, "failed": 0, "skipped": 0}),
                 ("bug-fast", "BLOCKED", {"passed": 1, "failed": 1, "skipped": 0}),
                 ("bug-reliable", "BLOCKED", {"passed": 0, "failed": 1, "skipped": 1})]
    context = nullcontext(args.out) if args.out else tempfile.TemporaryDirectory()
    with context as temp:
        for fixture, gate, expected in scenarios:
            output = Path(temp) / fixture
            process = subprocess.run([sys.executable, "-m", "arl", "run",
                f"examples/ui/browser/{fixture}.json", "--out", str(output)], cwd=ROOT,
                text=True, capture_output=True, timeout=45)
            result = json.loads((output / "result.json").read_text())
            summary_path = output / "ui-summary.json"
            if not summary_path.exists():
                raise RuntimeError(f"Browser did not complete: {result['findings']}")
            summary = json.loads(summary_path.read_text())
            if result["gate"] != gate or any(summary[k] != v for k, v in expected.items()):
                raise RuntimeError(f"{fixture}: unexpected result {result} / {summary}")
            if process.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"{fixture}: unexpected exit code")
            manifest = json.loads((output / "manifest.json").read_text())["files"]
            if not any(name.endswith("trace.zip") for name in manifest):
                raise RuntimeError("Browser evidence missing from manifest")
            print(f"PASS browser {fixture}: {summary}")
        verify_managed(Path(temp))
        verify_acceptance(Path(temp))
        verify_lending(Path(temp))
        verify_catalog(Path(temp))
        verify_errorcodes(Path(temp))
    print("Real browser matrix: legacy 3/3; managed strategies 4/4; cancellation/timeout 2/2; acceptance 7/7; lending 4/4; catalogue 1/1; errorcode interception 3/3 passed")


def verify_catalog(root):
    from arl.acceptance.catalog import plan, read_bundle
    from arl.acceptance.ledger import digest, encode
    sample = root/'catalog-fixture'
    sample.mkdir()
    rid = 'synthetic-catalog'
    scope = encode(plan(rid, 'fixture'))
    (sample/'plan.json').write_bytes(scope)
    subprocess.run(['node', str(ROOT/'scripts/verify_catalog_ui.cjs'), str(sample)],
                   cwd=ROOT, timeout=40, check=True)
    pin = digest(scope + (sample/'observation.json').read_bytes())
    result = read_bundle(sample, rid, pin, 'fixture')
    if ((result['visits'], result['visited'], result['denominator']) != (4, 3, 10)
            or not result['match'] or result['listing'] != '£19.80' or result['backend_verified']):
        raise RuntimeError('unexpected catalogue evidence')
    print('PASS independent catalogue fixture: 4 visits, 3 categories, matched UI price, offline')


def verify_errorcodes(root):
    from scripts.demo_error_boundaries import demo

    scenarios = [
        ("intercept", 0, "MATCH", "NOT_RUN", "DEGRADED"),
        ("wrong-message", 0, "MISMATCH", "NOT_RUN", "BLOCKED"),
        ("leak", 1, "MATCH", "UNVERIFIED", "BLOCKED"),
    ]
    for mode, count, ui, backend, gate in scenarios:
        path = root / ("boundary-" + mode)
        result = demo(path, mode)
        capture = json.loads((path / "capture.json").read_text(encoding="utf-8"))
        requests = capture["dispatch"]["requests"]
        if (len(requests) != count or count and requests != [
                {"method": "POST", "url": "https://fixture.invalid/seal", "body": "tray-1"}]):
            raise RuntimeError(f"{mode} unexpected requests: {requests}")
        if not (path / "screen.png").is_file() or result["status"] != "COMPLETED":
            raise RuntimeError(f"{mode} missing browser evidence")
        row, = result["result"]["artifacts"]["replay-checks"]
        if (row["ui"], row["backend"], result["result"]["gate"]) != (ui, backend, gate):
            raise RuntimeError(f"{mode} unexpected judgment: {row}")
        print(f"PASS errorcodes browser {mode}: requests={count} ui={ui} backend={backend} gate={gate}")


def register_scope(task, out):
    """Fixture supervisor. Register before any navigation, retain the digest separately."""
    subprocess.run([sys.executable, '-m', 'arl', 'plan-ui', str(task), '--out', str(out)],
                   cwd=ROOT, timeout=15, check=True)
    if (out/'raw').exists():
        raise RuntimeError('registration must not execute UI steps')
    return json.loads((out/'registration.json').read_text(encoding='utf-8'))['scope_sha256']


def replay_capture(out, pin, gate):
    """Recompute on disk, then detect tampering with the original browser journal."""
    import shutil
    result = json.loads((out/'result.json').read_text(encoding='utf-8'))
    receipt = json.loads((out/'capture-receipt.json').read_text(encoding='utf-8'))['receipt_sha256']

    def rerun(bundle, dest):
        return subprocess.run([sys.executable, '-m', 'arl', 'audit-ui', str(bundle),
                               '--out', str(dest), '--policy', 'strict', '--run-id', result['run_id'],
                               '--scope-sha256', pin, '--receipt-sha256', receipt],
                              cwd=ROOT, timeout=15).returncode

    reviewed = out.with_name(out.name + '-review')
    if (rerun(out, reviewed) != 0 or
            json.loads((reviewed/'result.json').read_text(encoding='utf-8'))['gate'] != gate or
            (out/'coverage.json').read_bytes() != (reviewed/'coverage.json').read_bytes()):
        raise RuntimeError('fresh Chromium evidence did not replay')
    altered = out.with_name(out.name + '-altered')
    denied = out.with_name(out.name + '-denied')
    shutil.copytree(out, altered)
    with (altered/'raw/browser.jsonl').open('ab') as journal:
        journal.write(b' ')
    if rerun(altered, denied) != 2 or (denied/'coverage.json').exists():
        raise RuntimeError('changed browser journal was accepted')
    print('PASS independent Chromium replay: same coverage, altered journal blocked')


def verify_lending(root):
    """Two full page visits can hide different gaps across four read-only controls."""
    import shutil
    source = ROOT/'examples/ui/lending'
    for kind, counts, gate, policy in [
            ('partial', (3, 2), 'DEGRADED', 'direct'),
            ('unknown', (4, 3), 'BLOCKED', 'strict'),
            ('known', (4, 4), 'NEEDS_REVIEW', 'strict'),
            ('wrong-operation', (3, 2), 'DEGRADED', 'direct')]:
        app = root/('lending-app-' + kind)
        shutil.copytree(source, app)
        task_path = app/'browser.json'
        task = json.loads(task_path.read_text(encoding='utf-8'))
        if kind != 'partial':
            task['visits'][0]['actions'] = ['location', 'availability', 'location']
            task_path.write_text(json.dumps(task), encoding='utf-8')
        if kind == 'known':
            rules = json.loads((app/'rules.json').read_text(encoding='utf-8'))
            # Separate control with a newly specified expectation, before the run.
            rule = rules['operations'][-1]['check']
            rule.pop('unknown_reason')
            rule['expected'] = '35'
            (app/'rules.json').write_text(json.dumps(rules), encoding='utf-8')
        if kind == 'wrong-operation':
            html = app/'store.html'
            html.write_text(html.read_text(encoding='utf-8').replace(
                "'x-action': action", "'x-action': action === 'location' ? 'availability' : action"),
                encoding='utf-8')
        out = root/('lending-' + kind)
        pin = register_scope(task_path, root/('lending-scope-' + kind))
        proc = subprocess.run([sys.executable, '-m', 'arl', 'run', str(task_path),
                               '--out', str(out), '--policy', policy, '--scope-sha256', pin],
                              cwd=ROOT, timeout=45)
        result = json.loads((out/'result.json').read_text(encoding='utf-8'))
        if not (out/'coverage.json').is_file():
            raise RuntimeError(f"missing lending evidence: {result['findings']}")
        report = json.loads((out/'coverage.json').read_text(encoding='utf-8'))
        diff = json.loads((out/'claim-diff.json').read_text(encoding='utf-8'))
        depth = report['operation_coverage']
        if (result['gate'] != gate or result['release_ready'] or report['mode'] != 'chromium'
                or report['visited'] != 2 or depth['planned'] != 4
                or (depth['operated'], depth['checked']) != counts
                or depth['unknown_expectations'] != ([] if kind == 'known' else ['loan/deposit'])
                or bool(report['gaps']) != (kind == 'wrong-operation')
                or diff['checks_unsupported'] != sorted(depth['unchecked'])
                or proc.returncode != (2 if gate == 'BLOCKED' else 0)):
            raise RuntimeError(f"unexpected action evidence: {kind} {depth} {result}")
        if kind == 'known':
            replay_capture(out, pin, gate)
        print(f'PASS lending browser {kind}: actions/checks {counts}, {gate}')


def verify_acceptance(root):
    """Exercise actual Chromium via the shared CLI, including an independent negative control."""
    import shutil
    source = ROOT / 'examples/ui/acceptance'
    scenarios = {
        'partial': ((3, 1, 1), 'DEGRADED'),
        'open-all': ((10, 0, 0), 'DEGRADED'),
        'check-all': ((10, 10, 10), 'NEEDS_REVIEW'),
        'wrong-value': ((3, 1, 1), 'BLOCKED'),
        'repeat-wrong-value': ((3, 1, 1), 'BLOCKED'),
        'stale-ticket': (None, 'BLOCKED'),
        'wrong-object': ((1, 0, 0), 'DEGRADED'),
    }
    saved = {}
    for kind, (expected, gate) in scenarios.items():
        app = root / ('app-' + kind)
        shutil.copytree(source, app)
        task_path = app / 'browser.json'
        task = json.loads(task_path.read_text(encoding='utf-8'))
        if kind in ('open-all', 'check-all'):
            routes = ['orders', 'order/P7', 'basket', 'draft', 'quotes', 'review', 'arrival',
                      'returns', 'archive', 'history']
            task['visits'] = [{'path': '/#/' + route, 'lookup': kind == 'check-all'} for route in routes]
            task_path.write_text(json.dumps(task), encoding='utf-8')
        if kind in ('stale-ticket', 'check-all'):
            task['visits'][0] = {'path': '/#/orders', 'actions': ['lookup', 'lookup']}
            task_path.write_text(json.dumps(task), encoding='utf-8')
        if kind == 'stale-ticket':
            html = app/'store.html'
            body = html.read_text(encoding='utf-8')
            html.write_text(body.replace('      button.dataset.ticket = crypto.randomUUID();', ''),
                            encoding='utf-8')
        if kind == 'wrong-object':
            # The detail displays P8. Even a fresh, correct response for P7 proves nothing about P8.
            task['visits'] = [{'path': '/#/order/P8', 'lookup': True}]
            task_path.write_text(json.dumps(task), encoding='utf-8')
            html = app / 'store.html'
            html.write_text(html.read_text(encoding='utf-8').replace(
                "'/lookup/' + order", "'/lookup/P7'"), encoding='utf-8')
        if kind in ('wrong-value', 'repeat-wrong-value'):
            html = app / 'store.html'
            html.write_text(html.read_text(encoding='utf-8').replace(
                'result.textContent = row.status;', "result.textContent = 'CLOSED';"), encoding='utf-8')
        out = root / ('acceptance-' + kind)
        pin = register_scope(task_path, root/('acceptance-scope-' + kind))
        proc = subprocess.run([sys.executable, '-m', 'arl', 'run', str(task_path), '--out', str(out),
                               '--scope-sha256', pin], cwd=ROOT, timeout=45)
        result = json.loads((out/'result.json').read_text(encoding='utf-8'))
        if kind == 'stale-ticket':
            failure = json.loads((out/'raw/browser-error.json').read_text(encoding='utf-8'))
            receipt = json.loads((out/'control/receipt.json').read_text(encoding='utf-8'))
            if (failure != {'type': 'StaleTicket', 'run_id': result['run_id']}
                    or receipt['complete'] or (out/'coverage.json').exists()
                    or result['gate'] != gate or proc.returncode != 2):
                raise RuntimeError('reused query ticket did not fail closed')
            print('PASS stale-ticket blocked before duplicate observation')
            continue
        if not (out/'coverage.json').exists():
            raise RuntimeError(f"no browser acceptance report: {result['findings']}")
        report = json.loads((out/'coverage.json').read_text(encoding='utf-8'))
        counts = tuple(report[k] for k in ('visited', 'operated', 'verified'))
        if kind == 'check-all':
            page, = (p for p in report['pages'] if p['id'] == 'list')
            if len({check['request'] for check in page['checks']}) != 2:
                raise RuntimeError('repeated click lost its independent readback')
        mismatch = kind in ('wrong-value', 'repeat-wrong-value')
        if (counts != expected or report['mode'] != 'chromium' or report['run_id'] != result['run_id']
                or result['gate'] != gate or result['release_ready']
                or (kind == 'wrong-object' and not report['gaps'])
                or proc.returncode != (2 if mismatch else 0)
                or report['mismatches'] != (['list'] if mismatch else [])
                or not (out/'raw/browser-end.json').is_file()
                or not all(p.stat().st_size > 500 for p in (out/'raw/shots').glob('*.png'))):
            raise RuntimeError(f"unexpected Chromium acceptance result: {counts}, {result}")
        receipt = json.loads((out/'capture-receipt.json').read_text(encoding='utf-8'))
        saved[kind] = [str(out), result['run_id'], pin, receipt['receipt_sha256']]
        print(f"PASS browser independent review {kind}: {counts}, {result['gate']}")

    for other, expected, code in [('repeat-wrong-value', 'REPRODUCED', 2), ('partial', 'INCOMPARABLE', 0)]:
        dest = root/('compare-' + other)
        proc = subprocess.run([sys.executable, '-m', 'arl', 'compare-ui', '--first', *saved['wrong-value'],
                               '--second', *saved[other], '--out', str(dest)], cwd=ROOT, timeout=15)
        reproduction = json.loads((dest/'reproduction.json').read_text(encoding='utf-8'))
        row, = reproduction['differences']
        if (proc.returncode != code or reproduction['statuses'] != [expected]
                or reproduction['first_run'] == reproduction['second_run']
                or row['page'] != 'list' or row['action'] != 'lookup' or row['first'] != 'CLOSED'
                or bool(row['observations']) != (expected == 'REPRODUCED')):
            raise RuntimeError(f"independent reproduction misclassified: {reproduction}")
        print(f'PASS independent Chromium reproduction: {other} -> {expected}')


def verify_managed(root):
    for fixture, policy, gate, expected in [
        ('pass', 'fast', 'NEEDS_REVIEW', (2, 0, 0)),
        ('pass', 'reliable', 'NEEDS_REVIEW', (2, 0, 0)),
        ('bug-fast', 'fast', 'BLOCKED', (1, 1, 0)),
        ('bug-reliable', 'reliable', 'BLOCKED', (0, 1, 1))]:
        out = root/f'managed-{fixture}-{policy}'
        request = build_request('browser', fixture, policy)
        with ToolSession(out, max_seconds=30) as session:
            outcome = session.invoke(request)
        result = outcome['result'] or {}
        summary = result.get('artifacts', {}).get('ui-summary', {})
        if outcome['status'] != 'COMPLETED' or result.get('gate') != gate or tuple(summary.get(k) for k in ('passed', 'failed', 'skipped')) != expected:
            raise RuntimeError(f'managed browser failed: {outcome}')
        if result.get('execution_mode') != 'browser_synthetic' or summary['execution_policy'] != policy:
            raise RuntimeError('managed browser strategy/mode mismatch')
        for case in result['artifacts']['ui-execution']['cases']:
            if case['status'] == 'SKIPPED':
                continue
            for filename in ('final.png', 'dom.html', 'trace.zip', 'actions.jsonl'):
                if not (out/'ui-browser/domain/ui'/case['id']/filename).is_file():
                    raise RuntimeError('managed browser evidence missing')
        report = (out/'ui-browser/ui-report.md').read_text()
        if '](domain/ui/' not in report or inspect_session(out)['state'] != 'CLOSED':
            raise RuntimeError('managed report link/lifecycle mismatch')
        print(f'PASS managed browser {fixture}/{policy}: {summary}')
    if os.name != 'posix' or not Path('/proc').exists():
        raise RuntimeError('owned browser process-tree verification requires Linux /proc')
    # Force a long assertion after two real browser actions. No mocked browser result.
    request = build_request('browser', 'pass', 'reliable')
    task = json.loads(request['arguments']['task_json'])
    task['action_timeout_ms'] = 5000
    task['ui_cases'] = task['ui_cases'][:1]
    task['ui_cases'][0]['steps'][-1]['expected'] = 'synthetic assertion that never matches'
    request['arguments']['task_json'] = json.dumps(task, ensure_ascii=False)
    real_spawn = subprocess.Popen
    for mode in ('cancel', 'timeout'):
        out = root/f'managed-{mode}'
        workers, outcomes, errors, owners = [], [], [], []
        def spawn(argv, **kwargs):
            process = real_spawn(argv, **kwargs)
            workers.append(process)
            owners.append(kwargs["env"]["ARL_TOOL_OWNER"])
            return process
        session = ToolSession(out, max_seconds=20 if mode == 'cancel' else 5)
        def invoke():
            try:
                outcomes.append(session.invoke(request))
            except BaseException as error:
                errors.append(type(error).__name__)
        with patch('arl.execution.subprocess.Popen', side_effect=spawn):
            thread = threading.Thread(target=invoke)
            thread.start()
            until = time.monotonic()+10
            action_logs = []
            while time.monotonic() < until and thread.is_alive():
                action_logs = list((out/'ui-browser/domain/ui').glob('*/actions.jsonl'))
                if action_logs and any(p.stat().st_size > 0 for p in action_logs):
                    break
                threading.Event().wait(.02)
            browser_started = bool(action_logs and any(p.stat().st_size > 0 for p in action_logs))
            owned_members = owned_processes(owners[0]) if owners else []
            if mode == 'cancel':
                session.close()
            thread.join(12)
            session.close()
        if thread.is_alive() or errors or not browser_started or len(owned_members) < 3:
            raise RuntimeError(f'{mode}: real browser did not start/settle correctly: {errors}')
        expected = 'CANCELLED' if mode == 'cancel' else 'TIMED_OUT'
        if outcomes[0]['status'] != expected or inspect_session(out)['calls']['ui-browser'] != expected:
            raise RuntimeError(f'{mode}: wrong terminal state {outcomes}')
        until = time.monotonic()+2
        while owned_processes(owners[0]) and time.monotonic() < until:
            threading.Event().wait(.02)
        if owned_processes(owners[0]) or workers[0].poll() is None:
            raise RuntimeError(f'{mode}: browser descendants still running')
        manifest = json.loads((out/'ui-browser/manifest.json').read_text())
        if not any(row['path'].endswith('actions.jsonl') for row in manifest['files']):
            raise RuntimeError(f'{mode}: partial evidence not retained')
        print(f'PASS managed browser {mode}: {expected}, owned processes reaped, partial evidence retained')


if __name__ == "__main__":
    main()
