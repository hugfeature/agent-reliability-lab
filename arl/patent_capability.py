"""Pure patent domain capability for an external host; no Harness runner or IO."""

import hashlib
import json
import sys
from dataclasses import asdict

from .contracts import Finding, InputError, Policy, State, require, validate_envelope
from .domains import patent_casefile as domain
from .input import MAX_INPUT_BYTES, parse_json
from .report import plain


def evaluate(task_json, policy='direct', search_json=None):
    require(isinstance(task_json, str), 'task_json must be a string')
    require(policy in {'direct', 'strict'}, 'unsupported domain policy')
    task = parse_json(task_json)
    validate_envelope(task)
    require(task['domain'] == 'patent' and isinstance(task.get('casefile'), dict), 'patent casefile required')
    state = State(task, Policy(policy))
    # Fixed, pure domain transformations. No retry, deadlines, agent loop or checkpoint state.
    domain.intake(state)
    domain.evidence(state)
    domain.candidate(state)
    if search_json is None:
        domain.search_plan(state)
    else:
        from .patent_research import validate_record, research_artifacts
        record = parse_json(search_json)
        validate_record(record, task, hashlib.sha256(task_json.encode('utf-8')).hexdigest())
        state.artifacts.update(research_artifacts(record))
        state.artifacts['search-plan'] = {'status': 'EXECUTED_LIMITED',
            'queries': [q['query'] for q in record['queries']], 'results': record['results'],
            'result_count': len(record['results']), 'source_content_verified': False}
        state.findings.append(Finding('PRIOR_ART_REVIEW_PENDING', '导入检索的来源与关系判断仍待独立核验。'))
        mapped = {ref for row in record['results'] for ref in row['fact_ids']}
        for fact in task['casefile']['facts']:
            if fact['kind'] in {'mechanism', 'difference'} and fact['id'] not in mapped:
                state.findings.append(Finding('FEATURE_COMPARISON_GAP', f"{fact['id']}: 尚无文献特征对照。"))
        for question in record.get('open_questions', []):
            state.findings.append(Finding('RESEARCH_QUESTION', question['question']))
    domain.disclosure(state)
    domain.validator(state)
    domain.reviewer(state)
    if search_json is not None:
        lines = ['# 文献特征对照（导入判断，待核验）', '']
        for row in state.artifacts['prior-art-comparison']['rows']:
            lines += [f"## {plain(row['document_id'])} · {plain(row['publication_number'])}", '',
                      f"特征：{plain(row['fact_ids'])}", '',
                      f"披露：{plain(row['reported_disclosure'])}", '',
                      f"分析：{plain(row['comparison_inference'])}", '',
                      f"缺口：{plain(row['limits_and_differences'])}", '',
                      f"来源：{plain(row['source_url'])} · {plain(row['evidence_locator'])}", '']
        state.documents['prior-art-comparison.md'] = '\n'.join(lines)
    blocked = any(f.blocking for f in state.findings) or (policy == 'strict' and bool(state.findings))
    gate = 'BLOCKED' if blocked else ('DEGRADED' if state.findings else 'NEEDS_REVIEW')
    return {'schema_version': '1', 'gate': gate, 'release_ready': False,
            'findings': [asdict(f) for f in state.findings], 'artifacts': state.artifacts,
            'documents': state.documents, 'execution_owner': 'host', 'domain_policy': policy}


def main():
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    try:
        require(len(raw) <= MAX_INPUT_BYTES, 'request exceeds byte budget')
        request = parse_json(raw.decode('utf-8'))
        require(isinstance(request, dict) and set(request) <= {'task_json', 'policy', 'search_json'}, 'invalid request')
        result = evaluate(request.get('task_json'), request.get('policy', 'direct'), request.get('search_json'))
    except (InputError, UnicodeError, TypeError, ValueError):
        result = {'schema_version': '1', 'gate': 'BLOCKED', 'release_ready': False,
                  'findings': [{'code': 'INVALID_DOMAIN_INPUT', 'message': 'Invalid patent input or research binding.', 'blocking': True}],
                  'artifacts': {}, 'documents': {}, 'execution_owner': 'host',
                  'domain_policy': 'invalid'}
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
