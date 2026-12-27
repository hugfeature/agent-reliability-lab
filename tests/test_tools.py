"""Tool contract, journal and process lifetime regressions; no model/network calls."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from arl.execution import ContractError, MAX_OUTPUT, ToolSession, encode, inspect_session, strict_json
from arl.tools import catalog, validate

ROOT = Path(__file__).resolve().parents[1]
TASK = (ROOT/'examples/patent/casefile/complete.json').read_text()


def request(ident='one', name='patent.review', **args):
    return {'schema_version': '1', 'call_id': ident, 'name': name,
            'arguments': args or {'task_json': TASK}}


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name)/'run'

    def tearDown(self):
        self.temp.cleanup()

    def test_review_artifacts_and_manifest(self):
        with ToolSession(self.out) as session:
            outcome = session.invoke(request())
        self.assertEqual(outcome['status'], 'COMPLETED')
        self.assertEqual(outcome['result']['execution_owner'], 'project')
        self.assertFalse(outcome['result']['release_ready'])
        with ZipFile(self.out/'one/patent-review.docx') as doc:
            self.assertIn(b'document', doc.read('word/document.xml'))
        saved = json.loads((self.out/'manifest.json').read_text())
        for row in saved['files']:
            self.assertEqual(row['sha256'], hashlib.sha256((self.out/row['path']).read_bytes()).hexdigest())
        self.assertEqual(inspect_session(self.out)['state'], 'CLOSED')
        events = [json.loads(x) for x in (self.out/'events.jsonl').read_text().splitlines()]
        self.assertEqual([e['type'] for e in events],
                         ['session.opened', 'call.started', 'call.settled', 'session.closing', 'session.closed'])
        self.assertNotIn('casefile', (self.out/'events.jsonl').read_text())
        self.assertGreaterEqual(events[2]['details']['duration_seconds'], 0)

    def test_domain_blocked_is_completed_without_retry(self):
        with ToolSession(self.out) as session:
            first = session.invoke(request(policy='strict', task_json=TASK))
            repeated = session.invoke(request('two', policy='strict', task_json=TASK))
        self.assertEqual(first['status'], 'COMPLETED')
        self.assertEqual(first['result']['gate'], 'BLOCKED')
        self.assertEqual(repeated['code'], 'REPEATED_INPUT')

    def test_repeat_ignores_dictionary_order(self):
        with ToolSession(self.out) as session:
            session.invoke(request(task_json=TASK, policy='direct'))
            self.assertEqual(session.invoke(request('two', policy='direct', task_json=TASK))['status'], 'DENIED')
            self.assertEqual(session.invoke(request('three', policy='strict', task_json=TASK))['status'], 'COMPLETED')

    def test_unknown_and_schema_rejected_before_dispatch(self):
        with ToolSession(self.out) as session, patch.object(session, '_execute') as execute:
            self.assertEqual(session.invoke(request(name='unknown'))['code'], 'CONTRACT_INVALID')
            self.assertEqual(session.invoke(request('two', task_json=TASK, arbitrary_url='secret'))['code'], 'CONTRACT_INVALID')
            execute.assert_not_called()
        self.assertNotIn('secret', (self.out/'events.jsonl').read_text())

    def test_network_opt_in_and_allowed_unavailable(self):
        with ToolSession(self.out) as session, patch.object(session, '_execute') as execute:
            self.assertEqual(session.invoke(request(name='patent.fetch_publication', publication_number='CN103970722A'))['code'], 'NETWORK_NOT_ALLOWED')
            execute.assert_not_called()
        other = self.out.parent/'allowed'
        result = {'schema_version': '1', 'status': 'UNAVAILABLE', 'release_ready': False}
        with ToolSession(other, allow_network=True) as session, patch.object(session, '_execute', return_value=(result, 'COMPLETED', 'OK')):
            self.assertEqual(session.invoke(request(name='patent.fetch_publication', publication_number='CN103970722A'))['status'], 'COMPLETED')

    def test_explicit_tool_scope(self):
        with ToolSession(self.out, allowed_tools=['patent.search_prepare']) as session, patch.object(session, '_execute') as execute:
            self.assertEqual(session.invoke(request())['code'], 'TOOL_NOT_ALLOWED')
            execute.assert_not_called()
        with self.assertRaises(ValueError):
            ToolSession(self.out.parent/'other', allowed_tools=['unknown'])

    def test_pre_cancel_and_session_deadline(self):
        event = threading.Event(); event.set()
        with ToolSession(self.out) as session, patch.object(session, '_execute') as execute:
            self.assertEqual(session.invoke(request(), cancel=event)['status'], 'CANCELLED')
            session.deadline = time.monotonic()-1
            self.assertEqual(session.invoke(request('two'))['status'], 'TIMED_OUT')
            execute.assert_not_called()

    def test_limits_id_and_closed_session(self):
        with ToolSession(self.out, max_calls=2) as session:
            session.invoke(request())
            with self.assertRaises(ContractError):
                session.invoke(request())
            with self.assertRaises(ContractError):
                session.invoke(request('../outside'))
            session.invoke(request('two'))
            with self.assertRaises(ValueError):
                session.invoke(request('three'))
        session.close()
        with self.assertRaises(ValueError):
            session.invoke(request('four'))
        with self.assertRaises(FileExistsError):
            ToolSession(self.out)
        for value in (float('nan'), float('inf'), 0, -1, True):
            with self.assertRaises(ValueError):
                ToolSession(self.out.parent/'bad', max_seconds=value)

    def test_output_contract_and_filename(self):
        with ToolSession(self.out) as session:
            with patch.object(session, '_execute', return_value=({'release_ready': True}, 'COMPLETED', 'OK')):
                self.assertEqual(session.invoke(request())['code'], 'CONTRACT_INVALID')
            result = {'schema_version': '1', 'release_ready': False, 'gate': 'DEGRADED',
                      'artifacts': {}, 'findings': [], 'documents': {'../bad.md': 'data'}}
            with patch.object(session, '_execute', return_value=(result, 'COMPLETED', 'OK')):
                self.assertEqual(session.invoke(request('two', task_json='different'))['code'], 'CONTRACT_INVALID')
        self.assertFalse((self.out/'bad.md').exists())

    def test_interrupted_and_corrupted_journal(self):
        with ToolSession(self.out) as session:
            session.invoke(request())
        path = self.out/'events.jsonl'
        rows = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b''.join(rows[:2])+b'{"unfinished"')
        result = inspect_session(self.out)
        self.assertTrue(result['truncated_tail'])
        self.assertEqual(result['calls']['one'], 'INTERRUPTED')
        self.assertFalse(result['reexecuted'])
        row = strict_json(rows[0]); row['sequence'] = 4
        path.write_bytes(encode(row))
        with self.assertRaises(ContractError):
            inspect_session(self.out)

    def test_strict_json_and_boolean_types(self):
        for raw in ('{"a":1,"a":2}', '{"a":NaN}'):
            with self.assertRaises(ContractError):
                strict_json(raw)
        with self.assertRaises(ContractError):
            validate(True, {'type': 'integer'})
        original = catalog()['patent.review'].input_schema
        original['required'] = []
        self.assertEqual(catalog()['patent.review'].input_schema['required'], ['task_json'])

    def spawn_fixture(self, code):
        real = subprocess.Popen
        processes = []
        def spawn(argv, **kwargs):
            process = real([sys.executable, '-c', code], **kwargs)
            processes.append(process)
            return process
        return patch('arl.execution.subprocess.Popen', side_effect=spawn), processes

    def test_timeout_waits_for_worker(self):
        patched, processes = self.spawn_fixture('import time; time.sleep(60)')
        with patched, ToolSession(self.out, max_seconds=.15) as session:
            self.assertEqual(session.invoke(request())['status'], 'TIMED_OUT')
        self.assertIsNotNone(processes[0].poll())

    def test_close_cancels_inflight_and_waits(self):
        patched, processes = self.spawn_fixture('import time; time.sleep(60)')
        with patched:
            session = ToolSession(self.out)
            results = []
            thread = threading.Thread(target=lambda: results.append(session.invoke(request())))
            thread.start()
            until = time.monotonic()+2
            while not processes and time.monotonic() < until:
                threading.Event().wait(.01)
            session.close()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0]['status'], 'CANCELLED')
        self.assertIsNotNone(processes[0].poll())
        self.assertEqual(inspect_session(self.out)['state'], 'CLOSED')

    @unittest.skipUnless(os.name == 'posix', 'POSIX process group containment')
    def test_worker_exit_cleans_owned_descendant(self):
        pidfile = self.out.parent/'descendant.pid'
        result = {'schema_version': '1', 'gate': 'DEGRADED', 'release_ready': False,
                  'artifacts': {}, 'documents': {}, 'findings': []}
        code = ("import subprocess,sys,json; from pathlib import Path; "
                "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
                f"Path({str(pidfile)!r}).write_text(str(child.pid)); print(json.dumps({result!r}))")
        patched, _ = self.spawn_fixture(code)
        with patched, ToolSession(self.out) as session:
            self.assertEqual(session.invoke(request())['status'], 'COMPLETED')
        pid = int(pidfile.read_text())
        until = time.monotonic()+2
        running = True
        while time.monotonic() < until:
            stat = Path(f'/proc/{pid}/stat')
            if stat.exists():
                running = stat.read_text().split(') ', 1)[1][0] not in ('Z', 'X')
            else:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    running = False
            if not running:
                break
            threading.Event().wait(.01)
        self.assertFalse(running, 'owned descendant remains running')

    def test_worker_invalid_json_exit_and_output_budget(self):
        for index, (code, expected) in enumerate([
            ("print('not-json')", 'OUTPUT_INVALID_JSON'),
            ('raise SystemExit(7)', 'WORKER_EXIT'),
            (f"import sys; sys.stdout.write('x'*{MAX_OUTPUT+1})", 'OUTPUT_BUDGET')]):
            patched, _ = self.spawn_fixture(code)
            with patched, ToolSession(self.out.parent/str(index)) as session:
                self.assertEqual(session.invoke(request())['code'], expected)

    def test_cli_contracts_and_batch(self):
        listing = subprocess.run([sys.executable, '-m', 'arl', 'tools', 'list'], cwd=ROOT,
                                 capture_output=True, check=True)
        self.assertCountEqual([row['name'] for row in json.loads(listing.stdout)], [
            'testcases.generate', 'errorcodes.check', 'ui.check', 'ui.execute', 'patent.review',
            'patent.search_prepare', 'patent.search_import', 'patent.fetch_publication'])
        path = self.out.parent/'request.json'
        path.write_bytes(encode([request(), request('two', policy='strict', task_json=TASK)]))
        process = subprocess.run([sys.executable, '-m', 'arl', 'tools', 'run', str(path), '--out', str(self.out)],
                                 cwd=ROOT, capture_output=True)
        self.assertEqual(process.returncode, 2)
        self.assertEqual(inspect_session(self.out)['calls'], {'one': 'COMPLETED', 'two': 'COMPLETED'})


if __name__ == '__main__':
    unittest.main()
