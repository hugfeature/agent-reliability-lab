"""Platform-side recording and strict, bounded evidence loading."""
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..contracts import require
from ..input import parse_json


def bounded(path, limit=4 * 1024 * 1024):
    require(path.is_file() and not path.is_symlink(), "missing or unsafe evidence file")
    with path.open('rb') as f:
        data = f.read(limit+1)
    require(len(data) <= limit, 'evidence exceeds byte budget')
    return data


def string(x):
    return isinstance(x, str) and bool(x.strip())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(x):
    return (json.dumps(x, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n").encode()


def scope_fingerprint(plan):
    """The run identity is assigned after registration. All other frozen fields are bound."""
    return digest(encode({key: value for key, value in plan.items() if key != 'run_id'}))


def route(url, origin):
    """Match the entire path. Preserve hash routes. Never collapse an unknown origin."""
    if not string(url) or '\\' in url or any(c.isspace() for c in url):
        return None
    u = urlsplit(url)
    if u.scheme + '://' + u.netloc != origin or u.username is not None:
        return None
    key = u.path or '/'
    if u.fragment.startswith('/'):
        key += '#' + u.fragment.split('?', 1)[0]
    return key


def matches(pattern, path):
    if not path:
        return False
    pat = '/'.join('[^/#?]+' if re.fullmatch(r':[A-Za-z_]\w*', s) else re.escape(s)
                   for s in pattern.split('/'))
    return bool(re.fullmatch(pat, path))


def validate(plan):
    require(plan['mode'] in ('fixture', 'chromium'), '只接受隔离实验数据')
    for k in ('run_id', 'env', 'build', 'role', 'origin'):
        require(string(plan[k]), '缺少 ' + k)
    origin = plan['origin']
    require(urlsplit(origin).scheme in ('http', 'https') and urlsplit(origin).hostname
            and route(origin, origin) == '/', 'origin 应为协议和实际主机，可含端口')
    require(plan.get('data_origin') == 'synthetic' and urlsplit(origin).hostname.endswith('.invalid'),
            'only synthetic .invalid origins are allowed')
    pages = plan['pages']
    require(isinstance(pages, list) and 1 <= len(pages) <= 50, 'invalid page inventory')
    if 'page_ids' in plan:
        ids = plan['page_ids']
        require(isinstance(ids, list) and all(string(x) for x in ids)
                and len(ids) == len(pages) and set(ids) == {p['id'] for p in pages},
                'source inventory differs from the reviewed page list')
    else:
        require(len(pages) == 10, '试点必须提前固定 10 页，不能按访问结果调分母')
    for p in pages:
        for k in ('id', 'name', 'source', 'route', 'anchor'):
            require(string(p[k]), '页面缺少 ' + k)
        require(p['route'].startswith('/') and '?' not in p['route'], '需先核实页面路由')
        for op in p.get('operations', []):
            require(op['event'] in ('click', 'input', 'select', 'submit'), '操作类型未知')
            require(all(string(op[k]) for k in ('selector', 'method', 'endpoint', 'action_key', 'source'))
                    and op['endpoint'].startswith('/'), '缺少操作映射')
            if 'check' in op:
                c = op['check']
                require(c['via'] in ('db','query','ui') and string(c['field'])
                        and string(c['object_ref']) and string(c['source'])
                        and 'expected' in c, '缺少可独立回查的标量规则')
                if c['expected'] is None:
                    require(string(c.get('unknown_reason')), 'unknown expectation requires a reason')
                else:
                    require(type(c['expected']) in (str, int, bool) and 'unknown_reason' not in c,
                            'expected value must be an unambiguous scalar')
        keys = [o['action_key'] for o in p.get('operations', [])]
        if 'page_ids' in plan:
            controls = p.get('controls')
            require(isinstance(controls, list) and controls and len(set(controls)) == len(controls)
                    and set(keys) == set(controls)
                    and all(op.get('page') == p['id'] and op.get('check')
                            and op['selector'] == op['action_key'] for op in p['operations']),
                    'source actions differ from the reviewed operation inventory')
        # Every operation must have a stable ID within a page.
        require(len(keys) == len(set(keys)), '重复操作规则')
    for k in ('id', 'anchor'):
        require(len({p[k] for p in pages}) == len(pages), '页面 ' + k + ' 重复')
    paths = [re.sub(r'(?<=/):[A-Za-z_]\w*(?=/|$)', ':id', p['route']) for p in pages]
    require(len(set(paths)) == len(pages), '等价路由重复，需要先消歧')
    return plan


class Recorder:
    """Call only in the trusted platform process. No browser control or report input."""
    def __init__(self, plan, control, raw):
        validate(plan)
        self.control, self.raw = Path(control), Path(raw)
        require(self.control.resolve() != self.raw.resolve(), '控制记录和采证目录需分开')
        self.control.mkdir(parents=True, exist_ok=False)
        self.raw.mkdir(parents=True, exist_ok=False)
        (self.raw/'shots').mkdir()
        (self.raw/'checks').mkdir()
        data = encode(plan)
        (self.control/'plan.json').write_bytes(data)
        self.info = dict(run_id=plan['run_id'], plan_sha256=digest(data), start_ms=self.now())
        self.fp = (self.raw/'events.jsonl').open('xb')
        self.h = hashlib.sha256()
        self.n = 0

    @staticmethod
    def now():
        return time.time_ns() // 1_000_000

    def record(self, kind, tab, visit, *, png=None, **fields):
        require(not self.fp.closed, '本轮已结束')
        if kind == 'observe':
            # The platform passes the original, redacted readback projection directly.
            projection = fields.pop('projection', None)
            if projection is not None:
                payload = encode(projection)
                fields['evidence_ref'] = digest(payload)
                dest = self.raw/'checks'/(fields['evidence_ref']+'.json')
                if not dest.exists():
                    with dest.open('xb') as out:
                        out.write(payload)
        if png is not None:
            key = digest(png)
            path = self.raw/'shots'/(key+'.png')
            if not path.exists():
                with path.open('xb') as out:
                    out.write(png)
            fields['shot'] = key
        row = dict(fields, kind=kind, tab=tab, visit=visit, run_id=self.info['run_id'],
                   seq=self.n+1, at_ms=fields.get('at_ms', self.now()))
        data = encode(row)
        self.fp.write(data)
        self.fp.flush()
        self.h.update(data)
        self.n += 1
        return self.n

    def finish(self, *, complete):
        require(not self.fp.closed and type(complete) is bool, '回执重复或未说明采集完整性')
        self.fp.close()
        receipt = dict(self.info, end_ms=self.now(), count=self.n,
                       events_sha256=self.h.hexdigest(), complete=complete)
        payload = encode(receipt)
        with (self.control/'receipt.json').open('xb') as out:
            out.write(payload)
        return digest(payload)


def load(control, raw, run_id, receipt_sha256=None):
    for d in (control, raw, raw/'shots', raw/'checks'):
        require(d.is_dir() and not d.is_symlink(), 'invalid evidence directory')
    plan_bytes = bounded(control/'plan.json', 1024*1024)
    receipt = bounded(control/'receipt.json', 8192)
    require(receipt_sha256 is None or digest(receipt) == receipt_sha256,
            'receipt differs from the externally retained digest')
    rec = parse_json(receipt.decode())
    require(digest(plan_bytes) == rec['plan_sha256'], '清单已变动')
    plan = validate(parse_json(plan_bytes.decode()))
    require(plan['run_id'] == run_id == rec['run_id'], '运行 ID 不符')
    require(rec['complete'] is True, '采集不完整，不能把未观察到当成未访问')
    if plan['mode'] == 'chromium':
        end = bounded(raw/'browser-end.json', 8192)
        require(digest(end) == rec.get('browser_end_sha256'), 'browser receipt is missing or changed')
        browser = parse_json(end.decode())
        journal = bounded(raw/'browser.jsonl')
        require(browser['run_id'] == run_id and browser['count'] == rec['count']
                and digest(journal) == browser['sha256'], 'browser journal is missing or changed')
    blob = bounded(raw/'events.jsonl')
    require(digest(blob) == rec['events_sha256'], '事件流完整性校验失败')
    require(blob.endswith(b'\n') and blob.count(b'\n') <= 1000, 'event count exceeds budget')
    rows = [parse_json(line.decode()) for line in blob.splitlines()]
    require(type(rec['count']) is int and len(rows) == rec['count'] > 0, '事件数量不符或空采集')
    require(type(rec['start_ms']) is int and type(rec['end_ms']) is int, 'invalid receipt times')
    prev = rec['start_ms']
    for i, e in enumerate(rows, 1):
        require(type(e['at_ms']) is int and type(e['seq']) is int and e['run_id'] == run_id and e['seq'] == i and prev <= e['at_ms'] <= rec['end_ms']
                and string(e['tab']) and string(e['visit']), '事件串轮、时序或归属异常')
        for k in ('action_seq', 'request_seq'):
            if e.get(k) is not None:
                require(type(e[k]) is int and 0 < e[k] < i, '事件关联越界')
        require(e['kind'] in {'nav','view','action','request','response','observe','error'}, '未知事件')
        prev = e['at_ms']
    return plan, rows


def picture(raw, key):
    if not string(key) or not re.fullmatch('[0-9a-f]{64}', key):
        return False
    path = raw/'shots'/(key+'.png')
    if path.is_symlink() or not path.is_file():
        return False
    content = bounded(path, 2*1024*1024)
    return (content.startswith(b'\x89PNG\r\n\x1a\n') and content.endswith(b'IEND\xaeB\x60\x82')
            and digest(content) == key)


def readback_ok(raw, event):
    key = event.get('evidence_ref')
    if not string(key) or not re.fullmatch('[0-9a-f]{64}', key):
        return False
    path = raw/'checks'/(key+'.json')
    if path.is_symlink() or not path.is_file():
        return False
    data = bounded(path, 65536)
    if digest(data) != key:
        return False
    obj = parse_json(data.decode())
    return isinstance(obj, dict) and all(k in event and k in obj and type(event[k]) is type(obj[k])
        and event[k] == obj[k] for k in ('run_id','request_seq','object_ref','field','value','via'))
