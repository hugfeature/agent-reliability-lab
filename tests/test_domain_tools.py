"""Unified domain contracts, policy parity and evidence; browser checks are in verify_ui."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from arl.execution import ToolSession, inspect_session
from arl.runtime import run
from arl.contracts import Policy
from scripts.demo_domain_tools import build_request

ROOT = Path(__file__).resolve().parents[1]


class DomainToolsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, request, name='tools'):
        with ToolSession(self.root/name) as session:
            return session.invoke(request)

    def test_testcase_policy_parity(self):
        for fixture in ('normal', 'gap'):
            for policy in ('direct', 'strict'):
                with self.subTest(fixture=fixture, policy=policy):
                    request = build_request('testcases', fixture, policy)
                    name = f'{fixture}-{policy}'
                    managed = self.invoke(request, name)
                    legacy = self.root/(name+'-legacy')
                    result = run(json.loads(request['arguments']['task_json']), legacy, Policy(policy))
                    self.assertEqual(managed['status'], 'COMPLETED')
                    self.assertEqual(managed['result']['gate'], result['gate'])
                    self.assertFalse(managed['result']['release_ready'])
                    for artifact in ('requirements', 'coverage-plan', 'cases', 'validation'):
                        self.assertEqual(managed['result']['artifacts'][artifact],
                                         json.loads((legacy/(artifact+'.json')).read_text()))
                    self.assertTrue((self.root/name/'testcases/domain/cases.csv').is_file())

    def test_strict_gap_keeps_unknown_draft_and_csv(self):
        outcome = self.invoke(build_request('testcases', 'gap', 'strict'))
        self.assertEqual(outcome['result']['gate'], 'BLOCKED')
        self.assertTrue(any(row['expected'] is None for row in outcome['result']['artifacts']['cases']))
        path = self.root/'tools/testcases/domain/cases.csv'
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), len(outcome['result']['artifacts']['cases']))
        self.assertTrue((self.root/'tools/testcases/review.md').is_file())

    def test_ui_observations_pass_fail(self):
        for fixture, gate in [('pass', 'NEEDS_REVIEW'), ('failure', 'BLOCKED')]:
            outcome = self.invoke(build_request('observations', fixture), fixture)
            self.assertEqual(outcome['status'], 'COMPLETED')
            self.assertEqual(outcome['result']['gate'], gate)
            self.assertEqual(outcome['result']['execution_mode'], 'offline_synthetic')
            self.assertIn('assertions', outcome['result']['artifacts'])

    def test_check_cannot_launch_browser(self):
        request = build_request('observations', 'pass')
        task = json.loads(request['arguments']['task_json']); task['backend'] = 'browser'
        request['arguments']['task_json'] = json.dumps(task)
        outcome = self.invoke(request)
        self.assertEqual(outcome['result']['findings'][0]['code'], 'INVALID_DOMAIN_INPUT')
        self.assertFalse((self.root/'tools/ui-check/domain').exists())

    def test_cross_domain_and_non_synthetic_input_rejected(self):
        for index, field in enumerate(('domain', 'data_origin')):
            request = build_request('testcases', 'normal')
            task = json.loads(request['arguments']['task_json']); task[field] = 'ui' if field == 'domain' else 'company'
            request['arguments']['task_json'] = json.dumps(task)
            outcome = self.invoke(request, str(index))
            self.assertEqual(outcome['result']['gate'], 'BLOCKED')
            self.assertEqual(outcome['result']['findings'][0]['code'], 'INVALID_DOMAIN_INPUT')
            self.assertFalse((self.root/str(index)/'testcases/domain').exists())

    def test_browser_conflicting_policy_rejected(self):
        request = build_request('browser', 'bug-fast')
        request['arguments']['execution_policy'] = 'reliable'
        outcome = self.invoke(request)
        self.assertEqual(outcome['result']['findings'][0]['code'], 'INVALID_DOMAIN_INPUT')
        self.assertFalse((self.root/'tools/ui-browser/domain').exists())

    def test_browser_contract_requires_inline_html_and_policy(self):
        for index, field in enumerate(('fixture_html', 'execution_policy')):
            request = build_request('browser', 'pass')
            del request['arguments'][field]
            outcome = self.invoke(request, str(index))
            self.assertEqual(outcome['code'], 'CONTRACT_INVALID')
        request = build_request('browser', 'pass')
        request['arguments']['output_path'] = '/tmp/arbitrary'
        self.assertEqual(self.invoke(request, 'extra')['code'], 'CONTRACT_INVALID')

    def test_reliable_rejects_css_without_browser_launch(self):
        request = build_request('browser', 'pass', 'reliable')
        task = json.loads(request['arguments']['task_json'])
        task['ui_cases'][0]['steps'][0]['locator'] = {'by': 'css', 'value': '#quantity'}
        request['arguments']['task_json'] = json.dumps(task)
        result = self.invoke(request)['result']
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertTrue(any('reliable requires' in f['message'] for f in result['findings']))
        self.assertFalse((self.root/'tools/ui-browser/domain/ui').exists())

    def test_browser_never_reads_task_fixture_path(self):
        request = build_request('browser', 'pass')
        task = json.loads(request['arguments']['task_json'])
        task['fixture'] = '/not-authorized/secret.html'
        task['ui_cases'] = []  # Stops at plan admission, after reading the fixed inline snapshot.
        request['arguments']['task_json'] = json.dumps(task)
        result = self.invoke(request)['result']
        self.assertTrue(any('1..20 UI cases required' in f['message'] for f in result['findings']))
        self.assertNotIn('secret.html', (self.root/'tools/events.jsonl').read_text())

    def test_all_domains_share_session_and_scope(self):
        with ToolSession(self.root/'tools') as session:
            session.invoke(build_request('testcases', 'normal'))
            session.invoke(build_request('observations', 'pass'))
            patent = json.loads((ROOT/'examples/tools/patent-prepare.json').read_text())
            session.invoke(patent)
        states = inspect_session(self.root/'tools')['calls']
        self.assertEqual(list(states.values()), ['COMPLETED']*3)
        with ToolSession(self.root/'denied', allowed_tools=['testcases.generate']) as session:
            self.assertEqual(session.invoke(build_request('browser', 'pass'))['code'], 'TOOL_NOT_ALLOWED')

    def test_artifact_budget_failure_is_settled(self):
        real = subprocess.Popen
        def spawn(argv, **kwargs):
            code = ("import os; from pathlib import Path; "
                    "p=Path(os.environ['ARL_TOOL_OUTPUT']);p.mkdir();(p/'large').write_bytes(b'x'*4096); "
                    "print('{}')")
            return real([sys.executable, '-c', code], **kwargs)
        with patch('arl.execution.subprocess.Popen', side_effect=spawn), patch('arl.execution.MAX_ARTIFACT_BYTES', 512):
            outcome = self.invoke(build_request('testcases', 'normal'))
        self.assertEqual(outcome['code'], 'ARTIFACT_BUDGET')
        self.assertEqual(inspect_session(self.root/'tools')['calls']['testcases'], 'FAILED')
        self.assertTrue((self.root/'tools/testcases/manifest.json').is_file())

    @unittest.skipUnless(os.name == 'posix' and Path('/proc').exists(), 'Linux detached ownership')
    def test_detached_descendant_reaped_on_worker_exit(self):
        from arl.processes import owned_processes
        real = subprocess.Popen
        owners = []
        def spawn(argv, **kwargs):
            owners.append(kwargs['env']['ARL_TOOL_OWNER'])
            result = {'schema_version': '1', 'gate': 'DEGRADED', 'release_ready': False,
                      'artifacts': {}, 'documents': {}, 'findings': []}
            code = ("import subprocess,sys,json; "
                    "subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],start_new_session=True); "
                    f"print(json.dumps({result!r}))")
            return real([sys.executable, '-c', code], **kwargs)
        with patch('arl.execution.subprocess.Popen', side_effect=spawn):
            self.assertEqual(self.invoke(build_request('testcases', 'normal'))['status'], 'COMPLETED')
        self.assertEqual(owned_processes(owners[0]), [])

    @unittest.skipUnless(os.name == 'posix', 'POSIX owned group')
    def test_browser_process_inherits_owner_group(self):
        from arl.browser.process import bounded_process
        with patch('arl.browser.process.subprocess.Popen') as spawn:
            spawn.return_value.wait.return_value = 0
            self.assertEqual(bounded_process(['node', 'fixed-worker'], timeout=1, owned_group=True), 0)
            self.assertNotIn('start_new_session', spawn.call_args.kwargs)
        with patch('arl.browser.process.subprocess.Popen') as spawn:
            spawn.return_value.wait.side_effect = [subprocess.TimeoutExpired('node', 1), 0]
            with self.assertRaises(ValueError):
                bounded_process(['node', 'fixed-worker'], timeout=1, owned_group=True)
            spawn.return_value.kill.assert_called_once()

    def test_managed_demo_exit_codes(self):
        for index, (domain, fixture, policy, expected) in enumerate([
            ('testcases', 'gap', 'direct', 0), ('testcases', 'gap', 'strict', 2),
            ('observations', 'failure', None, 2)]):
            command = [sys.executable, 'scripts/demo_domain_tools.py', domain, '--fixture', fixture,
                       '--out', str(self.root/str(index))]
            if policy:
                command.extend(['--policy', policy])
            process = subprocess.run(command, cwd=ROOT, capture_output=True)
            self.assertEqual(process.returncode, expected, process.stderr)


if __name__ == '__main__':
    unittest.main()
