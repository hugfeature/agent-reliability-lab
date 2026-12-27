"""Derive all counts from the inventory and sealed evidence, never a self-report."""

from collections import defaultdict
from pathlib import Path

from ..contracts import InputError, require
from .ledger import load, matches, picture, readback_ok, route, scope_fingerprint, string


def review(control, raw, run_id, receipt_sha256=None, scope_sha256=None):
    raw = Path(raw)
    plan, rows = load(Path(control), raw, run_id, receipt_sha256)
    fingerprint = scope_fingerprint(plan)
    require(scope_sha256 is None or scope_sha256 == fingerprint,
            'evidence scope differs from the prior registration')
    pages, origin = plan['pages'], plan['origin']
    visits = defaultdict(list)
    active, unassigned, gaps = {}, [], []
    for e in rows:
        key = e['tab'], e['visit']
        if e['kind'] == 'nav':
            require(key not in visits, '访问标识重复使用')
            active[e['tab']] = key
        if key not in visits and e['kind'] != 'nav':
            raise InputError('有事件缺少同标签页的导航起点')
        late_allowed = e['kind'] in ('response','error') or (e['kind']=='observe' and e.get('via') in ('db','query'))
        if key != active[e['tab']] and not late_allowed:
            gaps.append([e['seq'], '标签页已切换，拒绝旧页面事件'])
            continue
        visits[key].append(e)

    def identify(url):
        path = route(url, origin)
        return [p for p in pages if matches(p['route'], path)]

    results = {p['id']:dict(id=p['id'], name=p['name'], source=p['source'],
                            visited=False, operated=False, checks=[], attempts=[],
                            operations={o['action_key']: {
                                'requests': [], 'checks': [], 'observations': [],
                                'source': o['source'],
                                'unknown_reason': o.get('check', {}).get('unknown_reason')}
                                        for o in p.get('operations', [])}) for p in pages}
    # A screenshot shared across different target pages warrants investigation.
    owners = defaultdict(set)
    for events in visits.values():
        candidates = identify(events[0]['target'])
        for v in events:
            if v['kind'] == 'view' and string(v.get('shot')):
                owners[v['shot']].update(p['id'] for p in candidates)

    for (tab, visit), events in visits.items():
        nav = events[0]
        candidates = identify(nav['target'])
        ref = dict(tab=tab, visit=visit, nav=nav['seq'], end=events[-1]['seq'],
                   events=[v['seq'] for v in events])
        views = [e for e in events if e['kind']=='view']
        if len(candidates) != 1:
            unassigned.append(dict(ref, reason='路由歧义' if candidates else '非清单目标或来源不符'))
            for p in candidates:
                results[p['id']]['attempts'].append(dict(ref, reason='路由歧义', state='证据不足'))
            continue
        p = candidates[0]
        item = results[p['id']]
        item['attempts'].append(ref)
        ref.update(state='证据不足', reason='缺少唯一就绪快照')
        if len(views) != 1:
            continue
        view = views[0]
        ref.update(view=view['seq'], shot=view.get('shot'))
        ref['errors'] = [v['seq'] for v in events if v['kind']=='error']
        blocking = [v for v in events if v['kind']=='error' and v['seq'] < view['seq']
                    and v.get('blocking') is not False]
        if blocking:
            ref.update(state='加载失败', reason='加载时出现阻断异常')
            continue
        if view.get('load') in ('timeout','forbidden','error','login','blank','not_found'):
            ref.update(state='加载失败', reason=view['load'])
            continue
        if (view.get('load') != 'ready' or identify(view.get('url')) != [p]
                or route(nav['target'], origin) != route(view['url'], origin)):
            ref['reason']='最终地址或加载状态不符'
            continue
        if view.get('blockers') != []:
            ref['reason']='存在遮挡、错误页或未检查阻断条件'
            continue
        visible = view.get('visible')
        if not isinstance(visible,list) or [x for x in pages if x['anchor'] in visible] != [p]:
            ref['reason']='未唯一命中当前页可见的业务元素'
            continue
        if not picture(raw, view.get('shot')) or len(owners[view['shot']]) != 1:
            ref['reason']='截图缺失、摘要不符或跨页复用'
            continue
        ref.update(state='已访问',reason='路由、加载、业务元素、截图一致')
        item['visited'] = True
        _operations(events, view, p, origin, item, ref, gaps, raw)

    return dict(_summary(results, plan, run_id, unassigned, gaps), scope_sha256=fingerprint)


def _same_object(pattern, path, object_ref):
    # Only :id denotes the record being checked. Other parameters can express parent scope.
    return all(value == object_ref for part, value in zip(pattern.split('/'), path.split('/'))
               if part == ':id')


