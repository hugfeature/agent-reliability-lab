import hashlib
import io
import json
import unittest
from copy import deepcopy
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from xml.etree import ElementTree
from zipfile import ZipFile

from arl.contracts import InputError
from arl.patent_capability import evaluate
from arl.patent_export import to_docx
from arl.patent_search import MAX_BODY, fetch_publication, import_observations, prepare
from arl.patent_sources import source_provider

ROOT = Path(__file__).resolve().parents[1]
TASK = (ROOT/'examples/patent/casefile/complete.json').read_text()
OBS = json.loads((ROOT/'research/patent/2026-10-06/observations.json').read_text())

# Independently synthetic HTML fixture resembling the source's documented microdata.
HTML = b'''<html><head><script>DO NOT QUOTE</script></head><body>
<dd itemprop="publicationNumber">CN123456789A</dd>
<section itemprop="abstract"><div>synthetic abstract</div></section>
<section itemprop="description"><p>First step.</p><p>Second <b>step</b>.</p><script>INJECTION</script></section>
<section itemprop="claims"><div>1. Synthetic claim.</div></section>
<table><span itemprop="publicationNumber">CN987654321A</span><tr>UNRELATED</tr></table></body></html>'''


class Response(io.BytesIO):
    def __init__(self, raw):
        super().__init__(raw)
        self.headers = Message()
        self.headers['Content-Type'] = 'text/html; charset=utf-8'


class Opener:
    def __init__(self, raw=HTML, failure=None):
        self.raw, self.failure, self.calls = raw, failure, []

    def open(self, request, **kwargs):
        self.calls.append(request.full_url)
        if self.failure:
            raise self.failure
        return Response(self.raw)


