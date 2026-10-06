"""Replay recorded public search observations for an independently synthetic candidate."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.input import read_text
from arl.patent_search import import_observations
from arl.patent_export import to_docx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    parser.add_argument('--policy', choices=('direct', 'strict'), default='direct')
    args = parser.parse_args()
    result = import_observations(read_text(ROOT/'examples/patent/casefile/complete.json'),
        read_text(ROOT/'research/patent/2026-10-06/observations.json'), args.policy)
    out = Path(args.out)
    if out.exists():
        parser.error('output directory must be new')
    out.mkdir(parents=True)
    (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    for name, text in result['documents'].items():
        (out/name).write_text(text, encoding='utf-8')
    (out/'patent-review.docx').write_bytes(to_docx(result))
    print(f"{result['gate']} · release_ready=false · {out}")


if __name__ == '__main__':
    main()
