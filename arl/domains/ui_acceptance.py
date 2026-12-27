"""UI acceptance is a domain pipeline inside the shared Harness."""

from pathlib import Path

from ..acceptance.audit import review
from ..acceptance.capture import capture
from ..acceptance.inventory import freeze
from ..acceptance.ledger import bounded, digest, scope_fingerprint
from ..contracts import Finding, InputError, require
from ..report import plain


def names(items):
    return '、'.join(plain(x) for x in items) or '无'


def summarize(report):
    mode = '合成事件，图片为占位字节' if report['mode'] == 'fixture' else 'Chromium，页面及服务均为离线模拟'
    ops = report['operation_coverage']
    lines = [
        '# AITest 独立验收', '', mode, '',
        f"采集轮次 {plain(report['run_id'])}", '',
        f"访问 **{report['visited']}/{report['denominator']}（{report['coverage_pct']:g}%）**，"
        f"操作 **{report['operated']}** 页，完成比对 **{report['verified']}** 页。",
        f"已比对 {ops['checked']}/{ops['planned']} 个预设操作。差异页面 {names(report['mismatches'])}。",
        '有过比对可能包含失败。业务完成度和权限隔离均未判定。', '',
        '| 页面 | 状态 | 结果 | 来源 | 事件行号 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for page in report['pages']:
        pending = any(not op['checks'] for op in page['operations'].values())
        verdict = '有差异' if page['mismatch'] else '待核验'
        if page['verified'] and not page['mismatch']:
            verdict = '部分相符，仍有缺项' if pending else '已比对项相符'
        state_label = '部分动作已比对' if page['verified'] and pending else page['state']
        refs = [seq for attempt in page['attempts'] for seq in attempt['events']]
        lines.append(f"| {plain(page['id'])} {plain(page['name'])} | {state_label} | {verdict} | "
                     f"{plain(page['source'])} | {', '.join(map(str, refs)) or '—'} |")
    lines += ['', '## 各动作证据', '',
              f"实际触发 {ops['operated']}/{ops['planned']} 项，已比对 {ops['checked']} 项。",
              f"没有操作证据 {names(ops['unexecuted'])}。预期待确认 {names(ops['unknown_expectations'])}。", '',
              '| 页面 / 动作 | 请求数 | 观察值 | 比对结果 | 规则来源 |',
              '| --- | --- | --- | --- | --- |']
    for page in report['pages']:
        failed = {c['observation'] for c in page['checks'] if not c['match']}
        for key, op in page['operations'].items():
            values = names([x['value'] for x in op['observations']])
            status = '缺少回查' if op['requests'] else '无操作证据'
            if op['unknown_reason']:
                status = '预期待确认，' + op['unknown_reason']
            elif op['checks']:
                status = '有差异' if failed.intersection(op['checks']) else '已比对项相符'
            lines.append(f"| {plain(page['id'])} / {plain(key)} | {len(op['requests'])} | "
                         f"{values} | {plain(status)} | {plain(op['source'])} |")
    lines += ['', '## 待复核', '', '下列行号对应原采集目录的 raw/events.jsonl。', '']
    for key, label in [('missing', '无有效访问'), ('pages_with_errors', '有失败记录'),
                       ('pages_with_gaps', '证据不完整'), ('unassigned', '无法归属'), ('gaps', '关联异常')]:
        lines.append(f"- {label} {names(report[key])}")
    lines += ['', '逐次访问原因和截图摘要见 coverage.json 的 attempts。'
              '截图和回查投影分别位于原采集目录的 raw/shots 和 raw/checks。']
    return '\n'.join(lines) + '\n'


def assess(state, root, run_id, receipt_sha256=None, scope_sha256=None, *, replaying=False):
    try:
        fingerprint = digest(bounded(root / 'control' / 'receipt.json', 8192))
        require(receipt_sha256 is None or fingerprint == receipt_sha256, 'receipt digest mismatch')
        report = review(root / 'control', root / 'raw', run_id, fingerprint, scope_sha256)
    except (OSError, UnicodeError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
        raise InputError('evidence missing or malformed, coverage unavailable') from None
    state.artifacts['coverage'] = report
    state.documents['acceptance.md'] = summarize(report)
    if scope_sha256 is None:
        state.findings.append(Finding('UI_SCOPE_UNPINNED', 'No independently registered scope digest'))
        state.documents['acceptance.md'] += '\n未核对事前范围摘要，只能用于本地诊断。\n'
    if replaying and receipt_sha256 is None:
        state.findings.append(Finding('UI_RECEIPT_UNPINNED', 'No external receipt digest for replay'))
        state.documents['acceptance.md'] += '\n未核对另存的采集回执，复算不具备独立性。\n'
    if report['mismatches']:
        state.findings.append(Finding('UI_RESULT_MISMATCH', 'Observed value disagrees with frozen rule', True))
    if report['missing']:
        state.findings.append(Finding('UI_PAGE_GAP', 'Some pages have no proven visit'))
    if report['operation_coverage']['unknown_expectations']:
        state.findings.append(Finding('UI_EXPECTATION_UNKNOWN', 'Missing authoritative expected value'))
    if report['operation_coverage']['unchecked'] or not report['operation_coverage']['planned']:
        state.findings.append(Finding('UI_CHECK_GAP', 'Some operations lack independent result checks'))
    if any(report[key] for key in ('gaps', 'pages_with_gaps', 'unassigned', 'pages_with_errors')):
        state.findings.append(Finding('UI_EVIDENCE_GAP', 'Review incomplete evidence or failed attempts'))
    state.artifacts['review'] = {'auto_approved': False, 'status': 'PENDING_HUMAN_REVIEW',
                                 'isolation_verified': False, 'business_complete': None,
                                 'scope_sha256': report['scope_sha256'],
                                 'scope_pinned': scope_sha256 is not None,
                                 'receipt_sha256': fingerprint, 'pinned': replaying and receipt_sha256 is not None}


def register(task, out, policy, base_dir):
    """Freeze the reviewer-controlled denominator without reading execution claims."""
    from ..runtime import run

    def record(state):
        plan = state.artifacts['scope']
        state.artifacts['registration'] = {
            'scope_sha256': scope_fingerprint(plan), 'mode': plan['mode'],
            'pages': [p['id'] for p in plan['pages']],
            'operations': [p['id'] + '/' + op['action_key'] for p in plan['pages']
                           for op in p['operations']],
            'executed': False, 'approved': False}
        state.documents['scope-review.md'] = '\n'.join([
            '# 执行前范围复核', '', '仅登记候选范围，尚未启动执行。验收方核实后独立保存摘要。', '',
            '| 页面 | 来源 | 操作 | 预期 | 依据 |', '| --- | --- | --- | --- | --- |',
            *[f"| {plain(p['id'])} | {plain(p['source'])} | {plain(op['action_key'])} | "
              f"{plain(op['check'].get('unknown_reason', op['check']['expected']))} | {plain(op['source'])} |"
              for p in plan['pages'] for op in p['operations']],
            '', '范围摘要 ' + state.artifacts['registration']['scope_sha256'], ''])

    return run(task, out, policy, base_dir=base_dir, stages=[('Inventory', freeze), ('Register', record)])


def compare(state):
    # Claims are optional and can neither increase nor suppress any finding.
    pages = state.artifacts['coverage']['pages']
    seen = {p['id'] for p in pages if p['visited']}
    checked = {p['id'] + '/' + key for p in pages for key, op in p['operations'].items() if op['checks']}
    diff, lines = {}, []
    for field, label, actual, prefix in [('claim', '访问页面', seen, ''),
                                         ('claim_checked', '完成比对', checked, 'checks_')]:
        claim = state.task.get(field)
        if claim is None:
            continue
        if not isinstance(claim, list) or len(claim) > 100 or not all(
                isinstance(x, str) and 1 <= len(x) <= 128 for x in claim):
            diff[prefix + 'status'] = 'INVALID_CLAIM'
            lines.append(f'- {label}的自述格式无效，已忽略。')
            continue
        unsupported = sorted(set(claim) - actual)
        unreported = sorted(actual - set(claim))
        diff[prefix + 'unsupported'] = unsupported
        diff[prefix + 'unreported'] = unreported
        lines.append(f'- {label}缺少证据的有 {names(unsupported)}。有证据但未提及的有 {names(unreported)}。')
    if diff:
        state.artifacts['claim-diff'] = diff
        state.documents['acceptance.md'] += '\n## 自述与证据的差异\n\n' + '\n'.join(lines) + '\n'


def stages(scope_sha256=None):
    def inventory(state):
        freeze(state)
        actual = scope_fingerprint(state.artifacts['scope'])
        require(scope_sha256 is None or actual == scope_sha256,
                'scope differs from prior registration; capture not started')

    def evaluate(state):
        # Use the recorder's in-memory digest, before a new reader touches the files.
        pin = state.artifacts['capture-receipt']['receipt_sha256']
        assess(state, state.output_dir, state.run_id, pin, scope_sha256)

    return [('Inventory', inventory), ('Platform Capture', capture),
            ('Independent Review', evaluate), ('Compare Claims', compare)]


def replay(bundle, run_id, out, policy, receipt_sha256=None, scope_sha256=None):
    from ..runtime import run
    root, output = Path(bundle).resolve(), Path(out).resolve()
    require(not output.is_relative_to(root), 'write review outside the original evidence bundle')
    task = dict(schema_version='1', data_origin='synthetic', domain='ui', task_id='ui-evidence-review')

    def recheck(state):
        assess(state, root, run_id, receipt_sha256, scope_sha256, replaying=True)

    return run(task, output, policy, stages=[('Independent Review', recheck)])
