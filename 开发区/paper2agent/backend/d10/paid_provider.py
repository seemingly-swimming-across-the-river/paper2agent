"""Opt-in DeepSeek synthetic-fixture adapter; never called by D10 automatically.

Amounts are conservative local estimates, not a provider spending limit. The
caller must verify current provider pricing, funding and authorization first.
Secrets are passed only in memory; an uncertain attempt blocks further calls.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

ENDPOINT = 'https://api.deepseek.com/chat/completions'
LIMIT_YUAN = Decimal('1')
RESERVATION_YUAN = Decimal('0.5')
MAX_INPUT_TOKENS_ESTIMATE = 4096
MAX_OUTPUT_TOKENS = 512


def _atomic(path, data):
    tmp = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    with tmp.open('x', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write('\n')
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _decimal(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('invalid price') from None
    if not result.is_finite() or result < 0:
        raise ValueError('invalid price')
    return result


def read_key_file(path):
    """Read a user-owned 0600 credential file without following symlinks."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_size > 4096):
            raise ValueError('credential file must be user-owned, regular and 0600')
        value = os.read(fd, 4097).decode('utf-8').strip()
        if not value or '\n' in value or '\r' in value:
            raise ValueError('invalid credential file')
        return value
    finally:
        os.close(fd)


def _messages(phase):
    # Intentionally hardcoded: no repository files, environment, arbitrary logs,
    # absolute paths, user data or user-provided prompt are sent to provider.
    system = ('Reply with one JSON object only. You control a synthetic Python '
              'fixture. Follow the exact requested action; do not add fields.')
    if type(phase) is not int:
        raise ValueError('invalid phase')
    if phase == 1:
        user = ('The fixture is: def add(a, b): return missing_total\n'
                'The next action must be {"action":"run"}.')
    elif phase == 2:
        user = ('The synthetic fixture `def add(a, b): return missing_total` '
                'failed with NameError: missing_total is not defined. Return '
                '{"action":"replace_and_run","content":"..."} containing '
                'the full Python source. It must define add(a,b), return their '
                'sum, and print add(1,1).')
    else:
        raise ValueError('invalid phase')
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def _safe_id(value):
    if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value):
        return value
    return None


class ModelMismatch(Exception):
    pass


class HTTPFailure(Exception):
    def __init__(self, status, request_id):
        super().__init__('provider HTTP failure')
        self.status = status if type(status) is int and 100 <= status <= 599 else None
        self.request_id = _safe_id(request_id)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError('redirect refused')


