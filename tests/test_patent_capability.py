import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from arl.patent_capability import evaluate
from arl.input import load_json
from arl.runtime import run
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT/'examples/patent/casefile/complete.json'
SEARCH = ROOT/'research/patent/2026-10-05/search-record.json'


class CapabilityTests(unittest.TestCase):
    def test_does_not_call_offline_runner(self):
        with patch('arl.runtime.run', side_effect=AssertionError('nested harness')):
            result = evaluate(TASK.read_text(), search_json=SEARCH.read_text())
        self.assertEqual(result['execution_owner'], 'project')
        self.assertEqual(result['gate'], 'DEGRADED')
        self.assertIn('prior-art-comparison.md', result['documents'])
        self.assertNotIn('metrics', result)

    def test_same_domain_artifacts_as_offline(self):
        result = evaluate(TASK.read_text())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'run'
            offline = run(load_json(TASK), path)
            self.assertEqual(result['gate'], offline['gate'])
            for name in ['candidate', 'disclosure', 'disclosure-validation']:
                self.assertEqual(result['artifacts'][name], load_json(path/f'{name}.json'))

    def test_strict_still_blocks(self):
        self.assertEqual(evaluate(TASK.read_text(), 'strict')['gate'], 'BLOCKED')

    def test_worker_invalid_input_never_leaks_raw_text(self):
        result = subprocess.run([sys.executable, '-m', 'arl.patent_capability'],
            input=b'{"task_json":"SECRET invalid"}', capture_output=True, cwd=ROOT)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn(b'SECRET', result.stdout)
        self.assertEqual(json.loads(result.stdout)['gate'], 'BLOCKED')

    def test_import_does_not_load_runtime(self):
        result = subprocess.run([sys.executable, '-c',
            'import arl.patent_capability, arl.patent_research, sys; assert "arl.runtime" not in sys.modules'],
            capture_output=True, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
