"""Inventory from the synthetic app's menu and routed components, before exploration."""

import re
from html.parser import HTMLParser

from ..contracts import require
from ..input import parse_json, read_text
from .ledger import digest, matches, validate

ORIGIN = 'https://paper-boat.invalid'


class Inventory(HTMLParser):
    def __init__(self):
        super().__init__()
        self.menu = {}
        self.components = {}
        self.issues = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in ('a', 'section'):
            return
        line = self.getpos()[0]
        table = self.menu if tag == 'a' else self.components
        key = attrs.get('data-page', '')
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', key or '') or key in table:
            self.issues.append({'line': line, 'reason': 'missing or duplicate page id'})
            return
        table[key] = (line, attrs)

    def resolve(self):
        pages = []
        for key, (line, entry) in self.menu.items():
            row, fields = self.components.get(key, (None, {}))
            route = fields.get('data-route') or ''
            href = entry.get('href') or ''
            if not (href.startswith('#/') and matches(route, '/' + href)
                    and fields.get('aria-label') and fields.get('data-marker')):
                self.issues.append({'line': line, 'reason': 'unresolved menu/route/marker'})
                continue
            pages.append(dict(id=key, name=fields['aria-label'], route=route, anchor=fields['data-marker'],
                              controls=fields.get('data-actions', '').split(),
                              source=f'store.html:{row}', menu_source=f'store.html:{line}'))
        for key in self.components.keys() - self.menu.keys():
            self.issues.append({'line': self.components[key][0], 'reason': 'unlisted component'})
        return {'pages': pages, 'unresolved': self.issues}


def source(base, filename):
    path = base / filename
    require(path.resolve().is_relative_to(base) and not path.is_symlink(), 'invalid fixture path')
    return read_text(path, limit=256 * 1024)


def _bind(rule):
    require(isinstance(rule, dict) and isinstance(rule.get('id'), str)
            and rule['id'].strip() and isinstance(rule.get('check'), dict),
            'explicit check and source required')
    ref = 'rules.json#' + rule['id']
    return {**rule, 'source': ref, 'check': {**rule['check'], 'source': ref}}


def bind_rules(pages, rules):
    require(isinstance(rules, dict), 'rule object required')
    if 'operations' not in rules:
        # The original ten-page experiment has one common query on every page.
        require(not any(page['controls'] for page in pages), 'missing per-page rules')
        op = _bind(rules)
        return dict(pages=[dict(page, operations=[op]) for page in pages])
    operations = rules['operations']
    require(isinstance(operations, list) and 1 <= len(operations) <= 100, 'invalid operation scope')
    by_page = {page['id']: [] for page in pages}
    sources = set()
    for rule in operations:
        op = _bind(rule)
        page = op.get('page')
        require(page in by_page and op['id'] not in sources, 'unknown page or duplicate rule id')
        sources.add(op['id'])
        by_page[page].append(op)
    return dict(page_ids=rules.get('page_ids'), pages=[
        dict(page, operations=by_page[page['id']]) for page in pages])


def freeze(state):
    require(state.task.get('domain') == 'ui' and state.task.get('backend') == 'acceptance',
            'plan-ui and --scope-sha256 require the UI acceptance backend')
    mode = state.task.get('engine')
    require(mode in ('fixture', 'chromium'), 'explicit acceptance engine required')
    app = source(state.base_dir, 'store.html')
    rules = source(state.base_dir, 'rules.json')
    scan = Inventory()
    scan.feed(app)
    scan.close()
    inventory = scan.resolve()
    state.artifacts['inventory'] = inventory
    require(not inventory['unresolved'], 'resolve menu and route discrepancies before sampling')
    scope = bind_rules(inventory['pages'], parse_json(rules))
    state.artifacts['scope'] = validate(dict(
        data_origin='synthetic', mode=mode, run_id=state.run_id, origin=ORIGIN,
        env='offline-lab', role='reader', build=digest(app.encode()), rule_sha256=digest(rules.encode()),
        **scope))
