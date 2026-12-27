"""Join facts by object, keep policy, source hints and executable evidence separate."""

from collections import defaultdict
from itertools import product
import json

from ..contracts import require
from .index import digest
from .guidance import investigation

REASONS = {
    'NO_GUARD': '写入条件未识别原始版本，核对是否会静默覆盖',
    'NO_BUMP': '未识别版本推进，检查触发器或其他写入后版本是否失效',
    'COMPLEX_SQL': '动态或复合条件，需核对最终执行语句',
    'OTHER_CONTROL': '发现状态条件或带下限的扣减，需核对保护范围',
    'UNRESOLVED': '无法唯一定位业务对象、动作或底层写入',
    'GUARD_HINT': '发现版本条件及必要的推进线索，仍需验证传参和冲突处理',
    'POLICY_GAP': '没有已确认的并发策略，默认建议仅用于调查',
    'CONFLICT': '来源存在冲突，需业务和技术负责人裁决',
    'WEB_GAP': '未关联到明确的前端版本传递线索，确认是否为非页面入口',
    'PRD_GAP': '未能关联需求原文',
    'REPLACE_TOKEN': '疑似在提交时使用最新版本替换原始版本',
    'TOKEN_RELOAD': '附近存在用当前记录替换旧版本的赋值，需追踪原始版本来源',
    'EMPTY_CATCH': '附近疑似忽略乐观锁异常，检查事务回滚及响应',
    'RETRY_HINT': '附近有重试逻辑，检查是否重新确认原始意图',
    'UNCHECKED_RETURN': '更新调用未直接使用返回值，核对拦截器及异常契约',
    'SOURCE_GAP': '策略引用已不在关联原文中，暂缓使用这条策略',
    'REVIEW_POLICY': '需按已声明的其他并发策略核对',
}


def match_scope(fact, cfg, filters):
    meta = cfg['sources'][fact['source'].split('/')[0]]
    return all(not filters.get(k) or filters[k] == meta[k] for k in ('module', 'service'))


def select(cfg, facts, filters, diff, issues):
    refs = {f['ref']: f for f in facts}
    writes = [r for r in facts if r['kind'] == 'back']
    for key, b in cfg.get('bindings', {}).items():
        require(key in refs and refs[key]['kind'] == 'back', 'stale backend binding')
        w = refs[key]
        require(not w['objects'] or b['object'] in w['objects'], 'binding conflicts with table')
        w.update(objects=[b['object']], actions=[b['action']], binding='manual')
        for kind in ('web', 'prd'):
            for link in b.get(kind, []):
                require(link in refs and refs[link]['kind'] == kind, 'missing bound evidence')
                require(not refs[link]['objects'] or b['object'] in refs[link]['objects'],
                        'bound evidence object mismatch')
                if b['object'] not in refs[link]['objects']:
                    refs[link]['objects'].append(b['object'])
    for fact in facts:
        if len(fact['objects']) != 1:
            issues.append({'source': fact['ref'], 'reason': 'unresolved_object'})
    discovered = {w['ref'] for w in writes}
    independent = set(cfg.get('expected_writes', []))
    missing = sorted(independent - discovered)
    extra = sorted(discovered - independent) if independent else []
    inventory = {'discovered': len(writes), 'expected': len(independent) or None,
                 'missing': missing, 'extra': extra,
                 'recall': len(discovered & independent) / len(independent) if independent else None}
    if not writes:
        issues.append({'source': 'backend', 'reason': 'no_write_found'})
    if diff and diff['deleted']:
        issues.extend({'source': s, 'reason': 'deleted_review'} for s in diff['deleted'])
    if filters.get('object'):
        require(filters['object'] in cfg['objects'], 'unknown object')
    prd = filters.get('prd')
    prd_objects = {o for r in facts if r['kind'] == 'prd' and r['source'] == prd for o in r['objects']}
    focus = set()
    for w in writes:
        if not match_scope(w, cfg, filters):
            continue
        if filters.get('object') and filters['object'] not in w['objects']:
            continue
        if prd and not prd_objects.intersection(w['objects']):
            continue
        if diff and not diff['global'] and not set(w['objects']).intersection(diff['objects']):
            continue
        focus.add(w['ref'])
    if not focus and (not diff or diff['paths'] or diff['global']):
        issues.append({'source': 'scope', 'reason': 'no_selected_write'})
    scope = {o for w in writes if w['ref'] in focus for o in w['objects']}
    selected = [w for w in writes if w['ref'] in focus or scope.intersection(w['objects'])]
    inventory.update(focus=len(focus), with_peers=len(selected))
    return selected, focus, inventory


def resolve(cfg, obj, action, fragments):
    policies = sorted([p for p in cfg.get('policies', []) if (p['object'], p['action']) == (obj, action)],
                      key=lambda p: p['tier'])
    # A local file reference must still be present on this object's linked fragments.
    local_prds = {key for key, info in cfg['sources'].items() if info['kind'] == 'prd'}
    linked = {f['ref'] for f in fragments}
    if any(p['ref'].split('/')[0] in local_prds and p['ref'] not in linked for p in policies):
        return 'missing_source', policies
    signals = {p['expect'] for p in policies}
    # Text is untrusted, even when a literal looks like a rule.
    signals.update(f['expect'] for f in fragments if f['expect'] in {'reject', 'allow', 'conflicting'})
    if len(signals) > 1 or 'conflicting' in signals:
        return 'conflict', policies
    if policies:
        return policies[0]['expect'], policies
    return 'unconfirmed', [{'tier': 'P3', 'expect': 'investigate', 'ref': 'lost-update-default'}]


