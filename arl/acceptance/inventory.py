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
                              source=f'store.html:{row}', menu_source=f'store.html:{line}'))
        for key in self.components.keys() - self.menu.keys():
            self.issues.append({'line': self.components[key][0], 'reason': 'unlisted component'})
        return {'pages': pages, 'unresolved': self.issues}


def source(base, filename):
    path = base / filename
    require(path.resolve().is_relative_to(base) and not path.is_symlink(), 'invalid fixture path')
    return read_text(path, limit=256 * 1024)


def freeze(state):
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
    rule = parse_json(rules)
    require(isinstance(rule, dict) and rule.get('id') and isinstance(rule.get('check'), dict),
            'explicit check and source required')
    ref = 'rules.json#' + rule['id']
    op = {**rule, 'source': ref, 'check': {**rule['check'], 'source': ref}}
    state.artifacts['scope'] = validate(dict(
        data_origin='synthetic', mode=mode, run_id=state.run_id, origin=ORIGIN,
        env='offline-lab', role='reader', build=digest(app.encode()), rule_sha256=digest(rules.encode()),
        pages=[dict(page, operations=[op]) for page in inventory['pages']]))
