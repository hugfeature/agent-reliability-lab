"""Single-shot search handoff and public publication retrieval; no agent loop."""
import hashlib
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .contracts import require, validate_envelope
from .input import parse_json
from .patent_sources import publication_number

MAX_BODY = 2 * 1024 * 1024


def prepare(task_json, queries):
    require(isinstance(task_json, str), 'candidate contents required')
    task = parse_json(task_json)
    validate_envelope(task)
    require(task.get('domain') == 'patent' and isinstance(task.get('casefile'), dict), 'patent casefile required')
    require(isinstance(queries, list) and 1 <= len(queries) <= 10 and
            all(isinstance(q, str) and q.strip() and len(q) <= 200 for q in queries), '1..10 bounded queries required')
    return {'schema_version': '1', 'status': 'PLANNED', 'execution_owner': 'project',
            'candidate_sha256': hashlib.sha256(task_json.encode('utf-8')).hexdigest(),
            'queries': [{'query': q.strip(), 'official_entry': 'http://epub.cnipa.gov.cn/',
                         'official_action': '在检索框输入关键词或公开号；记录实际结果或访问失败',
                         'fallback_query': 'site:patents.google.com/patent/CN ' + q.strip(),
                         'fallback_url': 'https://patents.google.com/?q=' + quote(q.strip()) + '&country=CN'} for q in queries],
            'rules': ['官方检索由外部浏览器执行；无法访问、登录或验证码不能记为零命中。',
                      '公开镜像必须标明来源；搜索摘要仅用于发现，需读取正文后才能选引文。',
                      '模型只选择文献ID、行号和特征ID；引文由程序提取。',
                      '材料只用独立模拟数据；不发送公司材料。'],
            'network_calls': 0, 'release_ready': False}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PatentHTML(HTMLParser):
    """Read explicit Google Patents body sections; never treat navigation as evidence."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.depth = None
        self.parts = []
        self.metadata = {}
        self.publications = []
        self.publication_depth = None
        self.publication_parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta':
            if attrs.get('name') in {'DC.date', 'DC.title', 'citation_pdf_url', 'citation_patent_publication_number'}:
                self.metadata.setdefault(attrs['name'], []).append(attrs.get('content', ''))
            return
        if tag in {'br', 'hr', 'img', 'input', 'link', 'source', 'wbr'}:
            if tag == 'br' and self.depth is not None:
                self.parts.append('\n')
            return
        self.stack.append(tag)
        if tag == 'dd' and attrs.get('itemprop') == 'publicationNumber':
            self.publication_depth = len(self.stack)
            self.publication_parts = []
        if attrs.get('itemprop') in {'abstract', 'description', 'claims'} and self.depth is None:
            self.depth = len(self.stack)
            self.parts.append('\n')
        if self.depth is not None and tag in {'p', 'div', 'section', 'claim-text'}:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag not in self.stack:
            return
        index = len(self.stack) - 1 - self.stack[::-1].index(tag)
        if self.publication_depth is not None and index < self.publication_depth:
            self.publications.append(''.join(self.publication_parts))
            self.publication_depth = None
        if self.depth is not None and index < self.depth:
            self.depth = None
            self.parts.append('\n')
        self.stack = self.stack[:index]

    def handle_data(self, data):
        if self.publication_depth is not None:
            self.publication_parts.append(data)
        if self.depth is not None and not any(x in {'script', 'style'} for x in self.stack):
            self.parts.append(data)

    def text(self):
        return '\n'.join(line for raw in ''.join(self.parts).splitlines()
                         if (line := re.sub(r'\s+', ' ', raw).strip()))


def fetch_publication(number, language='zh', *, opener=None):
    number = publication_number(number)
    require(language in {'zh', 'en'}, 'unsupported language')
    url = f'https://patents.google.com/patent/{number}/{language}'
    result = {'schema_version': '1', 'publication_number': number, 'source_url': url,
              'provider': 'google_patents', 'official_verification': 'NOT_PERFORMED',
              'accessed_at': datetime.now(timezone.utc).isoformat(), 'network_calls': 1,
              'release_ready': False, 'source_authenticity_verified': False}
    try:
        client = opener or build_opener(NoRedirect())
        with client.open(Request(url, headers={'User-Agent': 'agent-reliability-lab/0.1 public-patent-reader',
                                               'Accept': 'text/html'}), timeout=15) as response:
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                return {**result, 'status': 'UNAVAILABLE', 'reason': 'RESPONSE_TOO_LARGE'}
            if response.headers.get_content_type() != 'text/html':
                return {**result, 'status': 'UNAVAILABLE', 'reason': 'UNSUPPORTED_CONTENT_TYPE'}
            parser = PatentHTML()
            parser.feed(raw.decode('utf-8'))
            # Explicit publication metadata is required, not a number found in related citations.
            identifiers = parser.publications + parser.metadata.get('citation_patent_publication_number', [])
            if number not in [re.sub(r'\s+', '', x).upper() for x in identifiers]:
                return {**result, 'status': 'UNAVAILABLE', 'reason': 'PUBLICATION_ID_NOT_CONFIRMED'}
            body = parser.text()
            if not body:
                return {**result, 'status': 'UNAVAILABLE', 'reason': 'NO_PATENT_BODY'}
            return {**result, 'status': 'FETCHED_LIMITED', 'scope': 'excerpt',
                    'scope_note': 'Extracted HTML abstract/description/claims; completeness not certified.',
                    'text': body, 'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                    'response_sha256': hashlib.sha256(raw).hexdigest(),
                    'line_count': len(body.splitlines()), 'metadata': parser.metadata,
                    'semantic_support_verified': False}
    except HTTPError as exc:
        return {**result, 'status': 'UNAVAILABLE', 'reason': f'HTTP_{exc.code}'}
    except (URLError, TimeoutError, OSError, UnicodeError):
        return {**result, 'status': 'UNAVAILABLE', 'reason': 'NETWORK_OR_ENCODING_ERROR'}


def import_observations(task_json, observations_json, policy='direct'):
    """Normalize inspected host results, generate bindings, then use domain review."""
    import json
    from .patent_capability import evaluate
    from .patent_evidence import record_digest
    from .patent_research import iso_date, validate_record
    task = parse_json(task_json)
    validate_envelope(task)
    require(task.get('domain') == 'patent' and isinstance(task.get('casefile'), dict), 'patent casefile required')
    observations = parse_json(observations_json)
    require(isinstance(observations, dict) and observations.get('schema_version') == '1', 'invalid observations')
    digest = hashlib.sha256(task_json.encode('utf-8')).hexdigest()
    require(observations.get('candidate_sha256') == digest, 'observations belong to another candidate')
    searched = observations.get('searched_on')
    iso_date(searched)
    queries = observations.get('queries')
    require(isinstance(queries, list) and 1 <= len(queries) <= 100, 'query attempts required')
    for q in queries:
        require(isinstance(q, dict) and q.get('engine') in {'cnipa_epub', 'public_web', 'google_patents'},
                'supported search engine required')
        require(isinstance(q.get('query'), str) and 0 < len(q['query'].strip()) <= 1000, 'query required')
        require(q.get('outcome') in {'RELEVANT_RESULTS', 'NO_RESULTS', 'ACCESS_FAILED', 'LOW_RELEVANCE'},
                'explicit query outcome required')
        count = q.get('total_hits')
        require(count is None or (type(count) is int and count >= 0), 'invalid query count')
        require(q['outcome'] != 'ACCESS_FAILED' or count is None, 'failed search count must remain unknown')
        require(q['outcome'] != 'NO_RESULTS' or count == 0, 'zero-hit result needs explicit zero count')
    rows = observations.get('results')
    require(isinstance(rows, list) and len(rows) <= 100, 'bounded results required')
    if not rows:
        require(policy in {'direct', 'strict'}, 'unsupported policy')
        return {'schema_version': '1', 'status': 'NO_INSPECTED_DOCUMENTS', 'queries': queries,
                'execution_owner': 'project', 'release_ready': False,
                'novelty': 'NOT_DETERMINED', 'patentability': 'NOT_ASSESSED'}
    results, documents = [], []
    keys = ('id', 'title', 'publication_date', 'url', 'accessed_on', 'evidence_locator',
            'summary', 'comparison_inference', 'limits_and_differences', 'fact_ids')
    for row in rows:
        require(isinstance(row, dict) and all(k in row for k in keys), 'incomplete inspected publication')
        number = publication_number(row.get('publication_number'))
        results.append({**{k: row[k] for k in keys}, 'publication_number': number,
                        'jurisdiction': number[:2], 'legal_status': 'NOT_VERIFIED'})
        text = row.get('text')
        require(isinstance(text, str), 'inspected body text required; snippets are discovery only')
        documents.append({'document_id': row['id'], 'source_url': row['url'], 'text': text,
                          'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                          'scope': row.get('scope'), 'selections': row.get('selections')})
    record = {'schema_version': '1', 'record_type': 'manual_public_patent_search',
              'searched_on': searched, 'timezone': 'Asia/Shanghai', 'candidate_sha256': digest,
              'candidate_origin': 'synthetic', 'evidence_origin': 'public_patent_publications',
              'status': 'EXECUTED_LIMITED', 'search_method': 'External browser/search observations; program-normalized import',
              'queries': queries, 'results': results, 'selected_document_count': len(results),
              'novelty': 'NOT_DETERMINED', 'patentability': 'NOT_ASSESSED', 'release_ready': False,
              'limitations': ['外部提供的有限检索与正文快照，来源真实性及完整性尚未独立核验。',
                              '引文行号匹配不证明语义支持；检索数量不代表穷尽结果。',
                              '未判定法律上的现有技术资格、法律状态或授权前景。']}
    validate_record(record, task, digest)
    packet = {'schema_version': '1', 'search_record_sha256': record_digest(record), 'documents': documents}
    result = evaluate(task_json, policy, json.dumps(record, ensure_ascii=False),
                      json.dumps(packet, ensure_ascii=False))
    result['artifacts']['source-packet'] = packet
    return result
