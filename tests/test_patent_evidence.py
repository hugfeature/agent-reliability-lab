import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from arl.contracts import InputError
from arl.patent_evidence import verify_bundle
from arl.patent_research import run_with_search

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'research/patent/2026-10-05'


class PatentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(BASE/'evidence', self.root/'evidence')
        self.path = self.root/'evidence/bundle.json'
        self.bundle = json.loads(self.path.read_text())
        self.record = json.loads((BASE/'search-record.json').read_text())

    def verify(self):
        self.path.write_text(json.dumps(self.bundle))
        return verify_bundle(self.path, self.record)

    def test_exact_quotes_not_authenticity(self):
        evidence = self.verify()['source-evidence']
        self.assertEqual(len(evidence['documents']), 5)
        self.assertFalse(evidence['source_authenticity_verified'])
        self.assertFalse(evidence['semantic_support_verified'])
        self.assertEqual(evidence['documents'][0]['uncited_fact_ids'], ['F4'])

    def test_changed_search_version_rejected(self):
        self.record['open_questions'][0]['question'] += 'changed'
        with self.assertRaises(InputError): self.verify()

    def test_snapshot_tampering_rejected(self):
        (self.root/'evidence/D1.txt').write_text('tampered')
        with self.assertRaises(InputError): self.verify()

    def test_fabricated_quote_rejected(self):
        self.bundle['documents'][0]['citations'][0]['quote'] = 'not in the patent'
        with self.assertRaises(InputError): self.verify()

    def test_wrong_line_rejected(self):
        self.bundle['documents'][0]['citations'][0]['line_start'] = 2
        with self.assertRaises(InputError): self.verify()

    def test_wrong_feature_rejected(self):
        self.bundle['documents'][0]['citations'][0]['fact_ids'] = ['F999']
        with self.assertRaises(InputError): self.verify()

    def test_path_escape_rejected(self):
        self.bundle['documents'][0]['snapshot_path'] = '../outside.txt'
        with self.assertRaises(InputError): self.verify()

    def test_symlink_escape_rejected(self):
        outside = self.root/'outside.txt'
        outside.write_text('data')
        (self.root/'evidence/escape.txt').symlink_to(outside)
        self.bundle['documents'][0]['snapshot_path'] = 'escape.txt'
        with self.assertRaises(InputError): self.verify()

    def test_missing_document_visible(self):
        self.bundle['documents'].pop()
        self.assertEqual(self.verify()['source-evidence']['missing_document_ids'], ['D5'])

    def test_newline_normalization_retains_raw_hash(self):
        document = self.bundle['documents'][0]
        path = self.root/'evidence/D1.txt'
        raw = b'\xef\xbb\xbf' + path.read_bytes().replace(b'\n', b'\r\n')
        path.write_bytes(raw)
        document['sha256'] = hashlib.sha256(raw).hexdigest()
        self.assertEqual(self.verify()['source-evidence']['documents'][0]['status'], 'LOCAL_QUOTE_MATCHED')

    def test_integrated_outputs_keep_gaps(self):
        out = self.root/'run'
        result = run_with_search(ROOT/'examples/patent/casefile/complete.json', BASE/'search-record.json',
                                 out, evidence_path=self.path)
        self.assertEqual(result['gate'], 'DEGRADED')
        codes = {f['code'] for f in result['findings']}
        self.assertIn('SOURCE_AUTHENTICITY_PENDING', codes)
        self.assertIn('FEATURE_CITATION_GAP', codes)
        self.assertFalse(result['release_ready'])
        manifest = json.loads((out/'manifest.json').read_text())['files']
        self.assertIn('source-snapshots.json', manifest)
        self.assertIn('本地引文核对', (out/'prior-art-comparison.md').read_text())
