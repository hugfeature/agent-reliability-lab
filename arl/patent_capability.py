"""Fixed domain dispatch for the project tool worker; review itself performs no IO."""

import hashlib
import json
import sys
from dataclasses import asdict

from .contracts import Finding, InputError, Policy, State, require, validate_envelope
from .domains import patent_casefile as domain
from .input import MAX_INPUT_BYTES, parse_json
from .report import plain


def evaluate(task_json, policy='direct', search_json=None, sources_json=None):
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
    if sources_json is not None:
        require(search_json is not None, 'source packet requires a search record')
        from .patent_sources import verify_sources, render_chart
        verified = verify_sources(parse_json(sources_json), record, task)
        state.artifacts.update(verified)
        state.documents['feature-chart.md'] = render_chart(verified['feature-chart'])
        state.findings.append(Finding('SOURCE_AUTHENTICITY_PENDING',
            '引文已从外部提供的快照提取；来源真实性、完整性和语义支持仍待核验。'))
        for ident in verified['source-evidence']['missing_document_ids']:
            state.findings.append(Finding('SOURCE_SNAPSHOT_GAP', f'{ident}: 缺少正文快照。'))
        for document in verified['source-evidence']['documents']:
            if document['uncited_fact_ids']:
                state.findings.append(Finding('SOURCE_FEATURE_CITATION_GAP',
                    f"{document['document_id']}: 尚无引文的特征：{document['uncited_fact_ids']}"))
        for row in verified['feature-chart']['rows']:
            if row['status'] == 'EVIDENCE_GAP':
                state.findings.append(Finding('FEATURE_CITATION_GAP',
                    f"{row['fact_id']}/{row['document_id']}: 缺少定位引文。"))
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
            'documents': state.documents, 'execution_owner': 'project', 'domain_policy': policy}


def main():
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    try:
        require(len(raw) <= MAX_INPUT_BYTES, 'request exceeds byte budget')
        request = parse_json(raw.decode('utf-8'))
        require(isinstance(request, dict), 'invalid request')
        operation = request.get('operation', 'review')
        if operation == 'review':
            require(set(request) <= {'operation', 'task_json', 'policy', 'search_json', 'sources_json'}, 'invalid review')
            result = evaluate(request.get('task_json'), request.get('policy', 'direct'),
                              request.get('search_json'), request.get('sources_json'))
        elif operation == 'search_prepare':
            require(set(request) <= {'operation', 'task_json', 'queries'}, 'invalid search request')
            from .patent_search import prepare
            result = prepare(request.get('task_json'), request.get('queries'))
        elif operation == 'search_import':
            require(set(request) <= {'operation', 'task_json', 'observations_json', 'policy'}, 'invalid import request')
            from .patent_search import import_observations
            result = import_observations(request.get('task_json'), request.get('observations_json'),
                                         request.get('policy', 'direct'))
        elif operation == 'fetch_publication':
            require(set(request) <= {'operation', 'publication_number', 'language'}, 'invalid fetch request')
            from .patent_search import fetch_publication
            result = fetch_publication(request.get('publication_number'), request.get('language', 'zh'))
        else:
            require(False, 'unsupported operation')
    except (InputError, UnicodeError, TypeError, ValueError):
        result = {'schema_version': '1', 'gate': 'BLOCKED', 'release_ready': False,
                  'findings': [{'code': 'INVALID_DOMAIN_INPUT', 'message': 'Invalid patent input or research binding.', 'blocking': True}],
                  'artifacts': {}, 'documents': {}, 'execution_owner': 'project',
                  'domain_policy': 'invalid'}
    output = json.dumps(result, ensure_ascii=False) + '\n'
    if len(output.encode('utf-8')) > 8 * 1024 * 1024:
        output = json.dumps({'schema_version': '1', 'gate': 'BLOCKED', 'release_ready': False,
            'findings': [{'code': 'OUTPUT_BUDGET_EXCEEDED', 'message': 'Reduce snapshots or citation selections.',
                          'blocking': True}], 'artifacts': {}, 'documents': {},
            'execution_owner': 'project', 'domain_policy': 'invalid'}) + '\n'
    sys.stdout.write(output)


if __name__ == '__main__':
    main()
