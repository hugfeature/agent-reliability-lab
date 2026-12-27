"""Replay the public controls and score a fixed, independently supplied label set."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.contracts import require
from arl.domains.optimistic_lock import stages
from arl.input import load_json
from arl.runtime import run


def score(rows, trials, gold):
    labels = gold['writes']
    require(labels and all(v in {'risk', 'guard_hint', 'alternative', 'unknown'} for v in labels.values()),
            'invalid labels')
    predicted = {}
    for r in rows:
        require(r['write'] not in predicted, 'duplicate write')
        flags = set(r['codes'])
        predicted[r['write']] = ('risk' if flags & {'NO_BUMP', 'NO_GUARD', 'REPLACE_TOKEN'}
                                 else 'guard_hint' if 'GUARD_HINT' in flags
                                 else 'alternative' if 'OTHER_CONTROL' in flags else 'unknown')
    positive = {w for w in labels if labels[w] == 'risk'}
    alerts = {w for w in predicted if predicted[w] == 'risk'}
    labeled = {w for w in labels if labels[w] != 'unknown'}
    tp = len(positive & alerts)
    wanted = {(a, b): c for a, b, c in gold['trials']}
    actual = {(t['first'], t['stale']): t['observation'] for t in trials}
    require(len(wanted) == len(gold['trials']) and len(actual) == len(trials), 'duplicate trial')
    return {'writes': len(labels), 'scored': len(labeled), 'positive': len(positive),
            'precision': tp / len(alerts & labeled) if alerts & labeled else None,
            'recall': tp / len(positive) if positive else None,
            'unjudged_alerts': sorted(alerts - labeled), 'missed': sorted(positive - alerts),
            'false_positives': sorted((alerts & labeled) - positive),
            'write_differences': sorted(w for w in labels.keys() | predicted.keys()
                                        if labels.get(w) != predicted.get(w)),
            'trial_differences': sorted(k for k in wanted.keys() | actual.keys()
                                        if wanted.get(k) != actual.get(k)),
            'trials': len(actual), 'not_run': sum(x == 'NOT_RUN' for x in actual.values())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    base = ROOT / 'examples/locks'
    result = run(load_json(base / 'audit.json'), args.out, base_dir=base, stages=stages('verify'))
    if not (args.out / 'trials.json').exists():
        raise RuntimeError(result['findings'])
    report = score(load_json(args.out / 'writes.json'), load_json(args.out / 'trials.json')['results'],
                   load_json(base / 'gold.json'))
    print(json.dumps(dict(report, gate=result['gate'], synthetic=True), indent=2))
    return 2 if (report['write_differences'] or report['trial_differences']
                 or result['gate'] != 'BLOCKED' or result['release_ready']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
