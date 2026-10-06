import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arl.contracts import Policy
from arl.patent_research import run_with_search
from arl.domains import patent_casefile

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / 'examples/patent/casefile/complete.json'
RECORD = ROOT / 'research/patent/2026-10-05/search-record.json'


class PatentResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / 'run'
        self.record = json.loads(RECORD.read_text())

    def execute(self, policy='direct', task=TASK):
        path = self.root / 'record.json'
        path.write_text(json.dumps(self.record))
        return run_with_search(task, path, self.out, Policy(policy))

    def artifact(self, name):
        return json.loads((self.out / f'{name}.json').read_text())

    def test_import_preserves_record_and_separates_verification(self):
        result = self.execute()
        self.assertEqual(result['gate'], 'DEGRADED')
        self.assertFalse(result['release_ready'])
        self.assertEqual(self.artifact('search-record'), self.record)
        self.assertFalse(self.artifact('search-import')['source_content_verified'])
        self.assertEqual(self.artifact('search-plan')['status'], 'EXECUTED_LIMITED')
        codes = {f['code'] for f in result['findings']}
        self.assertNotIn('PRIOR_ART_SEARCH_PENDING', codes)
        self.assertIn('PRIOR_ART_REVIEW_PENDING', codes)
        self.assertIn('MATERIAL_HYPOTHESIS', codes)
        self.assertEqual(len(self.artifact('prior-art-comparison')['rows']), 5)
        self.assertIn('已导入有限记录', (self.out/'disclosure.md').read_text())
        self.assertTrue((self.out/'research-review.md').exists())

    def test_strict_never_approves_limited_search(self):
        self.assertEqual(self.execute('strict')['gate'], 'BLOCKED')

    def test_candidate_mutation_blocks_import(self):
        task = json.loads(TASK.read_text())
        task['casefile']['title'] += 'changed'
        path = self.root/'task.json'
        path.write_text(json.dumps(task))
        self.assertEqual(self.execute(task=path)['gate'], 'BLOCKED')
        self.assertFalse((self.out/'search-import.json').exists())

    def test_unknown_fact_blocks(self):
        self.record['results'][0]['fact_ids'] = ['F999']
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_url_identifier_mismatch_blocks(self):
        self.record['results'][0]['url'] = self.record['results'][1]['url']
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_duplicate_publication_blocks(self):
        self.record['results'][1] = copy.deepcopy(self.record['results'][0])
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_inconsistent_count_blocks(self):
        self.record['selected_document_count'] = 900
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_publication_after_access_blocks(self):
        self.record['results'][0]['publication_date'] = '2099-01-01'
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_unsupported_approval_blocks(self):
        self.record['release_ready'] = True
        self.assertEqual(self.execute()['gate'], 'BLOCKED')

    def test_missing_feature_comparison_exposed(self):
        self.record['results'][0]['fact_ids'] = ['F4']
        result = self.execute()
        self.assertTrue(any(f['code'] == 'FEATURE_COMPARISON_GAP' for f in result['findings']))

    def test_post_import_corruption_blocks(self):
        original = patent_casefile.disclosure
        def corrupt(state):
            original(state)
            state.artifacts['prior-art-comparison']['rows'][0]['fact_ids'] = ['F999']
        with patch.object(patent_casefile, 'disclosure', corrupt):
            result = self.execute()
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertFalse((self.out/'research-validation.json').exists())

    def test_record_path_metadata_is_not_followed(self):
        self.record['candidate_path'] = '/nonexistent/private.json'
        self.assertEqual(self.execute()['gate'], 'DEGRADED')

    def test_manifest_covers_research_artifacts(self):
        self.execute()
        files = self.artifact('manifest')['files']
        for name in ['search-record.json', 'prior-art-comparison.md', 'research-review.md']:
            self.assertEqual(files[name], hashlib.sha256((self.out/name).read_bytes()).hexdigest())

    def test_cli_import(self):
        process = subprocess.run([sys.executable, '-m', 'arl', 'run', str(TASK),
            '--search-record', str(RECORD), '--out', str(self.out)], cwd=ROOT, capture_output=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(self.artifact('search-plan')['result_count'], 5)

    def test_non_patent_task_rejected(self):
        self.assertEqual(self.execute(task=ROOT/'examples/testcases/normal.json')['gate'], 'BLOCKED')
