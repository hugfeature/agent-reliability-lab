"""Human-facing summary with stable pointers to original artifacts."""

from collections import Counter

from ..report import plain
from .analysis import REASONS


def render(data, origin):
    report = data['lock-report']
    lines = ['# 乐观锁检查', '', '合成演示' if origin == 'synthetic' else '本地文件分析，请在授权环境内保留。',
             '', f"写入位置共 **{report['discovered']}** 个，本次选中 **{report['focus']}** 个。"
             f"加上同对象其他入口共检查 **{report['with_peers']}** 个。",
             '', f"有序组合 {report['pairs']} 个，预算外 {report['omitted_pairs']} 个。"
             f"独立清单遗漏 {len(report['missing'])} 个，输入与关联缺口 {report['source_issues']} 处。",
             '', '所有静态线索都待复核。缺少版本字段或 PRD 未提及并发，均不能单独证明业务缺陷。',
             '', '## 写入与依据', '', '| 写入点 | 服务 | 对象 / 操作 | 策略 | 线索 |',
             '| --- | --- | --- | --- | --- |']
    for r in data['writes']:
        lines.append(f"| {plain(r['write'])} | {plain(r['service'])} | {plain(r['object'] or '未知')} / "
                     f"{plain(r['action'] or '未知')} | {r['expect']} | {', '.join(r['codes'])} |")
    codes = Counter(k for row in data['writes'] for k in row['codes'])
    lines += ['', '## 线索释义', ''] + [f'- {k} × {v}　{REASONS[k]}' for k, v in sorted(codes.items())]
    if 'trials' in data:
        tr = data['trials']
        source = '隔离 SQLite 单表实验' if tr['source'] == 'sqlite_memory' else '外部回填记录，未认证采集来源'
        lines += ['', '## 旧版本复核', '', source + '。只核验本次受控时序，未认证线上应用行为。', '',
                  '| 先写 | 持旧值后写 | 观察 | 与拒绝策略冲突 |', '| --- | --- | --- | --- |']
        for p in tr['results']:
            lines.append(f"| {plain(p['first'])} | {plain(p['stale'])} | {p['observation']} | "
                         f"{'是' if p['policy_violation_in_trial'] else '未证实'} |")
    else:
        lines += ['', '**未运行动态复核。** 组合计划见 pairs.json。']
    lines += ['', '## 复核顺序', '', '1. 对照 gaps.json 和 lock-report.json 检查未解析文件、漏项与额外入口。',
              '2. 对照 facts.json 的行号、原文和版本，复核原始版本传递、公共框架及触发器。',
              '3. 核对过期写入影响行数、事务结果、页面反馈和最终回查。保留未执行组合。']
    return '\n'.join(lines) + '\n'
