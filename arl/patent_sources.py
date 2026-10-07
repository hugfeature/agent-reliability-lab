"""Bounded externally supplied snapshots and deterministic feature citations.

A matching hash/quote proves consistency with supplied text, not its authenticity.
"""
import hashlib
import re
from urllib.parse import urlsplit

from .contracts import require
from .report import plain


def publication_number(value):
    require(isinstance(value, str), 'publication number required')
    value = re.sub(r'\s+', '', value).upper()
    require(re.fullmatch(r'[A-Z]{2}\d+[A-Z]\d?', value), 'invalid publication number')
    return value


def source_provider(url, number):
    require(isinstance(url, str), 'source URL required')
    parts = urlsplit(url)
    require(not parts.username and not parts.password and not parts.fragment, 'invalid source URL')
    if parts.scheme == 'https' and parts.netloc == 'patents.google.com':
        require(parts.path in {f'/patent/{number}/zh', f'/patent/{number}/en'} and not parts.query,
                'mirror URL must identify publication')
        return 'google_patents'
    require(parts.scheme in {'http', 'https'} and parts.netloc == 'epub.cnipa.gov.cn'
            and parts.path not in {'', '/', '/Index'}, 'official detail URL required, not portal home')
    require(number.startswith('CN'), 'CNIPA source requires CN publication')
    return 'cnipa_epub'


def verify_sources(packet, record, task):
    from .patent_evidence import record_digest
    require(isinstance(packet, dict) and packet.get('schema_version') == '1', 'invalid source packet')
    require(packet.get('search_record_sha256') == record_digest(record), 'source packet belongs to another search')
    documents = packet.get('documents')
    require(isinstance(documents, list) and 1 <= len(documents) <= 100, '1..100 snapshots required')
    known = {r['id']: r for r in record['results']}
    seen, sources, citations = set(), [], []
    total = 0
    quote_total = 0
    for doc in documents:
        require(isinstance(doc, dict), 'source must be an object')
        ident = doc.get('document_id')
        require(isinstance(ident, str) and ident in known and ident not in seen, 'unknown or duplicate document')
        seen.add(ident)
        row = known[ident]
        require(doc.get('source_url') == row['url'], 'source URL mismatch')
        provider = source_provider(doc['source_url'], row['publication_number'])
        raw = doc.get('text')
        require(isinstance(raw, str) and raw.strip() and '\x00' not in raw, 'source text required')
        encoded = raw.encode('utf-8')
        total += len(encoded)
        require(len(encoded) <= 1024 * 1024 and total <= 3 * 1024 * 1024, 'source text budget exceeded')
        digest = hashlib.sha256(encoded).hexdigest()
        require(doc.get('sha256') == digest, 'source text hash mismatch')
        require(doc.get('scope') in {'excerpt', 'full_text'}, 'scope required')
        # No caller-supplied "verified" assertion is propagated.
        selections = doc.get('selections')
        require(isinstance(selections, list) and len(selections) <= 100, 'bounded selections required')
        lines = raw.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n').splitlines()
        local = []
        for selection in selections:
            require(isinstance(selection, dict) and set(selection) == {'line_start', 'line_end', 'fact_ids'},
                    'select source lines and fact IDs only; do not supply generated quotes')
            first, last = selection['line_start'], selection['line_end']
            require(type(first) is int and type(last) is int and 1 <= first <= last <= len(lines),
                    'invalid line selection')
            refs = selection['fact_ids']
            require(isinstance(refs, list) and refs and all(isinstance(x, str) and x in row['fact_ids'] for x in refs)
                    and len(set(refs)) == len(refs), 'invalid feature references')
            quote = '\n'.join(lines[first - 1:last])
            quote_total += len(quote.encode('utf-8'))
            require(quote.strip() and len(quote) <= 10000 and quote_total <= 512 * 1024,
                    'bounded nonempty selection required')
            item = {'document_id': ident, 'source_url': row['url'], 'line_start': first, 'line_end': last,
                    'fact_ids': refs, 'quote': quote, 'status': 'LOCAL_QUOTE_MATCHED',
                    'semantic_support_verified': False}
            local.append(item)
            citations.append(item)
        sources.append({'document_id': ident, 'publication_number': row['publication_number'],
                        'provider': provider, 'source_url': row['url'], 'sha256': digest,
                        'text': raw, 'scope': doc['scope'], 'provenance': 'externally_supplied',
                        'source_authenticity_verified': False,
                        'uncited_fact_ids': sorted(set(row['fact_ids']) - {f for c in local for f in c['fact_ids']})})
    chart = []
    for fact in task['casefile']['facts']:
        if fact['kind'] not in {'mechanism', 'difference'}:
            continue
        rows = [r for r in record['results'] if fact['id'] in r['fact_ids']]
        for row in rows or [None]:
            matches = [c for c in citations if c['document_id'] == (row or {}).get('id') and fact['id'] in c['fact_ids']]
            chart.append({'fact_id': fact['id'], 'feature': fact['text'],
                          'document_id': row['id'] if row else None,
                          'publication_number': row['publication_number'] if row else None,
                          'citations': matches,
                          'status': 'QUOTE_AVAILABLE_REVIEW_PENDING' if matches else 'EVIDENCE_GAP',
                          'comparison_inference': row['comparison_inference'] if row else None,
                          'limits_and_differences': row['limits_and_differences'] if row else '没有文献对照',
                          'semantic_support_verified': False})
    return {'normalized-sources': {'documents': sources, 'network_calls': 0},
            'source-evidence': {'documents': [{k: v for k, v in doc.items() if k != 'text'} for doc in sources], 'missing_document_ids': sorted(set(known) - seen),
                                'source_authenticity_verified': False, 'semantic_support_verified': False},
            'feature-chart': {'rows': chart, 'scope': 'candidate features, not legal claim construction',
                              'novelty': 'NOT_DETERMINED', 'release_ready': False}}


def render_chart(chart):
    lines = ['# 技术特征与公开文献对照', '', '引文由程序按所选行提取；来源真实性与语义支持待复核。', '']
    for row in chart['rows']:
        lines += [f"## {plain(row['fact_id'])} · {plain(row['publication_number'] or '未映射')}", '',
                  plain(row['feature']), '', f"状态：{row['status']}", '']
        for citation in row['citations']:
            lines += [f"来源：{plain(citation['source_url'])}；行 {citation['line_start']}–{citation['line_end']}",
                      '', plain(citation['quote']), '']
        lines += [f"导入分析：{plain(row['comparison_inference'] or '待补充')}", '',
                  f"差异与缺口：{plain(row['limits_and_differences'])}", '']
    return '\n'.join(lines)
