"""Recompute a candidate and a separate rerun. No previous verdict is trusted."""
from pathlib import Path

from ..contracts import Finding, InputError, require
from ..report import plain
from .audit import review

LABEL = {
    'REPRODUCED': '再次观察到同一差异',
    'NOT_REPRODUCED': '本次未复现',
    'DIFFERENT_RESULT': '观察到另一差异',
    'INCOMPARABLE': '范围或环境不可比',
    'INSUFFICIENT_EVIDENCE': '复测证据不足',
    'NO_BASELINE_MISMATCH': '首轮缺少已证实差异',
}


def checks(report):
    for page in report['pages']:
        for key, op in page['operations'].items():
            for row in page['checks']:
                if row['observation'] in op['checks']:
                    yield (page['id'], key, row['object_ref'], row['field'], row['source']), row


def classify(first, second):
    require(first['run_id'] != second['run_id'], 'a copy of the same run cannot establish reproduction')
    changed = [k for k in ('mode', 'env', 'role', 'build', 'scope_sha256') if first[k] != second[k]]
    repeated = list(checks(second))
    rows = []
    for key, initial in checks(first):
        if initial['match']:
            continue
        page, action, obj, field, source = key
        candidates = [] if changed else [c for identity, c in repeated if identity == key]
        # A later success never erases a matching failure. Distinct failures remain visible.
        if changed:
            status = 'INCOMPARABLE'
        elif any(not c['match'] and c['actual'] == initial['actual'] for c in candidates):
            status = 'REPRODUCED'
        elif any(not c['match'] for c in candidates):
            status = 'DIFFERENT_RESULT'
        elif (not candidates or page in second['pages_with_errors'] or page in second['pages_with_gaps']
              or second['gaps'] or second['unassigned']):
            status = 'INSUFFICIENT_EVIDENCE'
        else:
            status = 'NOT_REPRODUCED'
        rows.append(dict(page=page, action=action, object_ref=obj, field=field, source=source,
                         expected=initial['expected'], first=initial['actual'],
                         first_event=initial['observation'], status=status,
                         observations=[dict(event=c['observation'], actual=c['actual'], match=c['match'])
                                       for c in candidates]))
    return dict(first_run=first['run_id'], second_run=second['run_id'], changed=changed, differences=rows,
                statuses=sorted({r['status'] for r in rows}) or ['NO_BASELINE_MISMATCH'],
                human_decision=None, isolation_verified=False, business_complete=None)


def compare(first, second, out, policy):
    from ..runtime import run

    def inspect(spec):
        bundle, rid, scope, receipt = spec
        root = Path(bundle).resolve()
        require(not Path(out).resolve().is_relative_to(root), 'review must be outside original evidence')
        require(scope and receipt and rid, 'independently retained identifiers and digests required')
        try:
            return review(root/'control', root/'raw', rid, receipt, scope)
        except (OSError, UnicodeError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
            raise InputError('unreadable reproduction evidence') from None

    def assess(state):
        original = inspect(first)
        rerun = inspect(second)
        report = classify(original, rerun)
        state.artifacts['reproduction'] = report
        lines = ['# AITest 差异复核', '',
                 f"首轮 {plain(report['first_run'])}，复测 {plain(report['second_run'])}。",
                 '事件行号分别对应两次采集的 raw/events.jsonl。未复现仍需人工判定。', '',
                 '| 页面与操作 | 首次事件 | 复测事件 | 结论 |', '| --- | --- | --- | --- |']
        for item in report['differences']:
            seq = ', '.join(str(o['event']) for o in item['observations']) or '—'
            lines.append(f"| {plain(item['page'])} / {plain(item['action'])} | {item['first_event']} "
                         f"| {seq} | {LABEL[item['status']]} |")
        if report['changed']:
            lines += ['', '变化字段 ' + plain(', '.join(report['changed']))]
        if not report['differences']:
            lines += ['', LABEL['NO_BASELINE_MISMATCH']]
        state.documents['reproduction.md'] = '\n'.join(lines) + '\n'
        for code in report['statuses']:
            state.findings.append(Finding('UI_' + code, LABEL[code],
                                          code in {'REPRODUCED', 'DIFFERENT_RESULT'}))
        if rerun['mismatches']:
            state.findings.append(Finding('UI_RERUN_MISMATCH', '复测存在差异，保留全部复测记录', True))
        state.artifacts['rerun-coverage'] = rerun
        state.artifacts['original-coverage'] = original

    task = dict(schema_version='1', data_origin='synthetic', domain='ui', task_id='ui-reproduction')
    return run(task, out, policy, stages=[('Compare separate captures', assess)])
