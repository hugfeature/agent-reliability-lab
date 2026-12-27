"""Offline controls for the fixed, opt-in catalogue adapter."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arl.acceptance import catalog
from arl.acceptance.fixture import placeholder
from arl.acceptance.ledger import digest, encode
from arl.contracts import InputError, Policy
from arl.input import load_json
from arl.runtime import run


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root/'capture'
        self.raw = self.out/'raw'
        (self.raw/'shots').mkdir(parents=True)
        self.rid = 'test-catalogue'
        self.mode = 'fixture'

        def shot(index):
            png = placeholder(index)
            key = digest(png)
            (self.raw/'shots'/(key+'.png')).write_bytes(png)
            return key

        self.record = dict(run_id=self.rid, mode=self.mode, homeShot=shot(0),
                           menu=[row[:] for row in catalog.MENU], visits=[], log=[])
        for i in catalog.STEPS:
            label, url = catalog.MENU[i]
            self.record['visits'].append(dict(heading=label, cards=7, shot=shot(i+1)))
            self.record['log'].append(dict(method='GET', url=url, status=200))
        book = dict(url=catalog.ORIGIN+'/catalogue/blue-moon_24/index.html',
                    title='Blue Moon', amount='£24.30')
        self.record.update(listing=book, detail=dict(book, shot=shot(32)))
        self.record['log'].append(dict(method='GET', url=book['url'], status=200))

    def seal(self):
        scope = encode(catalog.plan(self.rid, self.mode))
        data = encode(self.record)
        (self.raw/'plan.json').write_bytes(scope)
        (self.raw/'observation.json').write_bytes(data)
        return digest(scope + data)

    def review(self):
        return catalog.read_bundle(self.raw, self.rid, self.seal(), self.mode)

    def test_four_clicks_are_three_categories_and_one_ui_check(self):
        result = self.review()
        self.assertEqual((result['visits'], result['visited'], result['denominator']), (4, 3, 10))
        self.assertTrue(result['match'])
        self.assertFalse(result['backend_verified'])
        self.assertIsNone(result['business_complete'])
        self.assertEqual(len(result['missing']), 7)

    def test_modified_scope_and_rewritten_observation_do_not_replay(self):
        pin = self.seal()
        for filename in ('plan.json', 'observation.json'):
            with self.subTest(filename=filename):
                self.seal()
                with (self.raw/filename).open('ab') as fp:
                    fp.write(b' ')
                with self.assertRaises(InputError):
                    catalog.read_bundle(self.raw, self.rid, pin, self.mode)

    def test_missing_picture_and_reused_picture(self):
        old = self.record['detail']['shot']
        self.record['detail']['shot'] = self.record['visits'][0]['shot']
        with self.assertRaises(InputError):
            self.review()
        self.record['detail']['shot'] = old
        (self.raw/'shots'/(old+'.png')).unlink()
        with self.assertRaises(InputError):
            self.review()

    def test_no_credit_for_wrong_object_wrong_origin_or_missing_price(self):
        for field, value in [('title', 'Another title'), ('amount', ''), ('amount', '£1.123'),
                             ('url', 'https://elsewhere.invalid/catalogue/blue-moon_24/index.html'),
                             ('url', catalog.ORIGIN+'/catalogue/another_20/index.html')]:
            with self.subTest(field=field, value=value):
                original = self.record['detail'][field]
                self.record['detail'][field] = value
                with self.assertRaises(InputError):
                    self.review()
                self.record['detail'][field] = original

    def test_incomplete_or_ambiguous_visits_have_no_coverage(self):
        for row, key, value in [(self.record['log'][0], 'status', 404),
                                (self.record['log'][1], 'method', 'POST'),
                                (self.record['visits'][2], 'heading', 'Other'),
                                (self.record['visits'][2], 'cards', True),
                                (self.record['visits'][0], 'cards', 0)]:
            original = row[key]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(InputError):
                self.review()
            row[key] = original
        self.record['log'].pop()
        with self.assertRaises(InputError):
            self.review()

    def test_online_runner_cannot_be_selected_in_a_task(self):
        with patch('arl.acceptance.catalog.bounded_process') as worker:
            task = dict(schema_version='1', domain='ui', backend='catalog', data_origin='public_demo',
                        task_id='catalog-live', allow_network=True)
            self.assertEqual(run(task, self.root/'run')['gate'], 'BLOCKED')
            with self.assertRaises(InputError):
                catalog.execute(self.root/'unspecified', Policy())
            with self.assertRaises(InputError):
                catalog.execute(self.root/'both', Policy(), allow_network=True, replay=self.out)
            worker.assert_not_called()

    def test_browser_failure_produces_no_result_or_fallback(self):
        with patch('arl.acceptance.catalog.shutil.which', return_value='node'), \
                patch('arl.acceptance.catalog.bounded_process', return_value=2):
            result = catalog.execute(self.root/'bad', Policy(), allow_network=True)
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertFalse((self.root/'bad/catalog-review.json').exists())

    def test_replay_requires_correct_mode_receipt_and_original_id(self):
        with patch('arl.acceptance.catalog.bounded_process') as worker:
            for index, (rid, pin) in enumerate([(self.rid, self.seal()), ('other', self.seal()),
                                                (self.rid, 'garbage')]):
                result = catalog.execute(self.root/str(index), Policy(), replay=self.out, run_id=rid,
                                         receipt_sha256=pin)
                self.assertEqual(result['gate'], 'BLOCKED')
            with self.assertRaises(InputError):
                catalog.execute(self.out/'nested', Policy(), replay=self.out, run_id=self.rid,
                                receipt_sha256=self.seal())
            worker.assert_not_called()

    def test_cli_offline_recompute_ignores_existing_report_and_catches_wrong_price(self):
        # Only the payload shape is under test. No live session occurs in these tests.
        self.mode = self.record['mode'] = 'public'
        (self.out/'catalog-review.json').write_text('{"visited":10,"match":true}', encoding='utf-8')
        for name, price, gate, code in [('same', '£24.30', 'DEGRADED', 0),
                                        ('changed', '£24.31', 'BLOCKED', 2)]:
            self.record['detail']['amount'] = price
            dest = self.root/name
            proc = subprocess.run([sys.executable, '-m', 'arl', 'catalog-ui', '--replay', str(self.out),
                                   '--run-id', self.rid, '--receipt-sha256', self.seal(), '--out', str(dest)],
                                  cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, code, proc.stderr)
            result = load_json(dest/'result.json')
            self.assertEqual(result['execution_mode'], 'offline_public_replay')
            self.assertEqual(result['gate'], gate)
            self.assertEqual(load_json(dest/'catalog-review.json')['visited'], 3)
            self.assertEqual(load_json(dest/'catalog-review.json')['match'], name == 'same')
            self.assertFalse(result['release_ready'])
