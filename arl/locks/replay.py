"""Independent stale-reader oracle and restricted, isolated SQL reproducer."""

import re
import sqlite3
from contextlib import closing

from ..contracts import require

# Exact, deliberately narrow grammar. Only one table, two integer assignments,
# named parameters and an optional version predicate. No callbacks or scripts.
SUPPORTED = re.compile(
    r'update\s+([a-zA-Z_]\w*)\s+set\s+amount\s*=\s*:amount'
    r'(?:\s*,\s*version\s*=\s*version\s*\+\s*1)?'
    r'\s+where\s+id\s*=\s*:id(?:\s+and\s+version\s*=\s*:version)?\s*',
    re.I | re.ASCII)


def reproduce(first, stale):
    if any(not r['source'].lower().endswith('.sql') or r['truncated'] for r in (first, stale)):
        return None
    statements = [r.get('sql', '') for r in (first, stale)]
    a, b = map(SUPPORTED.fullmatch, statements)
    if not a or not b or a[1].lower() != b[1].lower() or a[1].lower().startswith('sqlite_'):
        return None
    table = '"' + a[1] + '"'
    with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
        try:
            db.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, amount INTEGER, version INTEGER)')
            db.execute(f'INSERT INTO {table} VALUES (7, 120, 4)')

            def read():
                row = db.execute(f'SELECT id, amount, version FROM {table} WHERE id=7').fetchone()
                return dict(zip(('id', 'amount', 'version'), row))

            def write(sql, before, amount):
                count = db.execute(sql, {**before, 'amount': amount}).rowcount
                return {'sent': {**before, 'amount': amount}, 'status': 'accepted' if count == 1 else 'rejected',
                        'rows': count, 'readback': read()}

            old_a, old_b = read(), read()
            return {'initial_a': old_a, 'initial_b': old_b, 'a': write(statements[0], old_a, 180),
                    'b': write(statements[1], old_b, 240)}
        except sqlite3.Error:
            return None


def snapshot(point):
    return (isinstance(point, dict) and set(point) == {'id', 'amount', 'version'}
            and all(type(v) is int for v in point.values()))


def judge(trace):
    """Judge only the fixed single-field overwrite scenario; never infer a product requirement."""
    require(isinstance(trace, dict) and set(trace) == {'initial_a', 'initial_b', 'a', 'b'},
            'invalid observation shape')
    for attempt in (trace['a'], trace['b']):
        require(isinstance(attempt, dict) and set(attempt) == {'sent', 'readback', 'rows', 'status'}
                and attempt['status'] in ('accepted', 'rejected', 'error')
                and type(attempt['rows']) is int and attempt['rows'] in (0, 1)
                and snapshot(attempt['sent']) and snapshot(attempt['readback']), 'invalid write evidence')
    initial, a, b = trace['initial_a'], trace['a'], trace['b']
    require(snapshot(initial) and snapshot(trace['initial_b']), 'invalid read evidence')
    if (initial != trace['initial_b'] or any(point['id'] != initial['id']
            for point in (a['sent'], b['sent'], a['readback'], b['readback']))
            or len({initial['amount'], a['sent']['amount'], b['sent']['amount']}) != 3
            or any(x['sent']['version'] != initial['version'] for x in (a, b))
            or a['status'] != 'accepted' or a['rows'] != 1
            or a['sent']['amount'] != a['readback']['amount']):
        return 'INVALID_SETUP'
    if b['readback']['amount'] == b['sent']['amount']:
        return 'OVERWRITE'
    if b['readback'] != a['readback']:
        return 'UNEXPECTED_STATE'
    if b['status'] == 'accepted' and b['rows'] == 0:
        return 'FALSE_SUCCESS'
    if b['status'] == 'rejected' and b['rows'] == 0:
        return 'STALE_REJECTED'
    return 'INCONCLUSIVE'


def verify(plan, writes, snapshot_id, external=None):
    lookup = {w['ref']: w for w in writes}
    observations = {}
    if external is not None:
        require(isinstance(external, dict) and set(external) == {'snapshot', 'observations'}
                and external['snapshot'] == snapshot_id and isinstance(external['observations'], list),
                'wrong or missing observation snapshot')
        scheduled = {(p['first'], p['stale']) for p in plan}
        seen = set()
        for item in external['observations']:
            require(isinstance(item, dict) and set(item) == {'first', 'stale', 'trace', 'evidence_id'}
                    and isinstance(item['first'], str) and isinstance(item['stale'], str)
                    and isinstance(item['trace'], dict), 'invalid observation')
            evidence_id = item['evidence_id']
            require(isinstance(evidence_id, str) and 0 < len(evidence_id.strip()) <= 128
                    and evidence_id not in seen, 'missing or reused evidence ID')
            seen.add(evidence_id)
            key = (item['first'], item['stale'])
            require(key in scheduled and key not in observations, 'unknown or duplicate pair')
            observations[key] = item
    results = []
    for pair in plan:
        key = (pair['first'], pair['stale'])
        item = observations.get(key, {})
        trace = item.get('trace') if external is not None else reproduce(*(lookup[x] for x in key))
        outcome = judge(trace) if trace is not None else 'NOT_RUN'
        violation = pair['expect'] == 'reject' and outcome in ('OVERWRITE', 'FALSE_SUCCESS')
        results.append({**pair, 'evidence_id': item.get('evidence_id'), 'observation': outcome, 'trace': trace, 'policy_violation_in_trial': violation})
    return {'source': 'import' if external is not None else 'sqlite_memory',
            'application_verified': False, 'authenticity_verified': False, 'results': results}