def _operations(events, view, p, origin, item, ref, gaps, raw):
    actions, requests, responses, used = {}, {}, {}, set()
    for e in events:
        if e['seq'] <= view['seq']:
            continue
        kind = e['kind']
        if kind=='error' and e.get('blocking') is not False:
            gaps.append([e['seq'], '就绪后出现阻断异常，此次访问后续动作不计入'])
            break
        if kind=='action':
            actions[e['seq']] = e
        elif kind=='request':
            if e.get('action_seq') is None:  # preload, polling etc.
                continue
            a = actions.get(e['action_seq'])
            endpoint = route(e.get('url'), origin)
            ops = [o for o in p.get('operations', []) if a and o['selector'] == a.get('selector')
                   and o['event'] == a.get('event') and o['method'] == e.get('method')
                   and o['action_key'] == e.get('action_key') and matches(o['endpoint'], endpoint)]
            if len(ops) != 1 or e.get('link') != 'observed':
                gaps.append([e['seq'], '请求与业务动作没有唯一可靠关联'])
                continue
            obj = e.get('object_ref')
            if (not _same_object(ops[0]['endpoint'], endpoint, obj)
                    or not _same_object(p['route'], route(view['url'], origin), obj)):
                gaps.append([e['seq'], '页面、请求与回查对象无法关联'])
                continue
            item['operated'] = True
            item['operations'][ops[0]['action_key']]['requests'].append(e['seq'])
            requests[e['seq']] = (e, ops[0])
            if ref['state']=='已访问':
                ref.update(state='已操作', reason='已关联页面动作和实际业务请求')
        elif kind=='response' and e.get('request_seq') in requests:
            q = e['request_seq']
            require(q not in responses, '请求有多个终态响应')
            responses[q] = e
        elif kind=='observe':
            q = e.get('request_seq')
            if q not in responses:
                gaps.append([e['seq'], '回查缺少同一次操作的请求及响应'])
                continue
            req, op = requests[q]
            rule = op.get('check')
            if not (rule and rule['object_ref']==req.get('object_ref')==e.get('object_ref')
                    and rule['field']==e.get('field') and rule['via']==e.get('via')
                    and e.get('fresh') is True and readback_ok(raw, e)
                    and type(e.get('value')) in (str, int, bool)
                    and (rule['expected'] is None or type(e['value']) is type(rule['expected']))
                    and type(responses[q].get('status')) is int and 200 <= responses[q]['status'] < 300):
                gaps.append([e['seq'], '回查规则、对象、时效或响应不满足要求'])
                continue
            used.add(q)
            operation = item['operations'][op['action_key']]
            operation['observations'].append(dict(seq=e['seq'], request=q, value=e['value'],
                                                   evidence_ref=e['evidence_ref']))
            if rule['expected'] is None:
                continue
            operation['checks'].append(e['seq'])
            item['checks'].append(dict(action=req['action_seq'],request=q,response=responses[q]['seq'],
                                       observation=e['seq'],field=rule['field'],source=rule['source'],
                                       expected=rule['expected'], actual=e['value'], object_ref=e['object_ref'],
                                       evidence_ref=e['evidence_ref'],match=e['value']==rule['expected']))
            ref.update(state='结果已验证',reason='已按事前规则比对，匹配与差异另列')
    ref['pending_actions'] = sorted(set(actions) - {x[0]['action_seq'] for x in requests.values()})
    ref['pending_requests'] = sorted(set(requests) - used)


def _summary(results, plan, run_id, unassigned, gaps):
    pages = plan['pages']
    for item in results.values():
        item['state'] = next((s for s in ('结果已验证','已操作','已访问','证据不足','加载失败')
                              if any(a['state']==s for a in item['attempts'])), '未访问')
        item['verified'] = bool(item['checks'])
        item['mismatch'] = any(not c['match'] for c in item['checks'])

    def ids(flag):
        return [k for k, v in results.items() if v[flag]]

    seen = ids('visited')
    missing = [k for k in results if k not in seen]
    failures = [k for k, v in results.items() if any(
        a['state']=='加载失败' or a.get('errors') for a in v['attempts'])]
    unresolved = [k for k, v in results.items() if any(
        a['state']=='证据不足' or a.get('pending_actions') or a.get('pending_requests') for a in v['attempts'])]
    rules = [(key + '/' + op, evidence) for key, page in results.items()
             for op, evidence in page['operations'].items()]
    depth = dict(planned=len(rules), operated=sum(bool(x['requests']) for _, x in rules),
                 checked=sum(bool(x['checks']) for _, x in rules),
                 unexecuted=[key for key, x in rules if not x['requests']],
                 unknown_expectations=[key for key, x in rules if x['unknown_reason']],
                 unchecked=[key for key, x in rules if not x['checks']])
    return dict(operation_coverage=depth, mode=plan['mode'], run_id=run_id,
                env=plan['env'], build=plan['build'], role=plan['role'],
                denominator=len(pages), visited=len(seen), coverage_pct=100*len(seen)/len(pages),
                operated=len(ids('operated')), verified=len(ids('verified')), mismatches=ids('mismatch'),
                business_completion='本阶段不判定', missing=missing, unassigned=unassigned,
                gaps=gaps, pages_with_errors=failures, pages_with_gaps=unresolved, pages=list(results.values()))