def classify(w):
    if w['type'] not in ('update', 'delete') or len(w['objects']) != 1:
        return ['UNRESOLVED']
    s = w['signals']
    if s['complex'] or w['truncated']:
        return ['COMPLEX_SQL']
    if not s['guard'] and (s['state'] or s['delta']):
        return ['OTHER_CONTROL']
    codes = [] if s['guard'] else ['NO_GUARD']
    if w['type'] == 'update' and not s['bump']:
        codes.append('NO_BUMP')
    return codes or ['GUARD_HINT']


def analyze(cfg, facts, writes, focus, snapshot):
    by_key, refs = defaultdict(list), {f['ref']: f for f in facts}
    for r in facts:
        if r['kind'] != 'back' and len(r['objects']) == 1:
            for action in r['actions'] or [None]:
                by_key[r['objects'][0], action, r['kind']].append(r)
    result, packs = [], []
    for w in writes:
        ref = w['ref']
        obj = w['objects'][0] if len(w['objects']) == 1 else None
        act = w['actions'][0] if len(w['actions']) == 1 else None
        links = cfg.get('bindings', {}).get(ref, {})

        def related(kind):
            if kind in links:
                return [refs[x] for x in links[kind]]
            return by_key[obj, act, kind] + (by_key[obj, None, kind] if act else [])

        prd, web = related('prd'), related('web')
        expectation, policies = resolve(cfg, obj, act, prd)
        codes = classify(w)
        codes.extend(sorted({c['signal'] for c in w.get('caller_hints', [])
                             if c['signal'] != 'ROW_COUNT_HINT'}))
        if act is None and 'UNRESOLVED' not in codes:
            codes.append('UNRESOLVED')
        if expectation != 'reject':
            codes.append({'unconfirmed': 'POLICY_GAP', 'conflict': 'CONFLICT',
                          'missing_source': 'SOURCE_GAP'}.get(expectation, 'REVIEW_POLICY'))
        if not prd:
            codes.append('PRD_GAP')
        if not any(r['token_hint'] and r['request_hint'] for r in web):
            codes.append('WEB_GAP')
        if any('latest.version' in r['excerpt'].lower() for r in web):
            codes.append('REPLACE_TOKEN')
        meta = cfg['sources'][w['source'].split('/')[0]]
        row = {'write': ref, 'object': obj, 'action': act, 'module': meta['module'], 'service': meta['service'],
               'default_questions': investigation(w, cfg, act),
               'focus': ref in focus, 'codes': codes, 'expect': expectation, 'policies': policies,
               'prd_count': len(prd), 'web_count': len(web), 'runtime_verified': False}
        result.append(row)
        ordered = sorted(prd, key=lambda r: r['expect'] == 'unspecified')
        packs.append(pack(w, row, web, ordered, cfg.get('context_chars', 3200), snapshot))
    return result, packs


def pack(w, row, web, prd, limit, snapshot):
    """Bound the serialized model input, including its identifiers. Full facts stay local."""
    doc = {'write': row['write'], 'object': row['object'], 'action': row['action'],
           'codes': row['codes'], 'expect': row['expect'], 'questions': row['default_questions'], 'evidence': []}

    def size():
        return len(json.dumps(doc, ensure_ascii=False, separators=(',', ':')))

    require(size() <= limit, 'context header exceeds budget')
    leads = [dict(ref=w['source'] + '#L' + str(c['line']), excerpt=c['excerpt'])
             for c in w.get('caller_hints', []) if c['line'] != w['line']]
    ordered = [w] + leads + web[:2] + prd + web[2:]
    for r in ordered:
        doc['evidence'].append({'ref': r['ref'], 'text': r.get('sql', r.get('excerpt', ''))[:500]})
        if size() > limit:
            doc['evidence'].pop()
            break
    return {'id': digest([snapshot, doc]), 'chars': size(), 'input': doc, 'omitted': len(ordered) - len(doc['evidence'])}


def import_notes(packs, notes):
    allowed = {p['id']: {e['ref'] for e in p['input']['evidence']} for p in packs}
    require(isinstance(notes, list), 'review must be a list')
    used = set()
    for n in notes:
        require(isinstance(n, dict) and set(n) == {'id', 'refs', 'hypothesis'} and
                isinstance(n['id'], str) and n['id'] in allowed and n['id'] not in used
                and isinstance(n['refs'], list) and n['refs'] and all(
                    isinstance(x, str) and x in allowed[n['id']] for x in n['refs'])
                and isinstance(n['hypothesis'], str) and 0 < len(n['hypothesis'].strip()) <= 1200,
                'unknown, repeated or ungrounded review')
        used.add(n['id'])
    return {'proposals_only': True, 'items': notes, 'unreviewed': sorted(allowed.keys() - used)}


def pairs(rows, limit, offset=0):
    groups = defaultdict(list)
    for row in rows:
        if row['object']:
            groups[row['object']].append(row)
    total = sum(len(g)**2 - sum(not w['focus'] for w in g)**2 for g in groups.values())
    require(0 <= offset < max(1, total), 'pair offset outside plan')
    plan, skip = [], offset
    for obj, group in groups.items():
        focused = [w for w in group if w['focus']]
        peers = [w for w in group if not w['focus']]
        for left, right in ((focused, group), (peers, focused)):
            if skip >= len(left) * len(right):
                skip -= len(left) * len(right)
                continue
            # Skip complete rows before starting this page.
            start, skip = divmod(skip, len(right))
            for a, b in product(left[start:], right):
                if skip:
                    skip -= 1
                    continue
                if len(plan) == limit:
                    return plan, total - len(plan)
                plan.append({'object': obj, 'first': a['write'], 'stale': b['write'],
                             'expect': b['expect'], 'cross_service': a['service'] != b['service']})
    return plan, 0
