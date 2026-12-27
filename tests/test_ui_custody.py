"""Controls for joint omissions, self-consistent rewrites and engine substitution."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arl.contracts import Policy
from arl.domains import ui_acceptance as ui
from arl.input import load_json
from arl.runtime import run

ROOT = Path(__file__).resolve().parents[1]


class Custody(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root/'app'
        shutil.copytree(ROOT/'examples/ui/lending', self.base)
        self.task = load_json(self.base/'partial.json')
        self.out = self.root/'evidence'
        self.policy = Policy('strict')

    def register(self, name='registration'):
        directory = self.root/name
        with patch('arl.acceptance.capture.bounded_process', side_effect=AssertionError('must not execute')):
            result = ui.register(self.task, directory, self.policy, self.base)
        self.assertEqual(result['gate'], 'NEEDS_REVIEW')
        self.assertFalse((directory/'raw').exists())
        return load_json(directory/'registration.json')['scope_sha256']

    def reduced(self):
        html = self.base/'store.html'
        html.write_text(html.read_text(encoding='utf-8').replace('availability location','availability')
                        .replace('condition deposit','condition'), encoding='utf-8')
        rules = load_json(self.base/'rules.json')
        rules['operations'] = [o for o in rules['operations'] if o['id'] in ('L1','L3')]
        (self.base/'rules.json').write_text(json.dumps(rules), encoding='utf-8')
        self.task['visits'][-1]['actions'] = ['condition']

    def execute(self, pin):
        return run(self.task, self.out, self.policy, base_dir=self.base, stages=ui.stages(pin))

    def test_joint_omission_before_run_is_blocked_before_any_action(self):
        approved = self.register()
        self.reduced()
        result = self.execute(approved)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertIn('scope', result['findings'][0]['message'])
        self.assertFalse((self.out/'raw').exists())

    def test_unpinned_scope_cannot_claim_full_review(self):
        self.reduced()
        self.task['scope_sha256'] = self.register()
        result = run(self.task, self.out, self.policy, base_dir=self.base)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertIn('UI_SCOPE_UNPINNED', {x['code'] for x in result['findings']})

    def test_new_receipt_does_not_replace_original_scope(self):
        original = self.register()
        self.reduced()
        reduced = self.register('changed')
        result = self.execute(reduced)
        self.assertEqual(result['gate'], 'NEEDS_REVIEW')
        pin = load_json(self.out/'review.json')['receipt_sha256']
        reviewed = ui.replay(self.out, result['run_id'], self.root/'review', self.policy, pin, original)
        self.assertEqual(reviewed['gate'], 'BLOCKED')
        self.assertFalse((self.root/'review/coverage.json').exists())

    def test_fingerprint_ignores_claim_and_traversal_but_binds_engine(self):
        approved = self.register()
        self.task['claim'] = []
        self.task['visits'].reverse()
        self.assertEqual(approved, self.register('other'))
        self.task['engine'] = 'chromium'
        self.assertNotEqual(approved, self.register('browser'))
        self.assertEqual(self.execute(approved)['gate'], 'BLOCKED')
        self.assertFalse((self.out/'raw').exists())

    def test_missing_receipt_pin_prevents_strict_review(self):
        self.reduced()
        pin = self.register()
        run_id = self.execute(pin)['run_id']
        result = ui.replay(self.out, run_id, self.root/'replay', self.policy, None, pin)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertIn('UI_RECEIPT_UNPINNED', {x['code'] for x in result['findings']})

    def rewrite(self):
        events = self.out/'raw/events.jsonl'
        events.write_bytes(events.read_bytes().replace(b'"tab": "main"', b'"tab": "alternate"'))
        path = self.out/'control/receipt.json'
        receipt = load_json(path)
        receipt['events_sha256'] = hashlib.sha256(events.read_bytes()).hexdigest()
        path.write_text(json.dumps(receipt), encoding='utf-8')

    def test_replace_between_capture_and_initial_assessment(self):
        self.reduced()
        pin = self.register()
        pipeline = ui.stages(pin)
        pipeline.insert(2, ('interleaved replacement', lambda state: self.rewrite()))
        result = run(self.task, self.out, self.policy, base_dir=self.base, stages=pipeline)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertIn('receipt', result['findings'][0]['message'])
        self.assertFalse((self.out/'coverage.json').exists())

    def test_pinned_receipt_detects_coordinated_rewrite(self):
        pin = self.register()
        run_id = self.execute(pin)['run_id']
        original = load_json(self.out/'review.json')['receipt_sha256']
        self.rewrite()
        result = ui.replay(self.out, run_id, self.root/'review', self.policy, original, pin)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertFalse((self.root/'review/coverage.json').exists())

    def test_cli_two_pins_and_no_capture_during_replay(self):
        self.reduced()
        p = self.base/'partial.json'
        p.write_text(json.dumps(self.task), encoding='utf-8')

        def cli(command, source, output, *args):
            proc = subprocess.run([sys.executable, '-m', 'arl', command, str(source), '--out', str(output),
                                   '--policy', 'strict', *args], cwd=ROOT, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(load_json(output/'result.json')['gate'], 'NEEDS_REVIEW')
        cli('plan-ui', p, self.root/'plan')
        scope = load_json(self.root/'plan/registration.json')['scope_sha256']
        cli('run', p, self.out, '--scope-sha256', scope)
        receipt = load_json(self.out/'review.json')['receipt_sha256']
        rid = load_json(self.out/'result.json')['run_id']
        cli('audit-ui', self.out, self.root/'second', '--run-id', rid,
            '--scope-sha256', scope, '--receipt-sha256', receipt)
        self.assertEqual(load_json(self.out/'coverage.json'), load_json(self.root/'second/coverage.json'))
        self.assertFalse((self.root/'second/raw').exists())
