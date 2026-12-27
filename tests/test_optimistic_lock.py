"""Mutation, coverage and evidence controls for the offline lock domain."""

from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from arl.contracts import InputError, Policy
from arl.domains.optimistic_lock import stages
from arl.input import load_json
from arl.locks.extract import extract, sql_signals
from arl.locks.replay import judge
from arl.runtime import run, write_json
from scripts.evaluate_locks import score

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'examples/locks'
EDIT, IMPORT = 'editor/edit.sql#L1', 'batch/import.sql#L1'


class LockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.base = self.home / 'demo'
        shutil.copytree(DEMO, self.base)
        self.cfg = load_json(self.base / 'audit.json')
        self.out = self.home / 'run'
        self.cache = self.home / 'index.db'

    def audit(self, mode='scan', policy='direct', **kwargs):
        self.out = self.home / (self.out.name + 'x')
        return run(self.cfg, self.out, Policy(policy), base_dir=self.base,
                   stages=stages(mode, cache=self.cache, **kwargs))

    def get(self, name):
        return load_json(self.out / (name + '.json'))

    def rows(self):
        return {r['write']: r for r in self.get('writes')}

    def test_public_gold(self):
        result = self.audit('verify')
        self.assertEqual(result['gate'], 'BLOCKED')
        self.assertFalse(result['release_ready'])
        trials = self.get('trials')
        self.assertFalse(trials['application_verified'])
        stats = score(self.get('writes'), trials['results'], load_json(DEMO / 'gold.json'))
        self.assertEqual((stats['write_differences'], stats['trial_differences']), ([], []))
        self.assertEqual(self.get('lock-report')['observations'],
                         {'OVERWRITE': 3, 'STALE_REJECTED': 1, 'NOT_RUN': 4})

    def test_cross_service_stale_after_import(self):
        self.audit('verify', filters={'service': 'ingest'})
        report = self.get('lock-report')
        self.assertEqual((report['focus'], report['with_peers'], report['cross_service']), (1, 2, 2))
        results = self.get('trials')['results']
        self.assertEqual(len(results), 3)
        target = next(p for p in results if p['first'] == IMPORT and p['stale'] == EDIT)
        self.assertEqual(target['observation'], 'OVERWRITE')
        self.assertEqual(target['trace']['b']['readback']['amount'], 240)

    def test_fix_both_guards_without_changing_labels(self):
        shutil.copy(self.base / 'editor/edit.sql', self.base / 'bulk/import.sql')
        result = self.audit('verify', filters={'object': 'exhibit'})
        self.assertNotEqual(result['gate'], 'BLOCKED')
        self.assertEqual(self.get('lock-report')['observations'], {'STALE_REJECTED': 4})

    def test_missing_bump_despite_guard(self):
        sql = self.base / 'editor/edit.sql'
        sql.write_text(sql.read_text().replace(', version = version + 1', ''))
        self.audit('verify')
        self.assertIn('NO_BUMP', self.rows()[EDIT]['codes'])
        item = next(t for t in self.get('trials')['results'] if t['first'] == t['stale'] == EDIT)
        self.assertEqual(item['observation'], 'OVERWRITE')

    def test_no_frontend_token_false_assurance(self):
        f = self.base / 'web/ExhibitEdit.ts'
        f.write_text(f.read_text().replace(', version: card.version', ''))
        self.audit()
        self.assertIn('WEB_GAP', self.rows()[EDIT]['codes'])
        f.write_text(f.read_text().replace('amount: card.amount', 'amount: card.amount, version: latest.version'))
        self.audit()
        self.assertIn('REPLACE_TOKEN', self.rows()[EDIT]['codes'])

    def test_false_success_and_inconsistent_id(self):
        self.audit('verify')
        t = next(p['trace'] for p in self.get('trials')['results'] if p['observation'] == 'STALE_REJECTED')
        t['b']['status'] = 'accepted'
        self.assertEqual(judge(t), 'FALSE_SUCCESS')
        for field in ('sent', 'readback'):
            t2 = deepcopy(t)
            t2['b'][field]['id'] += 1
            self.assertEqual(judge(t2), 'INVALID_SETUP')
        t['b']['rows'] = False
        with self.assertRaises(InputError):
            judge(t)

    def test_wrong_snapshot_and_partial_import(self):
        self.audit('verify')
        trial = self.get('trials')['results'][0]
        bundle = {'snapshot': self.get('inventory')['snapshot'],
                  'observations': [dict(first=trial['first'], stale=trial['stale'], trace=trial['trace'],
                                        evidence_id='capture-01')]}
        path = self.home / 'obs.json'
        write_json(path, bundle)
        self.audit('verify', observations=path)
        self.assertEqual(self.get('trials')['source'], 'import')
        self.assertEqual(self.get('lock-report')['observations']['NOT_RUN'], 7)
        bundle['observations'] *= 2
        write_json(path, bundle)
        self.assertEqual(self.audit('verify', observations=path)['gate'], 'BLOCKED')
        self.assertFalse((self.out / 'trials.json').exists())
        bundle.update(snapshot='not-the-snapshot', observations=[])
        write_json(path, bundle)
        result = self.audit('verify', observations=path)
        self.assertEqual(result['findings'][0]['code'], 'EXECUTION_BLOCKED')

    def test_java_review_clues_preserve_source_lines(self):
        (self.base / 'editor/ExhibitEdit.java').write_text(
            'dto.setVersion(latest.getVersion());\n'
            'mapper.updateById(dto);\n'
            'catch (OptimisticLockException e) {}')
        self.audit()
        r = self.rows()['editor/ExhibitEdit.java#L2']
        self.assertTrue({'EMPTY_CATCH', 'TOKEN_RELOAD', 'UNCHECKED_RETURN'} <= set(r['codes']))
        self.assertFalse(r['runtime_verified'])
        pack = next(x for x in self.get('packs') if x['input']['write'] == r['write'])
        self.assertIn('editor/ExhibitEdit.java#L1', [x['ref'] for x in pack['input']['evidence']])

    def test_missing_observations_never_fall_back_to_simulation(self):
        path = self.home / 'empty.json'
        write_json(path, None)
        result = self.audit('verify', observations=path)
        self.assertEqual(result['findings'][0]['code'], 'EXECUTION_BLOCKED')
        self.assertFalse((self.out / 'trials.json').exists())

    def test_missing_citation_drops_policy(self):
        (self.base / 'prd/edit.md').unlink()
        self.audit('verify')
        self.assertIn('SOURCE_GAP', self.rows()[EDIT]['codes'])
        self.assertEqual(self.get('lock-report')['violations'], 2)

    def test_policy_conflict_beats_inference(self):
        self.cfg['policies'].append(dict(object='exhibit', action='edit', expect='allow', tier='P0', ref='other'))
        self.audit()
        self.assertEqual(self.rows()[EDIT]['expect'], 'conflict')
        self.assertIn('CONFLICT', self.rows()[EDIT]['codes'])

    def test_absent_policy_does_not_convert_trial_into_bug(self):
        self.cfg['policies'] = []
        self.assertEqual(self.audit('verify')['gate'], 'DEGRADED')
        self.assertEqual(self.get('lock-report')['violations'], 0)
        self.assertEqual(self.rows()[IMPORT]['policies'][0]['tier'], 'P3')
        self.assertEqual(self.rows()[IMPORT]['default_questions'][0]['scenario'], 'batch')

    def test_static_only_direct_and_strict(self):
        self.assertEqual(self.audit()['gate'], 'DEGRADED')
        self.assertFalse((self.out / 'trials.json').exists())
        self.assertEqual(self.audit(policy='strict')['gate'], 'BLOCKED')
        self.assertTrue((self.out / 'locks.md').is_file())

    def test_independent_denominator(self):
        self.cfg['expected_writes'].append('other/missing.sql#L81')
        self.audit()
        self.assertAlmostEqual(self.get('lock-report')['recall'], 0.8)
        self.cfg.pop('expected_writes')
        self.audit()
        self.assertIsNone(self.get('lock-report')['recall'])

    def test_alias_and_prd_filter(self):
        self.audit(filters={'prd': 'requirements/edit.md'})
        self.assertEqual(set(self.rows()), {EDIT, IMPORT})
        self.audit(filters={'module': 'exchange'})
        self.assertTrue(self.rows()[IMPORT]['focus'])
        self.assertFalse(self.rows()[EDIT]['focus'])

    def test_scopes_without_matches_are_visible(self):
        self.assertEqual(self.audit(filters={'service': 'none'})['gate'], 'DEGRADED')
        self.assertIn('no_selected_write', [g['reason'] for g in self.get('gaps')])

    def test_stale_bindings_block(self):
        self.cfg['bindings'] = {EDIT: {'object': 'exhibit', 'action': 'edit', 'web': ['ui/absent.ts#L2']}}
        self.assertEqual(self.audit()['gate'], 'BLOCKED')

    def test_ambiguous_write_kept(self):
        (self.base / 'editor/mystery.sql').write_text('UPDATE unmapped SET amount=:amount WHERE id=:id;')
        self.audit()
        self.assertIn('UNRESOLVED', self.rows()['editor/mystery.sql#L1']['codes'])
        self.assertEqual(self.get('gaps')[0]['reason'], 'unresolved_object')

    def test_pair_pages_exactly_once(self):
        self.audit()
        expected = self.get('pairs')
        self.cfg['pair_limit'] = 3
        all_pairs, offset = [], 0
        while offset is not None:
            self.audit(offset=offset)
            all_pairs.extend(self.get('pairs'))
            offset = self.get('lock-report')['next_offset']
        self.assertEqual(expected, all_pairs)
        self.assertEqual(self.audit(offset=8)['gate'], 'BLOCKED')

    def test_unmodified_and_prd_delta(self):
        self.audit('init')
        baseline = self.out
        self.audit('diff', baseline=baseline)
        self.assertEqual(self.get('indexing')['parsed'], 0)
        self.assertFalse(self.get('writes'))
        with (self.base / 'prd/edit.md').open('a', encoding='utf8') as f:
            f.write('修改展品卡。')
        self.audit('diff', baseline=baseline)
        self.assertEqual(self.get('indexing')['parsed'], 1)
        self.assertEqual(set(self.rows()), {EDIT, IMPORT})

    def test_shared_and_ruleset_invalidate(self):
        self.audit('init')
        baseline = self.out
        (self.base / 'core/version.txt').write_text('v2')
        self.audit('diff', baseline=baseline)
        self.assertTrue(self.get('changes')['global'])
        self.assertEqual(len(self.rows()), 4)
        self.cfg['policies'] = []
        self.audit('diff', baseline=self.out)
        self.assertTrue(self.get('changes')['global'])
        self.assertEqual(self.get('indexing')['parsed'], 0)

    def test_delete_and_object_move_invalidate_both(self):
        self.audit('init')
        baseline = self.out
        path = self.base / 'prd/edit.md'
        path.write_text('颜料箱领用。', encoding='utf8')
        self.audit('diff', baseline=baseline)
        self.assertEqual(self.get('changes')['objects'], ['exhibit', 'supply'])
        path.unlink()
        self.audit('diff', baseline=baseline)
        self.assertEqual(self.get('changes')['deleted'], ['requirements/edit.md'])

    def test_tampered_baseline_blocked(self):
        self.audit('init')
        (self.out / 'inventory.json').write_text('{}')
        self.assertEqual(self.audit('diff', baseline=self.out)['gate'], 'BLOCKED')

    def test_word_table_paragraph_and_bad_zip(self):
        buf = BytesIO()
        with ZipFile(buf, 'w') as z:
            z.writestr('word/document.xml', '<w:document xmlns:w="urn:word"><w:tbl><w:p><w:r>'
                       '<w:t>展品卡</w:t><w:t>编辑</w:t></w:r></w:p></w:tbl></w:document>')
        records, error = extract(Path('a.docx'), buf.getvalue(), 'prd', self.cfg)
        self.assertIsNone(error)
        self.assertEqual(records[0]['objects'], ['exhibit'])
        self.assertEqual(extract(Path('x.docx'), b'broken', 'prd', self.cfg)[1], 'decode_failed')

    def test_prd_ir_and_unsupported_documents(self):
        obj = dict(object='exhibit', action='import', location='sheet B row 7', quote='允许覆盖')
        (self.base / 'prd/more.jsonl').write_text(json.dumps(obj))
        (self.base / 'prd/screen.pdf').write_text('ignored?')
        self.audit()
        self.assertIn('CONFLICT', self.rows()[IMPORT]['codes'])
        self.assertIn('unsupported_format', [g['reason'] for g in self.get('gaps')])

    def test_no_eval_of_sql_comments_or_nontrivial_expressions(self):
        (self.base / 'bulk/import.sql').write_text(
            '-- UPDATE exhibit_cards SET amount=:amount;\n'
            'UPDATE exhibit_cards SET amount=:amount WHERE id=:id OR version=:version;')
        self.audit('verify')
        self.assertIn('COMPLEX_SQL', self.rows()['batch/import.sql#L2']['codes'])
        self.assertEqual(self.get('lock-report')['observations']['NOT_RUN'], 7)

    def test_multiline_mapper_and_delete(self):
        src = b'<update id="edit">\n UPDATE exhibit_cards SET version=version+1\n WHERE id=#{id} AND version=#{v}</update>'
        rows, _ = extract(Path('Mapper.xml'), src, 'back', self.cfg)
        self.assertEqual(rows[0]['actions'], ['edit'])
        self.assertTrue(rows[0]['signals']['guard'])
        rows, _ = extract(Path('edit.sql'), b'DELETE FROM exhibit_cards WHERE version=:v;', 'back', self.cfg)
        self.assertEqual(rows[0]['type'], 'delete')
        self.assertFalse(sql_signals('UPDATE a SET version=version+1 WHERE id=:id')['guard'])

    def test_atomic_delta_stays_separate(self):
        self.audit()
        codes = self.rows()['editor/consume.sql#L1']['codes']
        self.assertIn('OTHER_CONTROL', codes)
        self.assertNotIn('NO_GUARD', codes)
        self.assertFalse(sql_signals('UPDATE a SET n=n-:qty WHERE n>=:qty2')['delta'])

    def test_context_budget_and_agent_limits(self):
        self.cfg['context_chars'] = 1024
        (self.base / 'prd/more.txt').write_text('展品卡修改 abcdefghijklmnopqrstuvwxyz\n' * 100, encoding='utf8')
        self.audit()
        pack = next(p for p in self.get('packs') if p['input']['write'] == EDIT)
        self.assertLessEqual(pack['chars'], 1024)
        self.assertGreater(pack['omitted'], 0)
        notes = self.home / 'notes.json'
        record = {'id': pack['id'], 'refs': [EDIT], 'hypothesis': 'check trace'}
        write_json(notes, [record])
        self.assertEqual(self.audit(notes=notes)['gate'], 'DEGRADED')
        self.assertTrue(self.get('proposals')['proposals_only'])
        write_json(notes, [dict(record, refs=[IMPORT])])
        self.assertEqual(self.audit(notes=notes)['gate'], 'BLOCKED')
        write_json(notes, [dict(record, approved=True)])
        self.assertEqual(self.audit(notes=notes)['gate'], 'BLOCKED')

    def test_cache_matches_fresh_parse(self):
        self.audit(workers=1)
        before = self.get('facts')
        self.audit(workers=4)
        self.assertEqual(self.get('facts'), before)
        self.assertEqual(self.get('indexing')['cache_hits'], self.get('indexing')['files'])

    def test_source_boundary_and_symlink(self):
        self.cfg['sources']['editor']['path'] = '../demo/editor'
        self.assertEqual(self.audit()['gate'], 'BLOCKED')
        self.cfg['sources']['editor']['path'] = 'editor'
        (self.base / 'editor/ref').symlink_to(self.base / 'audit.json')
        self.assertEqual(self.audit()['gate'], 'BLOCKED')

    def test_private_opt_in(self):
        self.cfg['data_origin'] = 'local'
        self.assertEqual(self.audit()['gate'], 'BLOCKED')
        result = self.audit(local=True)
        self.assertEqual(result['execution_mode'], 'offline_local')
        self.assertEqual(result['gate'], 'DEGRADED')

    def test_pinned_example_review_and_observations(self):
        self.audit('verify', notes=DEMO / 'notes.json', observations=DEMO / 'false-success.json')
        self.assertEqual(self.get('lock-report')['observations'], {'FALSE_SUCCESS': 1, 'NOT_RUN': 7})
        self.assertEqual(len(self.get('proposals')['unreviewed']), 3)

    def test_public_cli_and_manifest(self):
        cache = str(self.cache)
        for mode, code in [('init', 0), ('scan', 0), ('diff', 0), ('verify', 2)]:
            out = self.home / mode
            cmd = [sys.executable, '-m', 'arl', 'locks', mode, str(self.base / 'audit.json'),
                   '--out', str(out), '--cache', cache]
            if mode == 'diff':
                cmd += ['--baseline', str(self.home / 'init')]
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, code, proc.stderr)
            self.assertIn('inventory.json', load_json(out / 'manifest.json')['files'])
            if mode == 'verify':
                self.assertIn('trials.json', load_json(out / 'manifest.json')['files'])
