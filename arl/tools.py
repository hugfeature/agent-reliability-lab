"""Project-owned, versioned tool contracts. No model/provider or plugin dependency."""
from dataclasses import dataclass
import math


class ContractError(ValueError):
    pass


def validate(value, schema):
    """Deliberately small JSON Schema subset used by this catalog (not a general engine)."""
    if 'oneOf' in schema:
        matches = 0
        for option in schema['oneOf']:
            try:
                validate(value, option)
                matches += 1
            except ContractError:
                pass
        if matches != 1:
            raise ContractError('variant mismatch')
        return
    kind = schema['type']
    good = {'object': lambda x: isinstance(x, dict), 'array': lambda x: isinstance(x, list),
            'string': lambda x: isinstance(x, str), 'boolean': lambda x: isinstance(x, bool),
            'integer': lambda x: type(x) is int, 'number': lambda x: type(x) in (int, float) and math.isfinite(x)}
    if kind not in good or not good[kind](value):
        raise ContractError('type mismatch')
    if 'enum' in schema and value not in schema['enum']:
        raise ContractError('enum mismatch')
    if kind == 'object':
        props = schema.get('properties', {})
        if not set(schema.get('required', ())) <= set(value):
            raise ContractError('missing fields')
        if schema.get('additionalProperties') is False and set(value) - set(props):
            raise ContractError('unknown fields')
        for key, spec in props.items():
            if key in value:
                validate(value[key], spec)
    if kind in ('array', 'string'):
        lo, hi = ('minItems', 'maxItems') if kind == 'array' else ('minLength', 'maxLength')
        if len(value) < schema.get(lo, 0) or len(value) > schema.get(hi, float('inf')):
            raise ContractError('length mismatch')
    if kind == 'array':
        for item in value:
            validate(item, schema['items'])


def text(limit=4 * 1024 * 1024):
    return {'type': 'string', 'minLength': 1, 'maxLength': limit}


def obj(properties, required, *, extra=False):
    return {'type': 'object', 'properties': properties, 'required': required,
            'additionalProperties': extra}


@dataclass(frozen=True)
class Tool:
    name: str
    operation: str
    description: str
    effect: str
    input_schema: dict
    output_schema: dict
    timeout_seconds: float = 30.0
    version: str = '1'
    worker_module: str = 'arl.patent_capability'

    def contract(self):
        return {'name': self.name, 'version': self.version, 'description': self.description,
                'effect': self.effect, 'input_schema': self.input_schema,
                'output_schema': self.output_schema, 'timeout_seconds': self.timeout_seconds}


def catalog():
    policy = {'type': 'string', 'enum': ['direct', 'strict']}
    result = obj({'schema_version': {'type': 'string', 'enum': ['1']},
                  'release_ready': {'type': 'boolean', 'enum': [False]},
                  'gate': {'type': 'string', 'enum': ['BLOCKED', 'DEGRADED', 'NEEDS_REVIEW']},
                  'artifacts': {'type': 'object'}, 'documents': {'type': 'object'},
                  'findings': {'type': 'array', 'items': {'type': 'object'}}},
                 ['schema_version', 'release_ready', 'gate', 'artifacts', 'documents', 'findings'], extra=True)
    planned = obj({'schema_version': {'type': 'string', 'enum': ['1']},
                   'release_ready': {'type': 'boolean', 'enum': [False]},
                   'status': {'type': 'string', 'enum': ['PLANNED']},
                   'queries': {'type': 'array', 'minItems': 1, 'maxItems': 10,
                               'items': {'type': 'object'}}},
                  ['schema_version', 'release_ready', 'status', 'queries'], extra=True)
    fetched = obj({'schema_version': {'type': 'string', 'enum': ['1']},
                   'release_ready': {'type': 'boolean', 'enum': [False]},
                   'status': {'type': 'string', 'enum': ['FETCHED_LIMITED', 'UNAVAILABLE']}},
                  ['schema_version', 'release_ready', 'status'], extra=True)
    empty = obj({'schema_version': {'type': 'string', 'enum': ['1']},
                 'release_ready': {'type': 'boolean', 'enum': [False]},
                 'status': {'type': 'string', 'enum': ['NO_INSPECTED_DOCUMENTS']}},
                ['schema_version', 'release_ready', 'status'], extra=True)
    tools = [
        Tool('testcases.generate', 'testcases_generate', 'Generate reviewable cases from synthetic requirement IR.', 'local_pure',
             obj({'task_json': text(), 'policy': policy}, ['task_json']), result,
             worker_module='arl.tool_worker'),
        Tool('errorcodes.check', 'errorcodes_check', 'Reconcile synthetic error rules, cases and observations.', 'local_pure',
             obj({'task_json': text(), 'policy': policy}, ['task_json']), result,
             worker_module='arl.tool_worker'),
        Tool('ui.check', 'ui_check', 'Check supplied synthetic observations; does not run a browser.', 'local_pure',
             obj({'task_json': text()}, ['task_json']), result, worker_module='arl.tool_worker'),
        Tool('ui.execute', 'ui_execute', 'Execute inline synthetic HTML in an offline browser using Fast or Reliable.', 'local_browser',
             obj({'task_json': text(), 'fixture_html': text(1024 * 1024),
                  'execution_policy': {'type': 'string', 'enum': ['fast', 'reliable']}},
                 ['task_json', 'fixture_html', 'execution_policy']), result, worker_module='arl.tool_worker'),
        Tool('patent.review', 'review', 'Review independently synthetic patent materials.', 'local_pure',
             obj({'task_json': text(), 'policy': policy, 'search_json': text(), 'sources_json': text()}, ['task_json']), result),
        Tool('patent.search_prepare', 'search_prepare', 'Prepare public search queries without network access.', 'local_pure',
             obj({'task_json': text(), 'queries': {'type': 'array', 'minItems': 1, 'maxItems': 10,
                                                 'items': text(200)}}, ['task_json', 'queries']), {'oneOf': [planned, result]}),
        Tool('patent.search_import', 'search_import', 'Bind observations and extract source citations.', 'local_pure',
             obj({'task_json': text(), 'observations_json': text(), 'policy': policy},
                 ['task_json', 'observations_json']), {'oneOf': [empty, result]}),
        Tool('patent.fetch_publication', 'fetch_publication', 'One bounded request to a fixed public patent mirror.', 'public_network',
             obj({'publication_number': text(30), 'language': {'type': 'string', 'enum': ['zh', 'en']}},
                 ['publication_number']), {'oneOf': [fetched, result]}, 20.0),
    ]
    return {tool.name: tool for tool in tools}
