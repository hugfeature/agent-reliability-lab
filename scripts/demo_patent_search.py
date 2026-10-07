"""Replay recorded public search observations for an independently synthetic candidate."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.input import read_text
from arl.runtime import ToolSession


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    parser.add_argument('--policy', choices=('direct', 'strict'), default='direct')
    args = parser.parse_args()
    with ToolSession(args.out) as session:
        outcome = session.invoke({'schema_version': '1', 'call_id': 'search-import',
            'name': 'patent.search_import', 'arguments': {
                'task_json': read_text(ROOT/'examples/patent/casefile/complete.json'),
                'observations_json': read_text(ROOT/'research/patent/2026-10-06/observations.json'),
                'policy': args.policy}})
    result = outcome['result'] or {}
    print(f"{outcome['status']} · {result.get('gate', outcome['code'])} · release_ready=false · {args.out}")
    return 2 if outcome['status'] != 'COMPLETED' or result.get('gate') == 'BLOCKED' else 0


if __name__ == '__main__':
    raise SystemExit(main())
