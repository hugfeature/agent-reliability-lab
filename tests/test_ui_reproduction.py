"""Independent capture identity and conservative reproduction decisions."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arl.acceptance.ledger import Recorder
from arl.acceptance.reproduction import compare
from arl.contracts import Policy
from arl.domains.ui_acceptance import register, stages
from arl.input import load_json
from arl.runtime import run

ROOT = Path(__file__).resolve().parents[1]


class Reproduction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root/'app'
        shutil.copytree(ROOT/'examples/ui/acceptance', self.base)
        self.out = self.root/'decision'
        self.task = load_json(self.base/'partial.json')
        self.policy = Policy()
        self.first = self.capture('first', ['CLOSED'])

    def capture(self, name, values):
        scope, dest = self.root/('scope-' + name), self.root/name
        register(self.task, scope, self.policy, self.base)
        pin = load_json(scope/'registration.json')['scope_sha256']
        self.task['visits'] = [dict(path='/#/orders', actions=['lookup'] * len(values))]
        # Inject a display fault before sealing the fixture. Keep the original rule unchanged.
        original = Recorder.record
        stream = iter(values)

        def observe(rec, kind, *args, **fields):
            if kind == 'observe':
                fields['value'] = fields['projection']['value'] = next(stream)
            return original(rec, kind, *args, **fields)

        with patch.object(Recorder, 'record', observe):
            result = run(self.task, dest, self.policy, base_dir=self.base, stages=stages(pin))
        receipt = load_json(dest/'capture-receipt.json')
        self.assertTrue(receipt['complete'])
        return dest, result['run_id'], pin, receipt['receipt_sha256']

    def decision(self, second, expected, gate, first=None):
        result = compare(first or self.first, second, self.out, self.policy)
        self.assertEqual(result['gate'], gate)
        row = load_json(self.out/'reproduction.json')
        self.assertEqual(row['statuses'], [expected])
        self.assertIsNone(row['human_decision'])
        self.assertFalse(result['release_ready'])
        return row

    def test_rerun_failure_is_retained_after_success_and_reports_ignored(self):
        second = self.capture('rerun', ['CLOSED', 'OPEN'])
        for capture in [self.first, second]:
            (capture[0]/'coverage.json').write_text('{"mismatches":[]}', encoding='utf-8')
        report = self.decision(second, 'REPRODUCED', 'BLOCKED')
        row, = report['differences']
        self.assertEqual([r['match'] for r in row['observations']], [False, True])

    def test_copy_of_original_is_not_a_rerun(self):
        dup = self.root/'copy'
        shutil.copytree(self.first[0], dup)
        result = compare(self.first, (dup, *self.first[1:]), self.out, self.policy)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertFalse((self.out/'reproduction.json').exists())
        self.assertIn('same run', result['findings'][0]['message'])

    def test_same_screen_without_target_action_is_insufficient(self):
        self.decision(self.capture('rerun', []), 'INSUFFICIENT_EVIDENCE', 'DEGRADED')

    def test_missing_projection_cannot_clear_a_difference(self):
        second = self.capture('rerun', ['OPEN'])
        next((second[0]/'raw/checks').glob('*.json')).unlink()
        self.decision(second, 'INSUFFICIENT_EVIDENCE', 'DEGRADED')

    def test_one_clean_rerun_is_not_a_false_positive_verdict(self):
        self.decision(self.capture('rerun', ['OPEN']), 'NOT_REPRODUCED', 'DEGRADED')

    def test_different_failure_does_not_reproduce_original(self):
        self.decision(self.capture('rerun', ['OTHER']), 'DIFFERENT_RESULT', 'BLOCKED')

    def test_changed_build_is_incomparable(self):
        with (self.base/'store.html').open('a', encoding='utf-8') as fp:
            fp.write('<!-- different build -->')
        report = self.decision(self.capture('rerun', ['OPEN']), 'INCOMPARABLE', 'DEGRADED')
        self.assertIn('build', report['changed'])

    def test_changed_expected_value_cannot_clear_a_difference(self):
        path = self.base/'rules.json'
        rule = load_json(path)
        rule['check']['expected'] = 'CLOSED'
        path.write_text(json.dumps(rule), encoding='utf-8')
        self.decision(self.capture('rerun', ['CLOSED']), 'INCOMPARABLE', 'DEGRADED')

    def test_unsubstantiated_first_report(self):
        self.decision(self.capture('rerun', ['OPEN']), 'NO_BASELINE_MISMATCH', 'DEGRADED',
                      self.capture('baseline', ['OPEN']))

    def test_cli_wrong_receipt_is_blocked_without_result(self):
        second = self.capture('rerun', ['OPEN'])
        proc = subprocess.run([sys.executable, '-m', 'arl', 'compare-ui', '--first', *self.first,
                               '--second', *second[:3], self.first[3], '--out', self.out], cwd=ROOT,
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(load_json(self.out/'result.json')['gate'], 'BLOCKED')
        self.assertFalse((self.out/'reproduction.json').exists())
