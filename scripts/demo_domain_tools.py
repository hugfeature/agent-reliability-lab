"""Run independently synthetic testcase or UI fixtures through the unified tool contract."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.runtime import ToolSession
from arl.input import read_text


def build_request(domain, fixture, policy=None):
    if domain == 'testcases':
        path = ROOT/'examples/testcases'/f'{fixture}.json'
        return {'schema_version': '1', 'call_id': 'testcases', 'name': 'testcases.generate',
                'arguments': {'task_json': read_text(path), 'policy': policy or 'direct'}}
    if domain == 'observations':
        path = ROOT/'examples/ui'/f'{fixture}.json'
        return {'schema_version': '1', 'call_id': 'ui-check', 'name': 'ui.check',
                'arguments': {'task_json': read_text(path)}}
    path = ROOT/'examples/ui/browser'/f'{fixture}.json'
    task = json.loads(read_text(path))
    task['execution_policy'] = policy or task['execution_policy']
    return {'schema_version': '1', 'call_id': 'ui-browser', 'name': 'ui.execute',
            'arguments': {'task_json': json.dumps(task, ensure_ascii=False),
                          'execution_policy': task['execution_policy'],
                          'fixture_html': read_text(path.parent/task['fixture'], limit=1024*1024)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('domain', choices=['testcases', 'observations', 'browser'])
    parser.add_argument('--fixture')
    parser.add_argument('--policy', choices=['direct', 'strict', 'fast', 'reliable'])
    parser.add_argument('--max-seconds', type=float, default=30)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    choices = {'testcases': ('normal', 'gap', 'cross-section'), 'observations': ('pass', 'failure'),
               'browser': ('pass', 'bug-fast', 'bug-reliable')}
    fixture = args.fixture or ('normal' if args.domain == 'testcases' else 'pass')
    if fixture not in choices[args.domain]:
        parser.error('unknown synthetic fixture')
    if (args.domain == 'testcases' and args.policy not in (None, 'direct', 'strict') or
        args.domain == 'browser' and args.policy not in (None, 'fast', 'reliable') or
        args.domain == 'observations' and args.policy is not None):
        parser.error('policy does not apply to this domain')
    request = build_request(args.domain, fixture, args.policy)
    with ToolSession(args.out, max_seconds=args.max_seconds, allowed_tools=[request['name']]) as session:
        outcome = session.invoke(request)
    result = outcome['result'] or {}
    print(json.dumps({'status': outcome['status'], 'gate': result.get('gate'),
                      'code': outcome['code'], 'output': str(args.out)}, ensure_ascii=False))
    return 2 if outcome['status'] != 'COMPLETED' or result.get('gate') == 'BLOCKED' else 0


if __name__ == '__main__':
    raise SystemExit(main())
