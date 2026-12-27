"""UI acceptance is a domain pipeline inside the shared Harness."""

from pathlib import Path

from ..acceptance.audit import review
from ..acceptance.capture import capture
from ..acceptance.inventory import freeze
from ..acceptance.ledger import bounded, digest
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
        verdict = '有差异' if page['mismatch'] else '相符' if page['verified'] else '待核验'
        refs = [seq for attempt in page['attempts'] for seq in attempt['events']]
        lines.append(f"| {plain(page['id'])} {plain(page['name'])} | {page['state']} | {verdict} | "
                     f"{plain(page['source'])} | {', '.join(map(str, refs)) or '—'} |")
    lines += ['', '## 待复核', '', '下列行号对应原采集目录的 raw/events.jsonl。', '']
    for key, label in [('missing', '无有效访问'), ('pages_with_errors', '有失败记录'),
                       ('pages_with_gaps', '证据不完整'), ('unassigned', '无法归属'), ('gaps', '关联异常')]:
        lines.append(f"- {label} {names(report[key])}")
    lines += ['', '逐次访问原因和截图摘要见 coverage.json 的 attempts。'
              '截图和回查投影分别位于原采集目录的 raw/shots 和 raw/checks。']
    return '\n'.join(lines) + '\n'


def assess(state, root, run_id, receipt_sha256=None):
    try:
        fingerprint = digest(bounded(root / 'control' / 'receipt.json', 8192))
        report = review(root / 'control', root / 'raw', run_id, receipt_sha256 or fingerprint)
        require(receipt_sha256 is None or fingerprint == receipt_sha256, 'receipt digest mismatch')
    except (OSError, UnicodeError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
        raise InputError('evidence missing or malformed, coverage unavailable') from None
    state.artifacts['coverage'] = report
    state.documents['acceptance.md'] = summarize(report)
    if report['mismatches']:
        state.findings.append(Finding('UI_RESULT_MISMATCH', 'Observed value disagrees with frozen rule', True))
    if report['missing']:
        state.findings.append(Finding('UI_PAGE_GAP', 'Some pages have no proven visit'))
    if report['operation_coverage']['unchecked'] or not report['operation_coverage']['planned']:
        state.findings.append(Finding('UI_CHECK_GAP', 'Some operations lack independent result checks'))
    if any(report[key] for key in ('gaps', 'pages_with_gaps', 'unassigned', 'pages_with_errors')):
        state.findings.append(Finding('UI_EVIDENCE_GAP', 'Review incomplete evidence or failed attempts'))
    state.artifacts['review'] = {'auto_approved': False, 'status': 'PENDING_HUMAN_REVIEW',
                                 'isolation_verified': False, 'business_complete': None,
                                 'receipt_sha256': fingerprint, 'pinned': receipt_sha256 is not None}


def evaluate(state):
    assess(state, state.output_dir, state.run_id)


def compare(state):
    # Claims are optional and can neither increase nor suppress any finding.
    claim = state.task.get('claim')
    if claim is None:
        return
    if not isinstance(claim, list) or len(claim) > 100 or not all(
            isinstance(x, str) and 1 <= len(x) <= 64 for x in claim):
        state.artifacts['claim-diff'] = {'status': 'INVALID_CLAIM'}
        return
    seen = {p['id'] for p in state.artifacts['coverage']['pages'] if p['visited']}
    diff = {'unsupported': sorted(set(claim) - seen), 'unreported': sorted(seen - set(claim))}
    state.artifacts['claim-diff'] = diff
    state.documents['acceptance.md'] += (
        '\n## 自述与证据的差异\n\n'
        f"声称访问但缺证据 {names(diff['unsupported'])}。有证据但未提及 {names(diff['unreported'])}。\n")


def stages():
    return [('Inventory', freeze), ('Platform Capture', capture),
            ('Independent Review', evaluate), ('Compare Claims', compare)]


def replay(bundle, run_id, out, policy, receipt_sha256=None):
    from ..runtime import run
    root, output = Path(bundle).resolve(), Path(out).resolve()
    require(not output.is_relative_to(root), 'write review outside the original evidence bundle')
    task = dict(schema_version='1', data_origin='synthetic', domain='ui', task_id='ui-evidence-review')

    def recheck(state):
        assess(state, root, run_id, receipt_sha256)

    return run(task, output, policy, stages=[('Independent Review', recheck)])