class SearchTests(unittest.TestCase):
    def test_prepare_is_host_owned_and_offline(self):
        with patch('arl.patent_search.build_opener', side_effect=AssertionError('network')):
            result = prepare(TASK, ['文本 去重', 'CN103970722A'])
        self.assertEqual(result['network_calls'], 0)
        self.assertEqual(result['status'], 'PLANNED')
        self.assertEqual(result['candidate_sha256'], OBS['candidate_sha256'])
        self.assertIn('CN', result['queries'][0]['fallback_url'])

    def test_import_extracts_source_lines_and_keeps_gaps(self):
        with patch('arl.runtime.run', side_effect=AssertionError('nested runtime')):
            result = import_observations(TASK, json.dumps(OBS))
        rows = result['artifacts']['feature-chart']['rows']
        self.assertTrue(any(r['status'] == 'EVIDENCE_GAP' for r in rows))
        quote = next(r['citations'][0]['quote'] for r in rows if r['citations'])
        self.assertEqual(quote, OBS['results'][0]['text'])
        self.assertEqual(result['gate'], 'DEGRADED')
        self.assertFalse(result['release_ready'])
        self.assertEqual(result['artifacts']['search-record']['queries'][0]['total_hits'], None)
        self.assertFalse(result['artifacts']['source-evidence']['source_authenticity_verified'])
        self.assertEqual(import_observations(TASK, json.dumps(OBS), 'strict')['gate'], 'BLOCKED')

    def test_packet_can_be_reused_but_not_tampered(self):
        first = import_observations(TASK, json.dumps(OBS))
        record = json.dumps(first['artifacts']['search-record'])
        packet = first['artifacts']['source-packet']
        second = evaluate(TASK, search_json=record, sources_json=json.dumps(packet))
        self.assertEqual(first['artifacts']['feature-chart'], second['artifacts']['feature-chart'])
        tampered = deepcopy(packet)
        tampered['documents'][0]['text'] += 'tamper'
        with self.assertRaises(InputError):
            evaluate(TASK, search_json=record, sources_json=json.dumps(tampered))
        with self.assertRaises(InputError):
            evaluate(TASK+' ', search_json=record, sources_json=json.dumps(packet))

    def test_model_cannot_supply_quote_or_out_of_range_lines(self):
        for change in ({'quote':'invented'}, {'line_start':0}, {'line_end':500}, {'fact_ids':['F999']}):
            obs = deepcopy(OBS)
            obs['results'][0]['selections'][0].update(change)
            with self.subTest(change=change), self.assertRaises(InputError):
                import_observations(TASK, json.dumps(obs))

    def test_source_identity_and_providers(self):
        for url in ('https://patents.google.com.evil.test/patent/CN103970722A/zh',
                    'https://patents.google.com/patent/CN999A/zh',
                    'https://epub.cnipa.gov.cn/', 'file:///tmp/private'):
            with self.subTest(url=url), self.assertRaises(InputError):
                source_provider(url, 'CN103970722A')
        self.assertEqual(source_provider('https://epub.cnipa.gov.cn/detail?publication=CN103970722A',
                                        'CN103970722A'), 'cnipa_epub')
        # The detail URL above is a synthetic URL-contract fixture, not a verified API route.

    def test_failed_query_is_not_zero_hits(self):
        obs = deepcopy(OBS)
        obs['results'] = []
        result = import_observations(TASK, json.dumps(obs))
        self.assertEqual(result['status'], 'NO_INSPECTED_DOCUMENTS')
        self.assertEqual(result['novelty'], 'NOT_DETERMINED')
        obs['queries'][0]['total_hits'] = 0
        with self.assertRaises(InputError):
            import_observations(TASK, json.dumps(obs))

    def test_fetch_extracts_only_body_and_confirms_own_number(self):
        opener = Opener()
        result = fetch_publication('cn 123456789 a', opener=opener)
        self.assertEqual(result['status'], 'FETCHED_LIMITED')
        self.assertEqual(opener.calls, ['https://patents.google.com/patent/CN123456789A/zh'])
        self.assertIn('First step.', result['text'])
        for unwanted in ['INJECTION', 'DO NOT QUOTE', 'UNRELATED']:
            self.assertNotIn(unwanted, result['text'])
        self.assertEqual(result['sha256'], hashlib.sha256(result['text'].encode()).hexdigest())
        result = fetch_publication('CN987654321A', opener=Opener())
        self.assertEqual(result['reason'], 'PUBLICATION_ID_NOT_CONFIRMED')

    def test_fetch_failures_and_limits_are_explicit_without_retry(self):
        opener = Opener(failure=HTTPError('https://patents.google.com', 503, 'Unavailable', {}, None))
        result = fetch_publication('CN123456789A', opener=opener)
        self.assertEqual(result['reason'], 'HTTP_503')
        self.assertEqual(len(opener.calls), 1)
        self.assertNotIn('text', result)
        self.assertEqual(fetch_publication('CN123456789A', opener=Opener(b'x'*(MAX_BODY+1)))['reason'],
                         'RESPONSE_TOO_LARGE')
        opener = Opener()
        with self.assertRaises(InputError):
            fetch_publication('CN123456789A/../../private', opener=opener)
        self.assertEqual(opener.calls, [])

    def test_redirect_is_not_followed(self):
        from arl.patent_search import NoRedirect
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, 'Redirect', {},
                                                        'http://127.0.0.1/private'))
        result = fetch_publication('CN123456789A', opener=Opener(
            failure=HTTPError('https://patents.google.com', 302, 'Redirect', {}, None)))
        self.assertEqual(result['reason'], 'HTTP_302')

    def test_empty_selections_cannot_clear_evidence_gaps(self):
        obs = deepcopy(OBS)
        obs['results'][0]['selections'] = []
        result = import_observations(TASK, json.dumps(obs))
        self.assertTrue(all(r['status'] == 'EVIDENCE_GAP' for r in result['artifacts']['feature-chart']['rows']))
        self.assertIn('SOURCE_FEATURE_CITATION_GAP', [f['code'] for f in result['findings']])
        self.assertEqual(import_observations(TASK, json.dumps(obs), 'strict')['gate'], 'BLOCKED')

    def test_word_export_preserves_draft_status_and_source_content(self):
        result = import_observations(TASK, json.dumps(OBS))
        with ZipFile(io.BytesIO(to_docx(result))) as archive:
            for name in archive.namelist():
                ElementTree.fromstring(archive.read(name))
            body = archive.read('word/document.xml').decode()
            self.assertIn('待人工复核', body)
            self.assertIn('CN103970722A', body)
            self.assertIn('https://patents.google.com', body)
        result['release_ready'] = True
        with self.assertRaises(InputError):
            to_docx(result)


if __name__ == '__main__':
    unittest.main()
