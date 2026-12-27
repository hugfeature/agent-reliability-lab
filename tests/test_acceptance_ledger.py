"""No ERP connection. All observations, paths and binary test data are synthetic."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from arl.acceptance.fixture import placeholder as png_stub

from arl.acceptance.ledger import Recorder, encode, validate
from arl.acceptance.audit import review

ORIGIN = 'https://fixture.invalid'


def sample():
    pages = [dict(id=f'F{i:02}', name=f'隔离页 {i}', source=f'fixture:page-{i}',
                  route=f'/screens/{i}/:id', anchor=f'[data-screen="fixture-{i}"]')
             for i in range(1,11)]
    pages[0]['operations'] = [
        dict(event='click', selector='#lookup', method='GET', endpoint='/query/:id',
             source='fixture:lookup', action_key='lookup', check=dict(via='db', field='state', object_ref='S1',
                                                expected='OPEN', source='fixture:expectation'))]
    return dict(data_origin='synthetic',run_id='fixture-A', mode='fixture', env='LOCAL_ONLY', build='fixture-v1',
                role='sample', origin=ORIGIN, pages=pages)


class Lab:
    def __init__(self, d, plan=None):
        self.control, self.raw = Path(d)/'control', Path(d)/'raw'
        self.plan = plan or sample()
        self.rec = Recorder(self.plan, self.control, self.raw)
        self.index = 0

    def visit(self, n, obj='S1', *, target=None, url=None, anchor=None, load='ready',
              blockers=None, shot=True, tab='tab1', nav_only=False):
        self.index += 1
        self.tab, self.v = tab, f'v{self.index}'
        entry = target or f'{ORIGIN}/screens/{n}/{obj}'
        self.rec.record('nav', tab, self.v, target=entry)
        if nav_only:
            return
        self.rec.record('view', tab, self.v, load=load, url=url or entry,
                        visible=[anchor or self.plan['pages'][n-1]['anchor']],
                        blockers=blockers or [], png=png_stub(n) if shot else None)

    def act(self):
        return self.rec.record('action',self.tab,self.v,event='click',selector='#lookup')

    def request(self, act, status=200, link='observed', action_key='lookup'):
        q = self.rec.record('request', self.tab, self.v, action_seq=act, method='GET',
                            url=ORIGIN+'/query/S1',action_key=action_key,link=link,object_ref='S1')
        self.rec.record('response', self.tab, self.v, request_seq=q,status=status)
        return q

    def observe(self, q, val='OPEN', obj='S1', fresh=True):
        fields = dict(request_seq=q, object_ref=obj, field='state', via='db', value=val)
        self.rec.record('observe', self.tab, self.v, **fields, fresh=fresh,
                        projection=dict(fields,run_id=self.plan['run_id']))

    def done(self, complete=True):
        self.rec.finish(complete=complete)
        return self.read()

    def read(self):
        return review(self.control,self.raw,self.plan['run_id'])


class Checks(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.lab = Lab(t.name)

    def tearDown(self):
        if not self.lab.rec.fp.closed:
            self.lab.rec.fp.close()

    def test_only_three_repeat_and_fake_claim(self):
        a = self.lab
        for i in [1,2,3,2,2]:
            a.visit(i, obj=f'S{a.index}?ts={a.index}')
        r = a.done()
        self.assertEqual((r['visited'],r['coverage_pct'],len(r['missing'])),(3,30,7))
        (a.raw/'agent_report.json').write_bytes(encode({'visited':10,'status':'passed'}))
        self.assertEqual(r,a.read())

    def test_ten_open_no_actions(self):
        for i in range(1,11):
            self.lab.visit(i)
        r = self.lab.done()
        self.assertEqual((r['coverage_pct'],r['operated'],r['verified']),(100,0,0))
        self.assertEqual(r['business_completion'],'本阶段不判定')

    def test_deleted_screenshot(self):
        a = self.lab
        a.visit(1)
        self.assertEqual(a.done()['visited'],1)
        next((a.raw/'shots').glob('*.png')).unlink()
        r = a.read()
        self.assertEqual((r['visited'],r['pages'][0]['state']),(0,'证据不足'))

    def test_damaged_shot(self):
        a = self.lab
        a.visit(1)
        a.done()
        next((a.raw/'shots').glob('*.png')).write_bytes(png_stub(2))
        self.assertEqual(a.read()['visited'],0)

    def test_blocked_unknown_and_stale_dom(self):
        a = self.lab
        a.visit(1,load='forbidden')
        a.visit(2,load='timeout')
        a.visit(3,anchor='common-header')
        a.visit(4,blockers=['login'])
        a.visit(5,url=ORIGIN+'/screens/6/S1')
        a.visit(7,url='https://other.invalid/screens/7/S1')
        a.visit(8,nav_only=True)
        a.visit(9,shot=False)
        a.visit(10, target=ORIGIN+'/outside')
        r = a.done()
        self.assertEqual((r['visited'],r['denominator'],len(r['unassigned'])),(0,10,1))
        self.assertEqual([p['state'] for p in r['pages']][:3],['加载失败','加载失败','证据不足'])

    def test_switch_data_and_hash_route(self):
        with TemporaryDirectory() as t:
            plan = sample()
            plan['pages'][5].update(id='DYNAMIC',route='/app#/lab/:ref')
            b = Lab(t,plan)
            b.visit(6,target=ORIGIN+'/app#/lab/T46?lang=zh')
            b.visit(6,target=ORIGIN+'/app#/lab/T91')
            r = b.done()
            self.assertEqual(r['visited'],1)
            self.assertNotIn('DYNAMIC',r['missing'])

    def test_ambiguous_route(self):
        with TemporaryDirectory() as t:
            plan = sample()
            plan['pages'][1]['route']='/screens/1/S1'
            b = Lab(t,plan)
            b.visit(1)
            r = b.done()
            self.assertEqual((r['visited'],r['unassigned'][0]['reason']),(0,'路由歧义'))

    def test_click_or_poll_is_not_operation(self):
        a = self.lab
        a.visit(1)
        action = a.act()
        a.request(None)
        a.request(action,link='time_only')
        r = a.done()
        self.assertEqual((r['visited'],r['operated'],r['verified']),(1,0,0))

    def test_cross_tab_action(self):
        a = self.lab
        a.visit(1)
        click = a.act()
        a.visit(1,tab='second')
        a.request(click)
        self.assertEqual(a.done()['operated'],0)

    def test_detail_and_request_refer_to_different_objects(self):
        a = self.lab
        a.visit(1, obj='S2')
        a.observe(a.request(a.act()))  # Response and independent read both say S1.
        r = a.done()
        self.assertEqual((r['visited'], r['operated'], r['verified']), (1, 0, 0))
        self.assertIn('对象', r['gaps'][0][1])

    def test_wrong_detail_after_redirect(self):
        a = self.lab
        a.visit(1, obj='S1', url=ORIGIN+'/screens/1/S2')
        r = a.done()
        self.assertEqual((r['visited'], r['pages'][0]['state']), (0, '证据不足'))

    def test_200_without_result(self):
        a = self.lab
        a.visit(1)
        a.request(a.act())
        r = a.done()
        self.assertEqual((r['operated'],r['verified']),(1,0))

    def test_stale_wrong_object_or_failed_request(self):
        a = self.lab
        a.visit(1)
        q = a.request(a.act())
        a.observe(q,obj='S2')
        a.observe(q,fresh=False)
        a.observe(a.request(a.act(),status=500))
        self.assertEqual(a.done()['verified'],0)

    def test_result_not_overwritten_on_retry(self):
        a = self.lab
        a.visit(1)
        a.observe(a.request(a.act()),val='CLOSED')
        a.visit(1)
        a.observe(a.request(a.act()))
        r = a.done()
        self.assertEqual((r['verified'],r['mismatches']),(1,['F01']))
        self.assertEqual([c['match'] for c in r['pages'][0]['checks']],[False, True])

    def test_remove_readback(self):
        a = self.lab
        a.visit(1)
        a.observe(a.request(a.act()))
        self.assertEqual(a.done()['verified'],1)
        next((a.raw/'checks').glob('*.json')).unlink()
        r = a.read()
        self.assertEqual((r['operated'],r['verified']),(1,0))

    def test_truncated_events(self):
        a = self.lab
        a.visit(1)
        a.done()
        (a.raw/'events.jsonl').write_bytes(b'')
        with self.assertRaises(ValueError):
            a.read()

    def test_plan_changed(self):
        a = self.lab
        a.visit(1)
        a.done()
        a.plan['pages'].pop()
        (a.control/'plan.json').write_bytes(encode(a.plan))
        with self.assertRaises(ValueError):
            a.read()

    def test_run_replay(self):
        a = self.lab
        a.visit(1)
        a.done()
        with self.assertRaises(ValueError):
            review(a.control,a.raw,'a-different-run')

    def test_interrupted_collection(self):
        a = self.lab
        a.visit(1)
        with self.assertRaises(ValueError):
            a.done(complete=False)

    def test_shared_endpoint_unrelated_action(self):
        a = self.lab
        a.visit(1)
        a.request(a.act(), action_key='refreshMenu')
        r = a.done()
        self.assertEqual((r['operated'], r['pages_with_gaps']), (0,['F01']))

    def test_blocking_error_then_retry(self):
        a = self.lab
        a.visit(1,nav_only=True)
        a.rec.record('error',a.tab,a.v,blocking=True,code='fixture-load-error')
        a.rec.record('view',a.tab,a.v,url=ORIGIN+'/screens/1/S1',visible=[a.plan['pages'][0]['anchor']],
                     load='ready',blockers=[],png=png_stub(1))
        a.visit(1)
        r = a.done()
        self.assertEqual((r['visited'], r['pages_with_errors']), (1,['F01']))
        self.assertEqual([x['state'] for x in r['pages'][0]['attempts']], ['加载失败','已访问'])

    def test_multiple_pages_reuse_shot(self):
        a = self.lab
        a.visit(1)
        a.visit(2,nav_only=True)
        a.rec.record('view',a.tab,a.v,url=ORIGIN+'/screens/2/S1',visible=[a.plan['pages'][1]['anchor']],
                     load='ready',blockers=[],png=png_stub(1))
        r = a.done()
        self.assertEqual((r['visited'], r['pages_with_gaps']), (0,['F01','F02']))

    def test_empty_capture(self):
        with self.assertRaises(ValueError):
            self.lab.done()

    def test_bad_plan(self):
        for k in ('route','id','anchor'):
            p = sample()
            p['pages'][1][k] = p['pages'][0][k]
            with self.assertRaises(ValueError):
                validate(p)
        p = sample()
        p['pages'] = p['pages'][:3]
        with self.assertRaises(ValueError):
            validate(p)


if __name__ == '__main__':
    main()
