"""Bounded tool sessions for the existing Harness; sequential calls, no agent loop."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from .tools import ContractError, catalog, validate
from .processes import terminate

MAX_INPUT = 4 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_FILES = 512
ID = re.compile(r'[A-Za-z0-9_-]{1,80}\Z')


def encode(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True) + '\n').encode('utf-8')


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ContractError('duplicate JSON field')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ContractError('non-finite JSON')))


def save(path, value):
    raw = encode(value)
    # New directories are owned by this run; replace only an internal temporary file.
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_budget(directory):
    size, count = 0, 0
    for path in directory.rglob('*'):
        if path.is_symlink():
            return False
        if path.is_file():
            count += 1
            size += path.stat().st_size
            if size > MAX_ARTIFACT_BYTES or count > MAX_ARTIFACT_FILES:
                return False
    return True


def manifest(directory):
    rows = []
    for path in sorted(directory.rglob('*')):
        if path.is_file() and not path.is_symlink() and path != directory / 'manifest.json':
            rows.append({'path': path.relative_to(directory).as_posix(), 'bytes': path.stat().st_size,
                         'sha256': file_hash(path)})
    save(directory / 'manifest.json', {'schema_version': '1', 'files': rows})



class ToolSession:
    """One owner of deadlines, admission, journal and process lifetime.

    close() cancels in-flight work and waits for it to settle. Concurrent callers
    serialize; cancellation remains callable from another thread. No automatic retry.
    """
    def __init__(self, output, *, max_calls=12, max_seconds=30.0, allow_network=False, allowed_tools=None):
        if type(max_calls) is not int or not 1 <= max_calls <= 100:
            raise ValueError('max_calls must be 1..100')
        if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or max_seconds <= 0:
            raise ValueError('max_seconds must be finite and positive')
        if type(allow_network) is not bool:
            raise ValueError('allow_network must be boolean')
        registered = catalog()
        if allowed_tools is not None and (not isinstance(allowed_tools, (list, set, tuple)) or
                any(not isinstance(name, str) or name not in registered for name in allowed_tools)):
            raise ValueError('unknown tool scope')
        self.allowed_tools = set(registered if allowed_tools is None else allowed_tools)
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=False)
        self.id = uuid.uuid4().hex
        self.start = time.monotonic()
        self.deadline = self.start + max_seconds
        self.max_calls, self.allow_network = max_calls, allow_network
        self.state = 'OPEN'
        self.cancel = threading.Event()
        self.lock = threading.RLock()
        self.seen, self.ids, self.calls = set(), set(), []
        self.seq = 0
        self._event('session.opened', max_calls=max_calls, max_seconds=max_seconds,
                    allow_network=allow_network, allowed_tools=sorted(self.allowed_tools))

    def _event(self, event, call_id=None, **details):
        row = {'schema_version': '1', 'session_id': self.id, 'sequence': self.seq + 1,
               'type': event, 'call_id': call_id, 'elapsed_seconds': round(time.monotonic()-self.start, 6),
               'details': details}
        with (self.output / 'events.jsonl').open('ab') as stream:
            stream.write(encode(row))
            stream.flush()
            os.fsync(stream.fileno())
        self.seq += 1

    def invoke(self, request, *, cancel=None):
        with self.lock:
            if self.state != 'OPEN' or self.cancel.is_set():
                raise ValueError('session is closing or closed')
            if len(self.calls) >= self.max_calls:
                raise ValueError('call budget exhausted')
            # Snapshot before execution; caller mutations cannot change dispatched data.
            raw = encode(request)
            if len(raw) > MAX_INPUT:
                raise ContractError('request exceeds byte budget')
            request = strict_json(raw)
            validate(request, {'type': 'object', 'required': ['schema_version', 'call_id', 'name', 'arguments'],
                'additionalProperties': False, 'properties': {
                    'schema_version': {'type': 'string', 'enum': ['1']},
                    'call_id': {'type': 'string'}, 'name': {'type': 'string', 'minLength': 1, 'maxLength': 80},
                    'arguments': {'type': 'object'}}})
            ident, name, args = request['call_id'], request['name'], request['arguments']
            if not ID.fullmatch(ident) or ident in self.ids:
                raise ContractError('invalid or repeated call ID')
            self.ids.add(ident)
            directory = self.output / ident
            directory.mkdir()
            fingerprint = hashlib.sha256(encode({'name': name, 'arguments': args})).hexdigest()
            tool = catalog().get(name)
            call_start = time.monotonic()
            self._event('call.started', ident, name=name if tool else 'unknown',
                        tool_version=tool.version if tool else None, effect=tool.effect if tool else None,
                        input_sha256=fingerprint, input_bytes=len(raw))
            outcome = {'schema_version': '1', 'session_id': self.id, 'call_id': ident, 'name': name,
                       'status': 'FAILED', 'code': 'EXECUTION_ERROR', 'result': None}
            try:
                if tool is None:
                    raise ContractError('unknown tool')
                validate(args, tool.input_schema)
                if name not in self.allowed_tools:
                    outcome.update(status='DENIED', code='TOOL_NOT_ALLOWED')
                elif tool.effect == 'public_network' and not self.allow_network:
                    outcome.update(status='DENIED', code='NETWORK_NOT_ALLOWED')
                elif fingerprint in self.seen:
                    outcome.update(status='DENIED', code='REPEATED_INPUT')
                elif self.cancel.is_set() or (cancel is not None and cancel.is_set()):
                    outcome.update(status='CANCELLED', code='CANCELLED')
                elif time.monotonic() >= self.deadline:
                    outcome.update(status='TIMED_OUT', code='SESSION_DEADLINE')
                else:
                    self.seen.add(fingerprint)
                    result, status, code = self._execute(tool, args, cancel, directory=directory)
                    outcome.update(result=result, status=status, code=code)
                    if status == 'COMPLETED':
                        validate(result, tool.output_schema)
                        docs = result.get('documents', {})
                        for filename, text in docs.items():
                            if not re.fullmatch(r'[A-Za-z0-9_-]+\.md', filename) or not isinstance(text, str):
                                raise ContractError('invalid document output')
                        for filename, text in docs.items():
                            (directory / filename).write_text(text, encoding='utf-8')
                        if 'disclosure.md' in docs:
                            from .patent_export import to_docx
                            (directory / 'patent-review.docx').write_bytes(to_docx(result))
            except KeyboardInterrupt:
                outcome.update(status='CANCELLED', code='INTERRUPTED', result=None)
                raise
            except ContractError:
                outcome.update(status='FAILED', code='CONTRACT_INVALID', result=None)
            except Exception:
                # Errors never interpolate task text, paths, stderr or exception messages into logs.
                outcome.update(status='FAILED', code='EXECUTION_ERROR', result=None)
            finally:
                # Write evidence first; crash before terminal event remains visibly interrupted.
                save(directory / 'result.json', outcome)
                manifest(directory)
                self.calls.append({'call_id': ident, 'name': name, 'status': outcome['status'], 'code': outcome['code']})
                self._event('call.settled', ident, status=outcome['status'], code=outcome['code'],
                            duration_seconds=round(time.monotonic()-call_start, 6),
                            result_sha256=hashlib.sha256(encode(outcome)).hexdigest())
            return strict_json(encode(outcome))

    def _execute(self, tool, args, cancel, *, directory):
        payload = encode({'operation': tool.operation, **args})
        if len(payload) > MAX_INPUT:
            raise ContractError('worker input exceeds budget')
        deadline = min(self.deadline, time.monotonic() + tool.timeout_seconds)
        env = os.environ.copy()
        owner_token = uuid.uuid4().hex
        env['ARL_TOOL_OWNER'] = owner_token
        env['ARL_TOOL_OUTPUT'] = str((directory / 'domain').resolve())
        env['ARL_TOOL_SECONDS'] = str(max(.001, deadline - time.monotonic()))
        env['ARL_OWNED_PROCESS_GROUP'] = '1'
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as target:
            source.write(payload)
            source.seek(0)
            process = subprocess.Popen([sys.executable, '-m', tool.worker_module],
                stdin=source, stdout=target, stderr=subprocess.DEVNULL,
                cwd=Path(__file__).resolve().parents[1], env=env, start_new_session=(os.name == 'posix'))
            status, code = 'COMPLETED', 'OK'
            try:
                while True:
                    if self.cancel.is_set() or (cancel is not None and cancel.is_set()):
                        status, code = 'CANCELLED', 'CANCELLED'
                        break
                    if time.monotonic() >= deadline:
                        status, code = 'TIMED_OUT', 'DEADLINE'
                        break
                    if os.fstat(target.fileno()).st_size > MAX_OUTPUT:
                        status, code = 'FAILED', 'OUTPUT_BUDGET'
                        break
                    if not artifact_budget(directory):
                        status, code = 'FAILED', 'ARTIFACT_BUDGET'
                        break
                    if process.poll() is not None:
                        break
                    self.cancel.wait(0.01)
            finally:
                terminate(process, owner_token=owner_token)
            if status == 'COMPLETED' and not artifact_budget(directory):
                status, code = 'FAILED', 'ARTIFACT_BUDGET'
            if status != 'COMPLETED':
                return None, status, code
            if process.returncode != 0:
                return None, 'FAILED', 'WORKER_EXIT'
            target.seek(0)
            raw = target.read(MAX_OUTPUT + 1)
            if len(raw) > MAX_OUTPUT:
                return None, 'FAILED', 'OUTPUT_BUDGET'
            try:
                return strict_json(raw), 'COMPLETED', 'OK'
            except (ValueError, UnicodeError):
                return None, 'FAILED', 'OUTPUT_INVALID_JSON'

    def close(self):
        self.cancel.set()
        with self.lock:
            if self.state == 'CLOSED':
                return
            self.state = 'CLOSING'
            self._event('session.closing')
            save(self.output / 'session.json', {'schema_version': '1', 'session_id': self.id,
                'state': 'CLOSED', 'calls': self.calls, 'release_ready': False,
                'metrics': {'calls': len(self.calls), 'elapsed_seconds': round(time.monotonic()-self.start, 6),
                    'statuses': {status: sum(c['status'] == status for c in self.calls)
                        for status in ('COMPLETED', 'FAILED', 'DENIED', 'CANCELLED', 'TIMED_OUT')}}})
            self._event('session.closed', calls=len(self.calls))
            manifest(self.output)
            self.state = 'CLOSED'

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def inspect_session(directory):
    """Derive states from journal only. Never execute or resume unfinished work."""
    with (Path(directory) / 'events.jsonl').open('rb') as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ContractError('journal exceeds budget')
    lines = raw.splitlines(keepends=True)
    calls, opened, closed, identity = {}, False, False, None
    partial, closing = False, False
    for index, line in enumerate(lines):
        if not line.endswith(b'\n') and index == len(lines)-1:
            partial = True
            break
        row = strict_json(line)
        validate(row, {'type': 'object', 'required': ['schema_version', 'sequence', 'session_id', 'type', 'call_id', 'details'],
                       'properties': {'schema_version': {'type': 'string'}, 'sequence': {'type': 'integer'},
                                      'session_id': {'type': 'string'}, 'type': {'type': 'string'},
                                      'details': {'type': 'object'}}})
        if row['sequence'] != index + 1 or row['schema_version'] != '1':
            raise ContractError('journal sequence mismatch')
        if identity is None:
            identity = row['session_id']
        if identity != row['session_id'] or closed:
            raise ContractError('journal identity/lifecycle mismatch')
        kind, ident = row['type'], row['call_id']
        if kind == 'session.opened' and not opened and index == 0:
            opened = True
        elif kind == 'call.started' and opened and not closing and isinstance(ident, str) and ID.fullmatch(ident) and ident not in calls:
            calls[ident] = 'INTERRUPTED'
        elif kind == 'call.settled' and isinstance(ident, str) and calls.get(ident) == 'INTERRUPTED':
            status = row['details'].get('status')
            if not isinstance(status, str) or status not in {'COMPLETED', 'FAILED', 'DENIED', 'CANCELLED', 'TIMED_OUT'}:
                raise ContractError('invalid terminal status')
            calls[ident] = status
        elif kind == 'session.closing' and opened and not closing and 'INTERRUPTED' not in calls.values():
            closing = True
        elif kind == 'session.closed' and opened and closing and 'INTERRUPTED' not in calls.values():
            closed = True
        else:
            raise ContractError('journal event mismatch')
    return {'schema_version': '1', 'session_id': identity,
            'state': 'CLOSED' if closed and not partial else 'INTERRUPTED',
            'calls': calls, 'truncated_tail': partial, 'reexecuted': False}
