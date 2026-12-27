"""Deliberately separate who selects the denominator from who picks the actions."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from arl.contracts import Policy
from arl.domains.ui_acceptance import register, replay, stages
from arl.input import load_json
from arl.runtime import run


class Lending(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)/'lending'
        self.out = Path(root.name)/'out'
        shutil.copytree(Path(__file__).resolve().parents[1]/'examples/ui/lending', self.base)
        self.task = load_json(self.base/'partial.json')
        self.rules = load_json(self.base/'rules.json')

    def execute(self, gate='DEGRADED', policy='direct', *, pin=False):
        (self.base/'rules.json').write_text(json.dumps(self.rules), encoding='utf-8')
        pipeline = None
        if pin:
            register(self.task, self.base.parent/'plan', Policy(), self.base)
            pipeline = stages(load_json(self.base.parent/'plan/registration.json')['scope_sha256'])
        result = run(self.task, self.out, Policy(policy), base_dir=self.base, stages=pipeline)
        self.assertEqual(result['gate'], gate, result)
        self.assertFalse(result['release_ready'])
        return result

    def test_full_page_counts_hide_missing_actions(self):
        result = self.execute()
        report = load_json(self.out/'coverage.json')
        self.assertEqual((report['denominator'], report['visited'], report['verified']), (2, 2, 2))
        depth = report['operation_coverage']
        self.assertEqual([depth[k] for k in ('planned','operated','checked')], [4,3,2])
        self.assertEqual(depth['unexecuted'], ['shelf/location'])
        self.assertEqual(depth['unknown_expectations'], ['loan/deposit'])
        self.assertEqual(depth['unchecked'], ['shelf/location', 'loan/deposit'])
        self.assertEqual(report['mismatches'], [])
        self.assertIn('UI_EXPECTATION_UNKNOWN', {item['code'] for item in result['findings']})
        self.assertEqual(load_json(self.out/'claim-diff.json')['unsupported'], [])
        self.assertEqual(load_json(self.out/'claim-diff.json')['checks_unsupported'],
                         ['loan/deposit', 'shelf/location'])
        self.assertIn('押金金额尚未约定', (self.out/'acceptance.md').read_text(encoding='utf-8'))

    def test_all_executed_does_not_assign_an_expectation(self):
        self.task['visits'][0]['actions'].append('location')
        result = self.execute('BLOCKED','strict')
        report = load_json(self.out/'coverage.json')
        depth = report['operation_coverage']
        self.assertEqual((depth['operated'],depth['checked'],depth['unexecuted']), (4,3,[]))
        self.assertEqual(report['pages'][1]['operations']['deposit']['checks'], [])
        self.assertEqual(report['pages'][1]['operations']['deposit']['observations'][0]['value'], '35')
        self.assertFalse(report['gaps'])
        new = self.base.parent/'review'
        replay(self.out, result['run_id'], new, Policy('strict'))
        self.assertEqual(load_json(new/'coverage.json'), report)

    def test_same_endpoint_still_distinguishes_actions(self):
        self.task['visits'][0]['actions'] = ['location', 'availability', 'location']
        self.execute()
        page = load_json(self.out/'coverage.json')['pages'][0]
        self.assertEqual([c['actual'] for c in page['checks']], ['A-12', 'READY', 'A-12'])
        self.assertEqual(len(page['operations']['location']['checks']), 2)

    def test_no_inferred_pass_if_known_rule_is_wrong(self):
        self.rules['operations'][0]['check']['expected'] = 'UNAVAILABLE'
        self.execute('BLOCKED')
        self.assertEqual(load_json(self.out/'coverage.json')['mismatches'], ['shelf'])

    def test_cannot_drop_action_from_inventory(self):
        self.rules['operations'].pop()
        self.execute('BLOCKED')
        self.assertFalse((self.out/'coverage.json').exists())

    def test_cannot_drop_page_from_reviewed_scope(self):
        self.rules['page_ids'].pop()
        self.execute('BLOCKED')
        self.assertFalse((self.out/'coverage.json').exists())

    def test_missing_reason_for_unknown(self):
        del self.rules['operations'][-1]['check']['unknown_reason']
        self.execute('BLOCKED')
        self.assertFalse((self.out/'coverage.json').exists())

    def test_duplicate_source_ids(self):
        self.rules['operations'][0]['id'] = 'L2'
        self.execute('BLOCKED')
        self.assertFalse((self.out/'coverage.json').exists())

    def test_wrong_control_cannot_issue_action(self):
        self.task['visits'][0]['actions'] = ['condition']
        self.execute('BLOCKED')
        self.assertFalse((self.out/'coverage.json').exists())

    def test_wrong_object_preserves_old_page_and_withholds_check(self):
        self.task['visits'][1]['actions'] = ['location']
        self.execute()
        report = load_json(self.out/'coverage.json')
        self.assertEqual(report['visited'], 2)
        self.assertEqual(report['operation_coverage']['operated'], 4)
        self.assertEqual(report['operation_coverage']['checked'], 2)
        self.assertIn('shelf/location', report['operation_coverage']['unchecked'])
        self.assertTrue(report['gaps'])

    def test_new_frozen_requirement_allows_full_check(self):
        check = self.rules['operations'][-1]['check']
        check.pop('unknown_reason')
        check['expected'] = '35'
        self.task['visits'][0]['actions'].append('location')
        self.execute('NEEDS_REVIEW', 'strict', pin=True)
        self.assertEqual(load_json(self.out/'coverage.json')['operation_coverage']['checked'], 4)

    def test_unknown_expectation_does_not_disguise_unexecuted_action(self):
        self.task['visits'][-1]['actions'] = ['condition']
        self.task.pop('claim')
        self.execute()
        depth = load_json(self.out/'coverage.json')['operation_coverage']
        self.assertIn('loan/deposit', depth['unexecuted'])
        self.assertIn('loan/deposit', depth['unknown_expectations'])
        self.assertIn('loan/deposit', load_json(self.out/'claim-diff.json')['checks_unsupported'])

    def test_invalid_claim_does_not_change_gate_or_counts(self):
        self.task['claim_checked'] = {'all': True}
        self.execute()
        self.assertEqual(load_json(self.out/'claim-diff.json')['checks_status'], 'INVALID_CLAIM')
        self.assertEqual(load_json(self.out/'coverage.json')['operation_coverage']['checked'], 2)

    def test_missing_action_source_on_page_blocks_execution(self):
        html = self.base/'store.html'
        html.write_text(html.read_text(encoding='utf-8').replace('availability location', 'availability'),
                        encoding='utf-8')
        self.execute('BLOCKED')
        self.assertFalse((self.out/'raw').exists())
