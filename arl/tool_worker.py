"""Fixed worker for offline domain adapters, under the shared ToolSession."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile

from .contracts import Policy, require, validate_envelope
from .execution import MAX_INPUT, MAX_OUTPUT, encode, strict_json
from .tools import catalog, validate


def evaluate(request):
    operation = request.get('operation')
    tool = next((t for t in catalog().values() if t.operation == operation and
                 t.worker_module == 'arl.tool_worker'), None)
    require(tool is not None, 'unknown domain operation')
    args = {key: value for key, value in request.items() if key != 'operation'}
    validate(args, tool.input_schema)
    task = strict_json(args['task_json'])
    validate_envelope(task)
    domains = {'testcases_generate': 'testcases', 'errorcodes_check': 'errorcodes',
               'ui_check': 'ui', 'ui_execute': 'ui'}
    require(task['domain'] == domains[operation], 'wrong domain')
    if operation == 'ui_check':
        require(task.get('backend', 'simulated') == 'simulated', 'observation check cannot launch browser')
    if operation == 'ui_execute':
        require(task.get('backend') == 'browser', 'browser task required')
        require(task.get('execution_policy', args['execution_policy']) == args['execution_policy'],
                'UI policy disagrees with task')
        require(len(args['fixture_html'].encode('utf-8')) <= 1024 * 1024, 'HTML exceeds byte budget')
        task['execution_policy'] = args['execution_policy']
        # Never read a caller-controlled fixture path. The supplied snapshot is authoritative.
        task['fixture'] = 'fixture.html'
    output = Path(os.environ['ARL_TOOL_OUTPUT'])
    seconds = float(os.environ['ARL_TOOL_SECONDS'])
    from .runtime import run
    with tempfile.TemporaryDirectory() as base:
        if operation == 'ui_execute':
            (Path(base)/'fixture.html').write_text(args['fixture_html'], encoding='utf-8')
        result = run(task, output, Policy(args.get('policy', 'direct'), max_seconds=seconds, max_retries=0), base_dir=base)
    artifacts, documents = {}, {}
    for path in sorted(output.glob('*.json')):
        if path.name not in {'result.json', 'manifest.json'}:
            artifacts[path.stem] = strict_json(path.read_bytes())
    for path in sorted(output.glob('*.md')):
        text = path.read_text(encoding='utf-8')
        if path.name == 'ui-report.md':
            text = text.replace('](ui/', '](domain/ui/')
        documents[path.name] = text
    return {**result, 'artifacts': artifacts, 'documents': documents, 'execution_owner': 'project',
            'domain_policy': args.get('policy', 'direct'),
            'execution_mode': 'browser_synthetic' if operation == 'ui_execute' else 'offline_synthetic',
            'evidence_directory': 'domain',
            'input_sha256': hashlib.sha256(args['task_json'].encode('utf-8')).hexdigest()}


def main():
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    try:
        require(len(raw) <= MAX_INPUT, 'request exceeds budget')
        request = strict_json(raw)
        require(isinstance(request, dict), 'request required')
        result = evaluate(request)
    except (ValueError, UnicodeError, TypeError, KeyError):
        result = {'schema_version': '1', 'gate': 'BLOCKED', 'release_ready': False,
            'findings': [{'code': 'INVALID_DOMAIN_INPUT', 'message': 'Invalid synthetic domain input.', 'blocking': True}],
            'artifacts': {}, 'documents': {}, 'execution_owner': 'project'}
    raw = encode(result)
    if len(raw) > MAX_OUTPUT:
        result = {'schema_version': '1', 'gate': 'BLOCKED', 'release_ready': False,
            'findings': [{'code': 'OUTPUT_BUDGET_EXCEEDED', 'message': 'Reduce task or evidence.', 'blocking': True}],
            'artifacts': {}, 'documents': {}, 'execution_owner': 'project'}
        raw = encode(result)
    sys.stdout.buffer.write(raw)


if __name__ == '__main__':
    main()
