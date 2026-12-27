"""Offline scale experiment. Times include the shared Harness and artifact writes."""

import argparse
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.contracts import Policy
from arl.domains.optimistic_lock import stages
from arl.input import load_json
from arl.runtime import run


def benchmark(count):
    if not 100 <= count <= 20000:
        raise ValueError('use 100..20000 short documents')
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for name in ('prd', 'backend', 'core'):
            (base / name).mkdir()
        cfg = load_json(ROOT / 'examples/locks/audit.json')
        cfg.update(sources={k: dict(path=k, kind=v, module='demo', service=k)
                            for k, v in [('prd', 'prd'), ('backend', 'back'), ('core', 'shared')]},
                   policies=[], expected_writes=[], objects={}, pair_limit=500)
        for i in range(100):
            table = f'item_{i:04}'
            cfg['objects'][table] = [f'工艺品{i:04}']
            for action in ('edit', 'import'):
                key = f'backend/{table}_{action}.sql'
                (base / key).write_text(f'UPDATE {table} SET amount = :amount WHERE id = :id;', encoding='utf8')
                cfg['expected_writes'].append(key + '#L1')
        core = base / 'core/defaults.txt'
        core.write_text('1')
        for i in range(count):
            (base / f'prd/{i}.md').write_text(f'工艺品{i % 100:04} 修改和导入，第{i}张模拟说明。', encoding='utf8')
        samples = []
        for name, mode, parsed, focus in [('cold', 'scan', count+201, 200), ('warm', 'diff', 0, 0),
                                          ('single', 'diff', 1, 2), ('shared', 'diff', 1, 200)]:
            if name == 'single':
                (base / 'prd/0.md').write_text('工艺品0000 修改，拒绝过期版本。', encoding='utf8')
            if name == 'shared':
                core.write_text('2')
            start = perf_counter()
            out = base / name
            result = run(cfg, out, Policy(max_seconds=180), base_dir=base,
                         stages=stages(mode, cache=base / 'cache.db',
                                       baseline=base / ('single' if name == 'shared' else 'cold')))
            elapsed = perf_counter() - start
            if result['gate'] == 'BLOCKED':
                raise RuntimeError(result['findings'])
            report = load_json(out / 'lock-report.json')
            costs = load_json(out / 'indexing.json')
            if (report['focus'], costs['parsed'], report['recall'], report['pairs']) != (focus, parsed, 1.0, 2 * focus):
                raise RuntimeError((report, costs))
            samples.append(dict(step=name, seconds=round(elapsed, 4), parsed=costs['parsed'],
                                hits=costs['cache_hits'], selected=report['focus'], pairs=report['pairs'],
                                omitted=report['omitted_fragments']))
        return {'synthetic_short_documents': count, 'source_files': count+201, 'objects': 100,
                'application_verified': False, 'samples': samples}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--documents', type=int, default=2100)
    print(json.dumps(benchmark(parser.parse_args().documents), indent=2))
