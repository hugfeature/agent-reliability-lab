"""Small, conservative source adapters. Unsupported writes remain in the inventory."""

import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from io import BytesIO

from ..contracts import require
from ..input import parse_json

PARSER = 'locks-ir-3'
PRD = {'.md', '.markdown', '.txt', '.csv', '.tsv', '.docx', '.rst', '.jsonl'}
WEB = {'.ts', '.tsx', '.jsx', '.js', '.vue', '.html'}
BACK = {'.sql', '.xml', '.java', '.kt', '.py', '.cs', '.go', '.js', '.ts'}
TOKEN = r'(?:version|row_version|rowVersion|lock_version|etag|If-Match)'
CUE = re.compile(r'乐观锁|版本号?|冲突|覆盖|并发|过期|optimistic|if-match|etag|stale', re.I)
IGNORE = re.compile(r'允许(?:直接)?覆盖|last.write.wins', re.I)
REJECT = re.compile(r'禁止覆盖|拒绝(?:保存|修改|更新|提交|过期)|必须校验版本|不得覆盖|reject stale', re.I)
WRITE = re.compile(
    r'\b(?P<op>update|delete\s+from)\s+(?P<table>[\w."`]+)(?:\s+\w+)?\s+(?:set|where)\b',
    re.I)
ORM = re.compile(r'\.(update(?:ById|All|BatchById)?|save(?:All|AndFlush)?|delete(?:ById|All)?|'
                 r'executeUpdate|saveOrUpdate|merge|remove)\s*\(', re.I)
OPAQUE = re.compile(r'\b(?:UPDATE|DELETE\s+FROM|MERGE\s+INTO|REPLACE\s+INTO|INSERT\s+INTO)\b', re.I)
BIND = r'(?:[:@]\w+|[#$]\{[\w., =]+\}|\?)'
COLUMN = r'(?:\w+\.)?' + TOKEN + r'\b'
SKIP = {'node_modules', 'vendor', 'dist', 'target', 'build', '__pycache__', 'runs'}


def decode(data, ext):
    if ext != '.docx':
        text = data.decode('utf-8-sig')
        require('\0' not in text, 'binary input')
        return text
    # Paragraph numbers include paragraphs in table cells, in XML document order.
    with ZipFile(BytesIO(data)) as z:
        with z.open('word/document.xml') as f:
            xml = f.read(8_000_001)
    require(len(xml) <= 8_000_000 and b'<!DOCTYPE' not in xml.upper()
            and b'<!ENTITY' not in xml.upper() and b'\0' not in xml, 'unsupported Word XML')
    root = ElementTree.fromstring(xml)
    return '\n'.join(''.join(n.text or '' for n in p.findall('.//{*}t'))
                     for p in root.findall('.//{*}p'))


DECODE_ERRORS = (ValueError, KeyError, BadZipFile, ElementTree.ParseError, RuntimeError, OSError, EOFError)


def matches(text, vocab):
    lower = text.casefold()
    return [key for key, values in vocab.items()
            if any(term.casefold() in lower for term in [key, *values])]


def expectation(line):
    if not CUE.search(line):
        return 'unspecified'
    reject, allow = bool(REJECT.search(line)), bool(IGNORE.search(line))
    if re.search(r'不允许(?:直接)?覆盖|禁止(?:直接)?覆盖', line):
        reject, allow = True, False
    if reject and allow:
        return 'conflicting'
    return 'reject' if reject else 'allow' if allow else 'mentioned'


def segments(path, text, cfg, kind):
    """Heading/path fallback only when unambiguous. Do not join unrelated objects."""
    title = matches(path.stem, cfg['objects'])
    context = title
    for no, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith(('//', '<!--')):
            continue
        if line.startswith('#') or (no == 1 and kind == 'prd'):
            context = matches(line, cfg['objects']) or title
        objects = matches(line, cfg['objects']) or context
        actions = matches(line, cfg['actions']) or matches(path.stem, cfg['actions'])
        if kind == 'web' and not re.search(
                r'\b(post|put|patch|delete|fetch|submit|save|version|rowVersion|etag|conflict)\b|'
                r'if-match|冲突|过期', line, re.I):
            continue
        if not actions and not CUE.search(line) and kind == 'prd':
            continue
        yield {'line': no, 'objects': objects, 'actions': actions, 'excerpt': line.strip()[:400],
               'truncated': len(line.strip()) > 400, 'expect': expectation(line),
               'token_hint': bool(re.search(TOKEN, line, re.I)),
               'request_hint': bool(re.search(r'\b(post|put|patch|delete|fetch|submit|save)\b', line, re.I))}


def sql_signals(statement):
    parts = re.split(r'\bwhere\b', statement, maxsplit=1, flags=re.I)
    assignment, predicate = parts[0], parts[-1] if len(parts) == 2 else ''
    # Presence is a hint only. Parameters may have been replaced with a fresh read.
    guard = bool(re.search(r'\b' + COLUMN + r'\s*=\s*' + BIND, predicate, re.I))
    bump = bool(re.search(r'\b' + COLUMN + r'\s*=\s*' + COLUMN + r'\s*\+\s*1\b',
                          assignment, re.I))
    delta = re.search(r'\b(\w+)\s*=\s*\1\s*-\s*(' + BIND + ')', assignment, re.I)
    guarded_delta = bool(delta and delta[2] != '?' and re.search(
        r'\b' + re.escape(delta[1]) + r'\s*>=\s*' + re.escape(delta[2]) + r'(?!\w)', predicate, re.I))
    state = bool(re.search(r"\b(status|state)\s*=", predicate, re.I))
    complex_sql = bool(re.search(r'\bor\b|\bselect\b|<|\$\{|\bcase\b|\bnot\b', predicate, re.I))
    fields = re.findall(r'(?:\bset\s+|,\s*)(\w+)\s*=', assignment, re.I)
    return {'guard': guard, 'bump': bump, 'delta': guarded_delta, 'state': state,
            'complex': complex_sql, 'fields': fields}


