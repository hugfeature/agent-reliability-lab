"""Optimistic concurrency domain, governed by the shared Harness."""

from collections import Counter
from pathlib import Path

from ..contracts import Finding, require
from ..input import load_json
from ..locks.analysis import analyze, import_notes, pairs, select
from ..locks.index import build, changes, load_baseline
from ..locks.replay import verify
from ..locks.report import render


def stages(mode='scan', *, filters=None, cache=None, baseline=None, notes=None,
           observations=None, workers=2, local=False, offset=0):
    """Transient rows stay in this run. Only immutable facts are cached across runs."""
    work = {}

    def index(state):
        cfg = state.task
        require(cfg['data_origin'] == ('local' if local else 'synthetic'), 'data origin and mode mismatch')
        inv, facts, gaps, costs = build(cfg, state.base_dir, state.output_dir, cache, workers)
        state.artifacts.update(inventory=inv, gaps=gaps, indexing=costs)
        work['facts'] = facts
        if mode == 'diff':
            state.artifacts['changes'] = changes(inv, load_baseline(baseline))
        if mode == 'init':
            state.artifacts['facts'] = facts
            if gaps or not any(r['kind'] == 'back' for r in facts):
                state.findings.append(Finding('INDEX_GAPS', 'Review input inventory and parser gaps'))
            state.documents['index.md'] = ('# 索引已生成\n\n本轮仅提取来源，未执行规则或并发验证。\n')

    def scope(state):
        d = state.artifacts
        selected, focus, report = select(state.task, work['facts'], filters or {}, d.get('changes'), d['gaps'])
        objects = {o for r in selected for o in r['objects']}
        ids = {r['ref'] for r in selected}
        d['facts'] = [r for r in work['facts'] if r['ref'] in ids or
                      (r['kind'] != 'back' and objects.intersection(r['objects']))]
        work.update(selected=selected, focus=focus)
        d['lock-report'] = dict(report, mode=mode, filters=filters or {}, source_issues=len(d['gaps']),
                                snapshot=d['inventory']['snapshot'], application_verified=False)

    def rules(state):
        d = state.artifacts
        rows, packs = analyze(state.task, d['facts'], work['selected'], work['focus'], d['inventory']['snapshot'])
        plan, omitted = pairs(rows, state.task.get('pair_limit', 500), offset)
        d.update(writes=rows, packs=packs, pairs=plan)
        d['lock-report'].update(pairs=len(plan), omitted_pairs=omitted, pair_offset=offset,
                                next_offset=offset + len(plan) if omitted > offset else None,
                                cross_service=sum(p['cross_service'] for p in plan),
                                pack_chars=sum(p['chars'] for p in packs),
                                omitted_fragments=sum(p['omitted'] for p in packs))
        if notes:
            d['proposals'] = import_notes(packs, load_json(notes))

    def replay(state):
        d = state.artifacts
        external = load_json(observations) if observations else None
        require(not observations or isinstance(external, dict), 'expected an observation object')
        d['trials'] = verify(d['pairs'], work['selected'], d['inventory']['snapshot'], external)

    def summarize(state):
        d = state.artifacts
        r = d['lock-report']
        trials = d.get('trials', {}).get('results', [])
        r['observations'] = dict(Counter(p['observation'] for p in trials))
        r['violations'] = sum(p['policy_violation_in_trial'] for p in trials)
        if r['violations']:
            state.findings.append(Finding('LOCK_TRIAL_CONFLICT', 'Controlled trial violates reject policy', True))
        if r['missing'] or r['extra'] or d['gaps'] or r['omitted_pairs'] or r['omitted_fragments']:
            state.findings.append(Finding('LOCK_COVERAGE_GAP', 'Review scope and evidence gaps'))
        if 'proposals' in d and d['proposals']['unreviewed']:
            state.findings.append(Finding('LOCK_NOTE_GAP', 'Some review packets have no proposal'))
        if r['expected'] is None:
            state.findings.append(Finding('NO_INDEPENDENT_INVENTORY', 'Write discovery recall unknown'))
        if any(set(w['codes']) - {'GUARD_HINT'} for w in d['writes']):
            state.findings.append(Finding('LOCK_STATIC_REVIEW', 'Review static candidates in locks.md'))
        if len(trials) < len(d['pairs']) or any(t['observation'] != 'STALE_REJECTED' for t in trials):
            state.findings.append(Finding('LOCK_TRIAL_REVIEW', 'Missing or unexpected trial outcomes'))
        state.documents['locks.md'] = render(d, state.task['data_origin'])

    pipeline = [('LockIndex', index)]
    if mode != 'init':
        pipeline.extend([('LockScope', scope), ('LockRules', rules)])
        if mode == 'verify':
            pipeline.append(('LockReplay', replay))
        pipeline.append(('LockReview', summarize))
    return pipeline


def add_cli(commands, add_options):
    cmd = commands.add_parser('locks', help='index, scan, diff or verify optimistic concurrency')
    cmd.add_argument('mode', choices=('init', 'scan', 'diff', 'verify'))
    cmd.add_argument('config', type=Path)
    cmd.add_argument('--cache', type=Path, help='trusted local SQLite file, outside source directories')
    cmd.add_argument('--baseline', type=Path, help='previous run directory for diff')
    cmd.add_argument('--pair-offset', type=int, default=0, help='page through a fixed ordered plan')
    cmd.add_argument('--workers', type=int, default=2)
    cmd.add_argument('--local', action='store_true', help='require data_origin=local in a private workspace')
    for key in ('module', 'service', 'object', 'prd'):
        cmd.add_argument('--' + key)
    cmd.add_argument('--notes', type=Path, help='offline agent hypotheses with evidence IDs')
    cmd.add_argument('--observations', type=Path, help='external trial traces instead of SQL experiments')
    add_options(cmd)


def execute(args, policy):
    from ..runtime import run
    cfg = load_json(args.config)
    require(isinstance(cfg, dict) and cfg.get('domain') == 'optimistic_lock', 'expected lock audit config')
    require((args.mode == 'diff') == bool(args.baseline), 'use --baseline only and always with diff')
    require(not args.observations or args.mode == 'verify', 'observations require verify')
    filters = {k: getattr(args, k) for k in ('module', 'service', 'object', 'prd') if getattr(args, k)}
    require(args.mode != 'init' or not (filters or args.notes or args.pair_offset), 'init cannot filter or import notes')
    pipeline = stages(args.mode, filters=filters, cache=args.cache.absolute() if args.cache else None,
                      baseline=args.baseline, notes=args.notes, observations=args.observations,
                      workers=args.workers, local=args.local, offset=args.pair_offset)
    return run(cfg, args.out, policy, stages=pipeline, base_dir=args.config.parent)