def _payload_bytes(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode('utf-8')


def https_transport(payload, key, timeout):
    """Exactly one HTTP request, no retries, proxy, redirects, or streaming."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(ENDPOINT, data=_payload_bytes(payload),
                                 headers={'Authorization': 'Bearer ' + key,
                                          'Content-Type': 'application/json'}, method='POST')
    try:
        with opener.open(req, timeout=timeout) as response:
            status = response.status
            request_id = _safe_id(response.headers.get('x-request-id'))
            data = response.read(65537)
            if len(data) > 65536:
                raise ValueError('provider response too large')
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError('invalid provider response')
            result['_p2a_http'] = {'status': status, 'request_id': request_id}
            return result
    except urllib.error.HTTPError as exc:
        # Do not read/store the response body or exception text.
        raise HTTPFailure(exc.code, exc.headers.get('x-request-id') if exc.headers else None) from None


def attempt(directory, *, phase, model, key, input_yuan_per_million,
            output_yuan_per_million, transport=https_transport, timeout=30):
    """Submit at most one request; exception or interrupted request blocks run.

    `transport` is injectable solely to test without a network. Phase 2 is only
    authorized once the caller has actually executed phase 1 and observed the
    fixed synthetic NameError. This independent adapter does not verify that
    execution; integration must enforce it before calling.
    """
    if not isinstance(key, str) or not key or '\n' in key or '\r' in key:
        raise ValueError('credential unavailable')
    if model != 'deepseek-v4-pro':
        raise ValueError('only deepseek-v4-pro is authorized for these rates')
    if not isinstance(timeout, (int, float)) or not 1 <= timeout <= 60:
        raise ValueError('invalid timeout')
    messages = _messages(phase)
    pin, pout = _decimal(input_yuan_per_million), _decimal(output_yuan_per_million)
    if pin == 0 or pout == 0:
        raise ValueError('pricing must be positive')
    worst_estimate = (MAX_INPUT_TOKENS_ESTIMATE * pin + MAX_OUTPUT_TOKENS * pout) / Decimal(1000000)
    if worst_estimate > RESERVATION_YUAN:
        raise ValueError('estimated request exceeds reservation')
    root = Path(directory)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('invalid audit directory')
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / 'ledger.json'
        if path.is_symlink():
            raise ValueError('invalid ledger')
        ledger = json.loads(path.read_text()) if path.exists() else {
            'schema_version': '1.0.0', 'limit_yuan': str(LIMIT_YUAN), 'attempts': []}
        entries = ledger['attempts']
        if ledger.get('limit_yuan') != str(LIMIT_YUAN) or not isinstance(entries, list):
            raise ValueError('invalid ledger')
        if any(row['status'] != 'completed' for row in entries):
            raise RuntimeError('previous outcome or cost unknown; reconciliation required')
        if phase != len(entries) + 1 or len(entries) >= 2:
            raise ValueError('invalid phase or maximum requests reached')
        spent = sum((_decimal(row['estimated_cost_yuan']) for row in entries), Decimal(0))
        if spent + RESERVATION_YUAN > LIMIT_YUAN:
            raise ValueError('budget reservation unavailable')
        payload = {'model': model, 'messages': messages, 'stream': False,
                   'max_tokens': MAX_OUTPUT_TOKENS, 'temperature': 0,
                   'thinking': {'type': 'disabled'},
                   'response_format': {'type': 'json_object'}}
        encoded = _payload_bytes(payload)
        row = {'attempt_id': uuid4().hex, 'phase': phase, 'model': model,
               'status': 'in_flight_unknown', 'reserved_yuan': str(RESERVATION_YUAN),
               'estimated_cost_yuan': None, 'actual_cost_yuan': None,
               'pricing_input_yuan_per_million': str(pin), 'pricing_output_yuan_per_million': str(pout),
               'payload_sha256': hashlib.sha256(encoded).hexdigest(), 'started_at_unix': time.time()}
        entries.append(row)
        _atomic(path, ledger)  # durable before any request; crash means unknown
        try:
            result = transport(payload, key, timeout)
            usage = result['usage']
            n_in, n_out = usage['prompt_tokens'], usage['completion_tokens']
            if type(n_in) is not int or type(n_out) is not int or min(n_in, n_out) < 0:
                raise ValueError('provider usage missing')
            estimated = (n_in * pin + n_out * pout) / Decimal(1000000)
            # A response beyond our reservation stops all further attempts.
            if n_in > MAX_INPUT_TOKENS_ESTIMATE or n_out > MAX_OUTPUT_TOKENS or estimated > RESERVATION_YUAN:
                raise ValueError('provider usage exceeds reservation')
            content = result['choices'][0]['message']['content']
            if not isinstance(content, str) or len(content.encode()) > 8192:
                raise ValueError('invalid model content')
            action = json.loads(content)
            if not isinstance(action, dict):
                raise ValueError('invalid model action')
            if phase == 1 and action != {'action': 'run'}:
                raise ValueError('invalid first action')
            if phase == 2 and (set(action) != {'action', 'content'} or action['action'] != 'replace_and_run'
                               or not isinstance(action['content'], str) or not action['content']
                               or len(action['content'].encode()) > 4096):
                raise ValueError('invalid repair action')
            http = result.get('_p2a_http', {})
            if not isinstance(http, dict):
                http = {}
            http_status = http.get('status')
            if type(http_status) is not int or not 100 <= http_status <= 599:
                http_status = None
            reported_model = _safe_id(result.get('model'))
            model_matches = reported_model == model
            row.update(status='completed' if model_matches else 'model_mismatch_cost_unknown',
                       estimated_cost_yuan=str(estimated) if model_matches else None,
                       input_tokens=n_in, output_tokens=n_out, finished_at_unix=time.time(),
                       provider_response_id=_safe_id(result.get('id')),
                       provider_reported_model=reported_model,
                       http_status=http_status, http_request_id=_safe_id(http.get('request_id')),
                       action=action)
            _atomic(path, ledger)
            if not model_matches:
                raise ModelMismatch('provider model missing or different')
            return action
        except ModelMismatch:
            # Preserve the completed response's identifiers and token counts,
            # but never price a missing/different model at the requested rate.
            raise RuntimeError('provider model mismatch; cost unknown; do not retry') from None
        except BaseException as exc:
            # May have been billed even when no usable response was observed.
            row.update(status='outcome_or_cost_unknown', error_type=type(exc).__name__,
                       finished_at_unix=time.time())
            if isinstance(exc, HTTPFailure):
                row['http_status'] = exc.status
                row['http_request_id'] = exc.request_id
            _atomic(path, ledger)
            raise RuntimeError('paid attempt outcome or cost unknown; do not retry') from None
