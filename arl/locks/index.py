"""Bounded source discovery and content-addressed, resumable SQLite extraction cache."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from time import monotonic

from ..contracts import require
from ..input import parse_json, read_text
from .extract import PARSER, SKIP, extract

MAX_FILES = 30000
MAX_FILE = 4 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_FACTS = 150000


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(value).hexdigest()


def name(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[\w.-]{1,100}', value)) and value not in {'.', '..'}


def validate(cfg):
    required = {'sources', 'objects', 'actions'}
    require(isinstance(cfg, dict) and required <= cfg.keys() and
            set(cfg) <= required | {'bindings', 'policies', 'expected_writes', 'pair_limit',
                                    'context_chars', 'task_id', 'domain', 'data_origin', 'schema_version'},
            'invalid lock config keys')
    for field in required:
        require(isinstance(cfg[field], dict) and 0 < len(cfg[field]) <= 1000
                and all(map(name, cfg[field])), 'invalid ' + field)
    for item in [*cfg['objects'].values(), *cfg['actions'].values()]:
        require(isinstance(item, list) and len(item) <= 100 and all(
            isinstance(a, str) and 0 < len(a) <= 120 for a in item), 'invalid aliases')
    for info in cfg['sources'].values():
        require(isinstance(info, dict) and set(info) == {'path', 'kind', 'module', 'service'}
                and info['kind'] in ('web', 'back', 'prd', 'shared') and name(info['service'])
                and name(info['module']) and isinstance(info['path'], str)
                and info['path'].strip() and '<' not in info['path'], 'invalid source or unfilled placeholder')
    require(all('<' not in str(value) for name, value in cfg.items() if name in ('actions', 'objects')),
            'replace placeholder aliases')
    require(any(s['kind'] == 'back' for s in cfg['sources'].values()), 'missing backend')
    require(isinstance(cfg.get('bindings', {}), dict), 'invalid bindings')
    for b in cfg.get('bindings', {}).values():
        require(isinstance(b, dict) and set(b) <= {'object', 'action', 'web', 'prd'}
                and b.get('object') in cfg['objects'] and b.get('action') in cfg['actions']
                and all(isinstance(b.get(k, []), list) and all(isinstance(x, str) for x in b.get(k, []))
                        for k in ('web', 'prd')), 'invalid write binding')
    require(isinstance(cfg.get('policies', []), list), 'invalid policies')
    for p in cfg.get('policies', []):
        require(isinstance(p, dict) and set(p) == {'object', 'action', 'tier', 'expect', 'ref'}
                and p['object'] in cfg['objects'] and p['action'] in cfg['actions']
                and p['tier'] in ('P0', 'P1', 'P2') and p['expect'] in ('reject', 'allow', 'other')
                and isinstance(p['ref'], str) and p['ref'].strip(), 'invalid policy')
    expected = cfg.get('expected_writes', [])
    require(isinstance(expected, list) and all(isinstance(x, str) and x for x in expected)
            and len(expected) == len(set(expected)), 'invalid independent inventory')
    for k, low, high in [('context_chars', 1024, 16000), ('pair_limit', 1, 5000)]:
        require(k not in cfg or type(cfg[k]) is int and low <= cfg[k] <= high, 'invalid ' + k)


def discover(base, cfg, out, cache):
    files, directories = [], []
    for key, info in cfg['sources'].items():
        sub = Path(info['path'])
        require(not sub.is_absolute() and '..' not in sub.parts, 'source must be under configuration root')
        folder = base / sub
        require(folder.is_dir() and folder.resolve() == folder and base in folder.parents,
                'missing, linked or unsafe source directory')
        require(all(p != folder and p not in folder.parents and folder not in p.parents
                    for p in directories), 'overlapping source directories')
        require(all(p != folder and folder not in p.parents for p in (out, cache) if p),
                'keep output and cache outside source directories')
        directories.append(folder)
        todo = [folder]
        while todo:
            here = todo.pop()
            for f in here.iterdir():
                if f.name.startswith('.') or f.name in SKIP:
                    continue
                require(not f.is_symlink(), 'linked source entry')
                if f.is_dir():
                    todo.append(f)
                else:
                    require(f.is_file(), 'invalid source entry')
                    files.append((key + '/' + f.relative_to(folder).as_posix(), info['kind'], f))
                    require(len(files) <= MAX_FILES, 'file count exceeded')
    return sorted(files)


def load_baseline(folder):
    with (folder / 'inventory.json').open('rb') as stream:
        raw = stream.read(64 * 1024 * 1024 + 1)
    require(len(raw) <= 64 * 1024 * 1024, 'oversize baseline')
    manifest = parse_json(read_text(folder / 'manifest.json', limit=16 * 1024 * 1024))
    require(manifest['files'].get('inventory.json') == digest(raw), 'baseline inventory mismatch')
    data = parse_json(raw.decode('utf-8'))
    require(data.get('schema') == 'locks-inventory-1' and data.get('complete') is True,
            'baseline missing complete inventory')
    return data


def changes(current, old):
    now, before = current['files'], old['files']
    paths = sorted(k for k in now.keys() | before.keys() if now.get(k) != before.get(k))
    touched = [row for k in paths for row in (now.get(k), before.get(k)) if row]
    global_change = (old['ruleset'] != current['ruleset'] or
                     any(r['kind'] == 'shared' or r['unresolved'] for r in touched))
    affected = {o for row in touched for o in row['objects']}
    return {'paths': paths, 'global': global_change, 'objects': sorted(affected),
            'deleted': sorted(before.keys() - now.keys())}


def build(cfg, base, out, cache=None, workers=2):
    validate(cfg)
    started = monotonic()
    if cache:
        require(cache.resolve() == cache.absolute(), 'cache path may not traverse a link')
    files = discover(base, cfg, out, cache)
    require(1 <= workers <= 8, 'workers must be 1..8')
    ruleset = digest([PARSER, cfg])
    vocab = digest([PARSER, cfg['objects'], cfg['actions']])
    inv = {'schema': 'locks-inventory-1', 'ruleset': ruleset, 'files': {}, 'complete': False}
    facts, issues = [], []
    metrics = Counter(files=len(files), parsed=0, cache_hits=0, bytes=0)
    if cache:
        require(not cache.is_symlink() and out not in cache.parents, 'unsafe cache path')
        cache.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(cache or ':memory:')) as db, ThreadPoolExecutor(workers) as pool:
        db.execute('CREATE TABLE IF NOT EXISTS locks_v1 (k TEXT PRIMARY KEY, payload TEXT)')
        # Only one writer. A committed page survives a process interruption.
        for i in range(0, len(files), 32):
            queue = []
            for key, kind, file in files[i:i+32]:
                with file.open('rb') as stream:
                    raw = stream.read(MAX_FILE + 1)
                metrics['bytes'] += len(raw)
                require(len(raw) <= MAX_FILE and metrics['bytes'] <= MAX_TOTAL, 'source byte budget exceeded')
                sha = digest(raw)
                fingerprint = digest([vocab, key, kind, sha])
                hit = db.execute('SELECT payload FROM locks_v1 WHERE k=?', (fingerprint,)).fetchone()
                result = parse_json(hit[0]) if hit else pool.submit(extract, file, raw, kind, cfg)
                queue.append((key, kind, sha, fingerprint, hit, result))
            for key, kind, sha, fingerprint, hit, result in queue:
                if hit:
                    metrics['cache_hits'] += 1
                    items, warning = result
                else:
                    metrics['parsed'] += 1
                    items, warning = result.result()
                    db.execute('INSERT OR REPLACE INTO locks_v1 VALUES (?,?)',
                               (fingerprint, json.dumps([items, warning], ensure_ascii=False)))
                require(len(facts) + len(items) <= MAX_FACTS, 'fact budget exceeded')
                if warning:
                    issues.append({'source': key, 'reason': warning})
                counts = Counter()
                for item in items:
                    no = item['line']
                    counts[no] += 1
                    ref = f'{key}#L{no}' + (f'.{counts[no]}' if counts[no] > 1 else '')
                    item.update(ref=ref, kind=kind, source=key)
                    if item['truncated']:
                        issues.append({'source': ref, 'reason': 'truncated'})
                    facts.append(item)
                inv['files'][key] = {'sha': sha, 'kind': kind, 'count': len(items),
                                     'objects': sorted({o for r in items for o in r['objects']}),
                                     'unresolved': bool(warning or not items or
                                                        any(len(r['objects']) != 1 for r in items))}
            db.commit()
    inv.update(complete=True, snapshot=digest([ruleset, inv['files']]))
    return inv, facts, issues, dict(metrics, seconds=round(monotonic() - started, 5))