def caller_hints(lines, no, orm):
    """Nearby lines are review leads, not a proven call graph."""
    window = lines[max(0, no - 9):min(len(lines), no + 5)]
    clues = []
    for number, line in enumerate(window, max(1, no - 8)):
        for key, pattern in (
            ('TOKEN_RELOAD', r'(?:setVersion\s*\(|version\s*[:=])\s*(latest|current|fresh|existing|dbRecord)\s*\.'),
            ('EMPTY_CATCH', r'catch\s*\([^)]*(?:Optimistic|Stale)[^)]*\)\s*\{\s*\}'),
            ('RETRY_HINT', r'@Retryable|\bretry\s*\('),
            ('ROW_COUNT_HINT', r'\b(rows|affected|updated|count)\s*(?:==|<=|!=)\s*[01]'),
        ):
            if re.search(pattern, line, re.I):
                clues.append({'line': number, 'signal': key, 'excerpt': line.strip()[:240]})
    if orm[1].lower().startswith('update') and re.fullmatch(
            r'\s*[\w.]+\.update\w*\(.*\)\s*;\s*', lines[no - 1]):
        clues.append({'line': no, 'signal': 'UNCHECKED_RETURN', 'excerpt': lines[no - 1].strip()[:240]})
    return clues


def writes(path, text, cfg):
    # Blank comments without disturbing line coordinates. This is not a SQL/Java parser.
    text = re.sub(r'/\*.*?\*/|<!--.*?-->|//[^\n]*|--[^\n]*',
                  lambda m: re.sub(r'[^\n]', ' ', m[0]), text, flags=re.S)
    lines = text.splitlines()
    seen = set()
    no, previous = 1, 0
    for m in WRITE.finditer(text):
        no += text.count('\n', previous, m.start())
        previous = m.start()
        seen.add(no)
        raw = re.split(r';|</(?:update|delete)>|"""', text[m.start():m.start()+4097],
                       maxsplit=1, flags=re.I)[0].strip()
        table = m['table'].split('.')[-1].strip('"`')
        objects = [k for k, names in cfg['objects'].items()
                   if table.casefold() in {n.casefold() for n in [k, *names]}]
        action = matches(path.stem, cfg['actions'])
        if path.suffix.lower() == '.xml':
            tag = re.findall(r'<(?:update|delete)\s+[^>]*id=["\x27]([\w.]+)', text[:m.start()], re.I)
            if tag:
                action = matches(tag[-1], cfg['actions']) or action
        yield {'line': no, 'objects': objects, 'actions': action, 'table': table,
               'type': 'delete' if m['op'].lower().startswith('delete') else 'update',
               'sql': raw, 'signals': sql_signals(raw), 'truncated': len(raw) > 4096}
    for no, line in enumerate(lines, 1):
        if no in seen or line.strip().lower().startswith(('<update ', '<delete ', '</')):
            continue
        orm = ORM.search(line)
        if orm or OPAQUE.search(line):
            yield {'line': no, 'objects': matches(line, cfg['objects']) or matches(path.stem, cfg['objects']),
                   'actions': matches(path.stem, cfg['actions']) or matches(line, cfg['actions']),
                   'type': 'orm' if orm else 'opaque', 'excerpt': line.strip()[:400],
                   'caller_hints': caller_hints(lines, no, orm) if orm else [],
                   'truncated': len(line.strip()) > 400}


def imported_fragments(text, cfg):
    """Bridge for an existing single-document extractor. Never trust its conclusion."""
    for no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        r = parse_json(line)
        require(isinstance(r, dict) and set(r) == {'object', 'action', 'location', 'quote'}
                and all(isinstance(v, str) and v.strip() for v in r.values())
                and r['object'] in cfg['objects'] and r['action'] in cfg['actions']
                and len(r['location']) <= 300, 'invalid PRD interchange record')
        yield {'line': no, 'objects': [r['object']], 'actions': [r['action']],
               'excerpt': r['quote'][:400], 'truncated': len(r['quote']) > 400,
               'location': r['location'], 'expect': expectation(r['quote']), 'token_hint': False}


def extract(path, raw, kind, cfg):
    ext = path.suffix.lower()
    if kind == 'shared':
        return [], None
    if ext not in {'prd': PRD, 'web': WEB, 'back': BACK}[kind]:
        return [], 'unsupported_format'
    try:
        text = decode(raw, ext)
        if ext == '.jsonl':
            items = list(imported_fragments(text, cfg))
            return items, None if items else 'empty_interchange'
    except DECODE_ERRORS:
        return [], 'decode_failed'
    items = list(writes(path, text, cfg) if kind == 'back' else segments(path, text, cfg, kind))
    return items, None if items or kind != 'prd' else 'no_recognized_prd_fragment'
