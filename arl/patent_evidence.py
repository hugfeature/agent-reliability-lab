"""Verify citations against bounded local snapshots, not against the live website."""

import hashlib
import json
from pathlib import Path

from .contracts import require
from .input import load_json


def record_digest(record):
    raw = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def verify_bundle(bundle_path, record):
    bundle_path = Path(bundle_path)
    bundle = load_json(bundle_path)
    require(isinstance(bundle, dict) and bundle.get('schema_version') == '1', 'invalid evidence bundle')
    require(bundle.get('search_record_sha256') == record_digest(record), 'evidence belongs to another search version')
    documents = bundle.get('documents')
    require(isinstance(documents, list) and 1 <= len(documents) <= 100, '1..100 source snapshots required')
    known = {row['id']: row for row in record['results']}
    seen, verified, snapshots = set(), [], []
    total = 0
    base = bundle_path.parent.resolve()
    for document in documents:
        require(isinstance(document, dict), 'snapshot must be an object')
        ident = document.get('document_id')
        require(isinstance(ident, str) and ident in known and ident not in seen, 'unknown or duplicate source id')
        seen.add(ident)
        source = known[ident]
        require(document.get('source_url') == source['url'], 'snapshot source URL differs from search record')
        require(document.get('scope') in {'excerpt', 'full_text'}, 'snapshot scope required')
        require(document.get('provenance') == 'manually_supplied', 'unsupported provenance assertion')
        relative = document.get('snapshot_path')
        require(isinstance(relative, str) and relative and not Path(relative).is_absolute(), 'relative snapshot path required')
        path = (base / relative).resolve()
        require(path.is_relative_to(base), 'snapshot path escapes bundle directory')
        with path.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
        total += len(raw)
        require(len(raw) <= 1024 * 1024 and total <= 4 * 1024 * 1024, 'snapshot byte budget exceeded')
        digest = hashlib.sha256(raw).hexdigest()
        require(document.get('sha256') == digest, 'snapshot hash mismatch')
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        require(text.strip() and '\x00' not in text, 'invalid snapshot text')
        lines = text.splitlines()
        citations = document.get('citations')
        require(isinstance(citations, list) and 1 <= len(citations) <= 100, '1..100 citations required')
        mapped = set()
        for citation in citations:
            require(isinstance(citation, dict), 'citation must be an object')
            first, last, quote = (citation.get(k) for k in ('line_start', 'line_end', 'quote'))
            require(type(first) is int and type(last) is int and 1 <= first <= last <= len(lines), 'invalid citation line range')
            require(isinstance(quote, str) and quote.strip() and len(quote) <= 10000, 'bounded nonempty quote required')
            require(quote in '\n'.join(lines[first - 1:last]), 'quotation not found in cited snapshot lines')
            refs = citation.get('fact_ids')
            require(isinstance(refs, list) and refs and all(isinstance(ref, str) and ref in source['fact_ids'] for ref in refs)
                    and len(set(refs)) == len(refs), 'citation references unmapped fact')
            mapped.update(refs)
        verified.append({'document_id': ident, 'status': 'LOCAL_QUOTE_MATCHED', 'snapshot_sha256': digest,
                         'scope': document['scope'], 'citations': citations,
                         'uncited_fact_ids': sorted(set(source['fact_ids']) - mapped),
                         'source_authenticity_verified': False, 'semantic_support_verified': False})
        snapshots.append({'document_id': ident, 'source_url': source['url'], 'scope': document['scope'],
                          'raw_sha256': digest, 'normalized_text': text})
    return {'source-evidence': {'search_record_sha256': record_digest(record), 'documents': verified,
                               'missing_document_ids': sorted(set(known) - seen),
                               'network_calls': 0, 'source_authenticity_verified': False,
                               'semantic_support_verified': False},
            'source-snapshots': {'normalization': 'UTF-8 BOM stripped; CRLF/CR to LF', 'documents': snapshots}}
