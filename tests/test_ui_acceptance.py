"""Boundary and end-to-end checks for the shared CLI and the acceptance adapter."""

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from arl.contracts import Policy
from arl.domains.ui_acceptance import register, replay, stages
from arl.input import load_json
from arl.runtime import run

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/ui/acceptance'


class AcceptancePipeline(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.base = self.root/'app'
        shutil.copytree(APP, self.base)
        self.task = load_json(self.base/'partial.json')
        self.output = self.root/'result'

    def execute(self, policy='direct'):
        return run(self.task, self.output, Policy(policy), base_dir=self.base)

    def all_pages(self, lookup):
        paths = ['orders', 'order/P7', 'basket', 'draft', 'quotes', 'review', 'arrival',
                 'returns', 'archive', 'history']
        self.task['visits'] = [{'path': '/#/'+path, 'lookup': lookup} for path in paths]

    def test_partial_and_claim(self):
        result = self.execute()
        self.assertEqual(result['gate'], 'DEGRADED')
        coverage = load_json(self.output/'coverage.json')
        self.assertEqual(coverage['run_id'], result['run_id'])
        self.assertEqual((coverage['visited'], coverage['operated'], coverage['verified']), (3, 1, 1))
        self.assertEqual(coverage['coverage_pct'], 30)
        self.assertEqual(load_json(self.output/'claim-diff.json')['unsupported'], sorted(coverage['missing']))
        self.assertEqual(len(coverage['missing']), 7)
        self.assertIn('3/10', (self.output/'acceptance.md').read_text(encoding='utf-8'))
        self.assertIn('raw/events.jsonl', load_json(self.output/'manifest.json')['files'])

    def test_strict_retains_missing(self):
        self.assertEqual(self.execute('strict')['gate'], 'BLOCKED')
        self.assertEqual(len(load_json(self.output/'coverage.json')['missing']), 7)

    def test_only_open_does_not_clear_gate(self):
        self.all_pages(False)
        self.assertEqual(self.execute()['gate'], 'DEGRADED')
        r = load_json(self.output/'coverage.json')
        self.assertEqual((r['visited'], r['operated'], r['verified']), (10, 0, 0))

    def test_full_run_still_requires_human(self):
        self.all_pages(True)
        self.task['claim'] = 'untrusted'
        register(self.task, self.root/'plan', Policy(), self.base)
        pin = load_json(self.root/'plan/registration.json')['scope_sha256']
        result = run(self.task, self.output, Policy('strict'), base_dir=self.base, stages=stages(pin))
        self.assertEqual(result['gate'], 'NEEDS_REVIEW')
        self.assertFalse(result['release_ready'])
        self.assertFalse(load_json(self.output/'review.json')['isolation_verified'])
        self.assertEqual(load_json(self.output/'coverage.json')['operation_coverage']['checked'], 10)

    def test_unplanned_object_has_no_inferred_result(self):
        self.task['visits'] = [dict(path='/#/order/P8', lookup=True)]
        self.execute()
        r = load_json(self.output/'coverage.json')
        self.assertEqual((r['visited'], r['operated'], r['verified']), (1, 1, 0))

    def test_wrong_expectation_detected(self):
        path = self.base/'rules.json'
        rule = load_json(path)
        rule['check']['expected'] = 'CLOSED'
        path.write_text(json.dumps(rule), encoding='utf-8')
        self.assertEqual(self.execute()['gate'], 'BLOCKED')
        self.assertEqual(load_json(self.output/'coverage.json')['mismatches'], ['list'])

    def test_unresolved_menu_never_shrinks_scope(self):
        path = self.base/'store.html'
        path.write_text(path.read_text(encoding='utf-8').replace('href="#/orders"', 'href="#/other"'),
                        encoding='utf-8')
        self.assertEqual(self.execute()['gate'], 'BLOCKED')
        self.assertTrue(load_json(self.output/'inventory.json')['unresolved'])
        self.assertFalse((self.output/'coverage.json').exists())

    def test_prohibit_supplied_evidence(self):
        self.task['visits'][0]['shot'] = 'fake'
        self.assertEqual(self.execute()['gate'], 'BLOCKED')
        self.assertFalse(load_json(self.output/'control/receipt.json')['complete'])

    def test_no_remote_path(self):
        self.task['visits'][0]['path'] = 'https://example.invalid/'
        self.assertEqual(self.execute()['gate'], 'BLOCKED')
        self.assertFalse((self.output/'coverage.json').exists())

    def test_no_silent_browser_fallback(self):
        self.task['engine'] = 'chromium'
        with patch('arl.acceptance.capture.bounded_process', return_value=2):
            self.assertEqual(self.execute()['gate'], 'BLOCKED')
        self.assertFalse(load_json(self.output/'control/receipt.json')['complete'])
        self.assertFalse((self.output/'coverage.json').exists())

    def test_replay_pinned_and_read_only(self):
        result = self.execute()
        fingerprint = load_json(self.output/'review.json')['receipt_sha256']
        after = self.root/'second'
        (self.output/'result.json').write_text('{"gate":"PASS"}', encoding='utf-8')
        (self.output/'claim-diff.json').unlink()
        proc = subprocess.run([sys.executable, '-m', 'arl', 'audit-ui', str(self.output),
                               '--run-id', result['run_id'], '--receipt-sha256', fingerprint,
                               '--out', str(after)], cwd=ROOT, timeout=10, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(load_json(after/'review.json')['pinned'])
        self.assertEqual((self.output/'coverage.json').read_bytes(), (after/'coverage.json').read_bytes())
        self.assertEqual(load_json(self.output/'result.json')['gate'], 'PASS')
        with self.assertRaises(ValueError):
            replay(self.output, result['run_id'], self.output/'nested', Policy())

    def test_rewritten_receipt_cannot_match_old_pin(self):
        result = self.execute()
        fingerprint = load_json(self.output/'review.json')['receipt_sha256']
        path = self.output/'control/receipt.json'
        path.write_bytes(path.read_bytes()+b' ')
        out = self.root/'second'
        self.assertEqual(replay(self.output, result['run_id'], out, Policy(), fingerprint)['gate'], 'BLOCKED')
        self.assertFalse((out/'coverage.json').exists())

    def test_lost_original_record(self):
        result = self.execute()
        (self.output/'raw/events.jsonl').unlink()
        out = self.root/'second'
        self.assertEqual(replay(self.output, result['run_id'], out, Policy())['gate'], 'BLOCKED')
        self.assertFalse((out/'coverage.json').exists())
