"""Opt-in live control. Only aggregate checks reach the CI log; no public captures are uploaded."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--allow-network', action='store_true', required=True)
    parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        live, replay = root/'live', root/'replay'
        cli = [sys.executable, '-m', 'arl', 'catalog-ui']
        proc = subprocess.run([*cli, '--allow-network', '--out', str(live), '--max-seconds', '100'],
                              cwd=ROOT, timeout=115)
        if not (live/'catalog-review.json').exists():
            reason = read(live/'result.json')['findings']
            phase = read(live/'raw/failure.json') if (live/'raw/failure.json').is_file() else {}
            raise RuntimeError(f'PUBLIC capture incomplete: {reason} {phase}')
        r = read(live/'catalog-review.json')
        if (proc.returncode or (r['visits'], r['visited'], r['denominator']) != (4, 3, 10)
                or not r['match'] or r['backend_verified'] or len(r['missing']) != 7
                or read(live/'result.json')['gate'] != 'DEGRADED'):
            raise RuntimeError('PUBLIC unexpected coverage or inconsistent UI price')
        print('PUBLIC 4 category clicks, 3 of 10 visited, 7 missing, same book and displayed price')
        receipt = read(live/'capture-receipt.json')
        args = ['--run-id', receipt['run_id'], '--receipt-sha256', receipt['receipt_sha256']]
        subprocess.run([*cli, '--replay', str(live), '--out', str(replay), *args],
                       cwd=ROOT, timeout=15, check=True)
        if (live/'catalog-review.json').read_bytes() != (replay/'catalog-review.json').read_bytes():
            raise RuntimeError('PUBLIC offline recomputation differs')
        altered = root/'altered'
        shutil.copytree(live, altered)
        with (altered/'raw/observation.json').open('ab') as out:
            out.write(b' ')
        denied = root/'denied'
        code = subprocess.run([*cli, '--replay', str(altered), '--out', str(denied), *args],
                              cwd=ROOT, timeout=15).returncode
        if code != 2 or (denied/'catalog-review.json').exists():
            raise RuntimeError('PUBLIC modified projection accepted')
        print('PUBLIC offline review identical, altered copy blocked, UI evidence only')


if __name__ == '__main__':
    main()
