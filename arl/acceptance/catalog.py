"""Bounded public demonstration, independent of the synthetic UI ledger."""
import re
import shutil
from pathlib import Path

from ..browser.process import bounded_process
from ..contracts import Finding, InputError, require
from ..input import parse_json
from .ledger import bounded, digest, encode, picture, string

ORIGIN = 'https://books.toscrape.com'
NAMES = ['Travel', 'Mystery', 'Historical Fiction', 'Sequential Art', 'Classics',
         'Philosophy', 'Romance', 'Womens Fiction', 'Fiction', 'Childrens']
MENU = [[label, f"{ORIGIN}/catalogue/category/books/{label.lower().replace(' ', '-')}_{i}/index.html"]
        for i, label in enumerate(NAMES, 2)]
STEPS = [0, 1, 4, 0]
ITEM = re.compile(re.escape(ORIGIN) + r'/catalogue/[a-z0-9-]+_\d+/index\.html')


def plan(run_id, mode):
    return dict(run_id=run_id, mode=mode, menu=MENU, steps=STEPS)


def evaluate(data, run_id, mode, valid_picture):
    require(data['mode'] == mode and data['run_id'] == run_id, 'wrong source or run')
    require(data['menu'] == MENU and valid_picture(data['homeShot']), 'unverified menu')
    visits, requests = data['visits'], data['log']
    require(isinstance(visits, list) and len(visits) == len(STEPS) and
            isinstance(requests, list) and len(requests) == len(STEPS) + 1,
            'incomplete observation')
    require(all(q['method'] == 'GET' and type(q['status']) is int and q['status'] == 200
                for q in requests), 'missing successful navigation')
    seen, owners = set(), {data['homeShot']: 'home'}
    for index, item, request in zip(STEPS, visits, requests):
        label, url = MENU[index]
        require(request['url'] == url and item['heading'] == label and
                type(item['cards']) is int and item['cards'] > 0, 'wrong category or empty page')
        key = item['shot']
        require(valid_picture(key) and owners.setdefault(key, label) == label,
                'missing or reused screenshot')
        seen.add(label)
    before, after = data['listing'], data['detail']
    require(valid_picture(after['shot']) and after['shot'] not in owners, 'unverified detail view')
    require(ITEM.fullmatch(before['url']) and before['url'] == requests[-1]['url'] == after['url']
            and string(before['title']) and before['title'] == after['title'],
            'detail does not identify the selected book')
    require(all(re.fullmatch(r'£\d+\.\d{2}', v['amount']) for v in (before, after)),
            'missing or ambiguous price')
    return dict(run_id=run_id, source=mode, unit='catalogue_category', visits=len(visits),
                visited=len(seen), denominator=len(MENU), missing=[x for x in NAMES if x not in seen],
                listing=before['amount'], detail=after['amount'], match=before['amount'] == after['amount'],
                evidence_level='UI_CROSS_VIEW', backend_verified=False, isolation_verified=False,
                business_complete=None)


def read_bundle(root, run_id, pin, mode):
    require(all(p.is_dir() and not p.is_symlink() for p in (root, root/'shots')), 'invalid bundle')
    record = bounded(root/'observation.json', 65536)
    expected = encode(plan(run_id, mode))
    require(bounded(root/'plan.json', 8192) == expected and digest(expected + record) == pin,
            'catalogue scope or observations changed')
    try:
        return evaluate(parse_json(record.decode()), run_id, mode, lambda key: picture(root, key))
    except (KeyError, IndexError, AttributeError, TypeError, UnicodeError):
        raise InputError('malformed catalogue evidence') from None


def execute(out, policy, *, allow_network=False, replay=None, run_id=None, receipt_sha256=None):
    from ..runtime import run
    require((allow_network is True and replay is None and run_id is receipt_sha256 is None)
            or (allow_network is False and replay is not None and string(run_id) and string(receipt_sha256)),
            'choose explicit network access or an offline replay with original ID and receipt')
    if replay is not None:
        require(not Path(out).resolve().is_relative_to(Path(replay).resolve()), 'keep original evidence read-only')
    task = dict(schema_version='1', domain='ui', backend='catalog', data_origin='public_demo',
                task_id='catalog-live' if allow_network else 'catalog-replay')

    def capture(state):
        root = state.output_dir/'raw'
        root.mkdir()
        scope = encode(plan(state.run_id, 'public'))
        (root/'plan.json').write_bytes(scope)
        node = shutil.which('node')
        worker = Path(__file__).resolve().parents[1]/'browser/catalog.cjs'
        require(node, 'Node.js is required')
        code = bounded_process([node, str(worker), '--allow-network', str(root)],
                               timeout=policy.max_seconds)
        require(code == 0, 'catalogue capture incomplete, check browser installation and site availability')
        pin = digest(scope + bounded(root/'observation.json', 65536))
        state.artifacts['capture-receipt'] = dict(run_id=state.run_id, receipt_sha256=pin)

    def assess(state):
        if allow_network:
            pin = state.artifacts['capture-receipt']['receipt_sha256']
            result = read_bundle(state.output_dir/'raw', state.run_id, pin, 'public')
        else:
            result = read_bundle(Path(replay)/'raw', run_id, receipt_sha256, 'public')
        state.artifacts['catalog-review'] = result
        if not result['match']:
            state.findings.append(Finding('UI_RESULT_MISMATCH', 'Listing and detail disagree', True))
        if result['missing']:
            state.findings.append(Finding('UI_CATEGORY_GAP', 'Some sampled categories have no visit'))
        state.documents['acceptance.md'] = (
            '# 公开目录只读实验\n\n'
            f"共 {result['visits']} 次分类导航，覆盖 {result['visited']}/{result['denominator']} 个分类。"
            f"未访问的有 {'、'.join(result['missing'])}。\n\n"
            f"同一商品在列表为 {result['listing']}，详情为 {result['detail']}，"
            f"{'相符' if result['match'] else '有差异'}。仅核对 UI 一致性，未验证后台价格、业务覆盖和身份隔离。\n")
    stages = [('Catalog Capture', capture)] if allow_network else []
    return run(task, out, policy, stages=stages + [('Catalog Review', assess)])
