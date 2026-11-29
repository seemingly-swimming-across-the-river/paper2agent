"""One-shot DeepSeek adapter for the three-node synthetic acceptance fixture.

This local reservation is not a provider account spending cap. Unknown request
outcomes block the entire ledger; callers must never retry automatically.
"""
from __future__ import annotations

import ast
import fcntl
import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from backend.d10.paid_provider import https_transport, HTTPFailure

MODEL = 'deepseek-v4-pro'
AUTHORIZATION_ID = 'D10-paid3-20261129-01'
PRIOR_LEDGER = Path('/home/heli/文档/ChatGPT/paper2agent-data/evidence/D10-paid-20261129-01/provider/ledger.json')
AUTHORIZED_LEDGER_DIR = Path('/home/heli/文档/ChatGPT/paper2agent-data/evidence/D10-paid3-20261129-01/provider')
MARKER_NAME = '.D10-paid3-20261129-01-consumed.json'
STAGES = ('intake', 'coding', 'evaluation')
LIMIT = Decimal('1')
# Max input and output token charges at the authorized high-peak prices.
RESERVATION = Decimal('0.050688')
IN_RATE = Decimal('9')
OUT_RATE = Decimal('27')
MAX_INPUT = 4096
MAX_OUTPUT = 512
SPEC = {'task': 'add', 'operation': 'addition', 'entrypoint': 'add'}
SOURCE_AST = ast.dump(ast.parse('def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n'), include_attributes=False)


def _source(value):
    if not isinstance(value, str) or not value or len(value.encode('utf-8')) > 4096:
        raise ValueError('invalid synthetic source')
    try:
        parsed = ast.dump(ast.parse(value), include_attributes=False)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise ValueError('invalid synthetic source') from None
    if parsed != SOURCE_AST:
        raise ValueError('source outside approved synthetic fixture')
    return value


def _data(stage, value):
    if not isinstance(value, dict):
        raise ValueError('invalid public data')
    if stage == 'intake' and value == {}:
        return {}
    if stage == 'coding' and set(value) == {'spec'} and value['spec'] == SPEC:
        return {'spec': dict(SPEC)}
    if stage == 'evaluation' and set(value) == {'spec', 'source', 'execution_status'} and value['spec'] == SPEC and value['execution_status'] == 'succeeded':
        return {'spec': dict(SPEC), 'source': _source(value['source']), 'execution_status': 'succeeded'}
    raise ValueError('public data outside approved synthetic fixture')


def _payload(stage, data):
    # Only a synthetic fixed task and a validated source generated for it may be sent.
    instructions = {
        'intake': 'For this synthetic study: define add(a,b) returning the sum of two numbers and print add(1,1). Return exactly JSON {"task":"add","operation":"addition","entrypoint":"add"}.',
        'coding': 'Given this approved synthetic specification, return exactly JSON {"source":"..."}. The source must define add(a,b), return a+b, and print add(1,1), with no other statements. Specification: ',
        'evaluation': 'For this synthetic specification and successful execution, return exactly JSON {"summary":"..."}, with a short explanation in Chinese. Do not assert independent evaluation passed. Public information: ',
    }
    suffix = '' if stage == 'intake' else json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return {'model': MODEL, 'messages': [
        {'role': 'system', 'content': 'Respond with one JSON object only. This is a synthetic fixture, not a scientific experiment.'},
        {'role': 'user', 'content': instructions[stage] + suffix}],
        'stream': False, 'max_tokens': MAX_OUTPUT, 'temperature': 0,
        'thinking': {'type': 'disabled'}, 'response_format': {'type': 'json_object'}}


def _bytes(obj):
    # Exactly same serialization as the HTTPS transport.
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).encode('utf-8')


def _atomic(path, obj):
    tmp = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    with tmp.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _locked(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('invalid ledger directory')
    fd = os.open(root / '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _prior(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('invalid prior ledger')
        with os.fdopen(fd, 'rb') as f:
            fd = -1
            raw = f.read(65537)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(raw) > 65536:
        raise ValueError('invalid prior ledger')
    obj = json.loads(raw)
    rows = obj.get('attempts') if isinstance(obj, dict) else None
    if obj.get('schema_version') != '1.0.0' or obj.get('limit_yuan') != '1' or not isinstance(rows, list) or len(rows) != 2:
        raise ValueError('prior ledger must contain exactly two completed attempts')
    ids = set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.get('phase') != i or row.get('status') != 'completed' or row.get('model') != MODEL or row.get('provider_reported_model') != MODEL or row.get('pricing_input_yuan_per_million') != '9' or row.get('pricing_output_yuan_per_million') != '27' or row.get('http_status') != 200:
            raise ValueError('prior attempt is incomplete or incompatible')
        a, b = row.get('input_tokens'), row.get('output_tokens')
        if type(a) is not int or type(b) is not int or not 0 <= a <= MAX_INPUT or not 0 <= b <= MAX_OUTPUT:
            raise ValueError('invalid prior usage')
        expected = (Decimal(a) * IN_RATE + Decimal(b) * OUT_RATE) / Decimal(1000000)
        try:
            match = Decimal(row['estimated_cost_yuan']) == expected
        except Exception:
            match = False
        ident, digest = row.get('attempt_id'), row.get('payload_sha256')
        if not match or not isinstance(ident, str) or not re.fullmatch(r'[0-9a-f]{32}', ident) or ident in ids or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('prior attempt metadata invalid')
        ids.add(ident)
    return hashlib.sha256(raw).hexdigest(), rows


def initialize(ledger_dir, prior_ledger_path):
    """Consume the one-off authorization and initialize its only budget ledger.

    The marker is durable before ledger creation. A crash during initialization
    leaves the authorization consumed and requires manual reconciliation.
    """
    root = Path(ledger_dir)
    prior_path = Path(prior_ledger_path)
    if prior_path.resolve() != PRIOR_LEDGER.resolve() or root.resolve() != AUTHORIZED_LEDGER_DIR.resolve():
        raise ValueError('path outside the single authorized paid run')
    prior_hash, prior = _prior(prior_path)
    if root.exists() or root.is_symlink():
        raise FileExistsError('authorized ledger directory already exists')
    marker = PRIOR_LEDGER.parent / MARKER_NAME
    mark_data = {'authorization_id': AUTHORIZATION_ID, 'model': MODEL,
                 'prior_ledger_sha256': prior_hash, 'ledger_dir': str(root.resolve())}
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(mark_data, f, ensure_ascii=False, sort_keys=True)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    dfd = os.open(marker.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    root.mkdir(mode=0o700, parents=False, exist_ok=False)
    with _locked(root):
        ledger = {'schema_version': '1.0.0', 'kind': 'paid3_synthetic',
                  'authorization_id': AUTHORIZATION_ID, 'model': MODEL,
                  'limit_yuan': str(LIMIT), 'actual_cost_yuan': None,
                  'pricing_input_yuan_per_million': str(IN_RATE),
                  'pricing_output_yuan_per_million': str(OUT_RATE),
                  'reservation_per_attempt_yuan': str(RESERVATION),
                  'prior_ledger_sha256': prior_hash,
                  'prior_attempts': [{'attempt_id': r['attempt_id'], 'estimated_cost_yuan': r['estimated_cost_yuan'], 'reserved_yuan': str(RESERVATION)} for r in prior],
                  'attempts': []}
        _atomic(root / 'ledger.json', ledger)
    return ledger


def _read(root):
    path = root / 'ledger.json'
    if path.is_symlink():
        raise ValueError('invalid ledger')
    obj = json.loads(path.read_text(encoding='utf-8'))
    if root.resolve() != AUTHORIZED_LEDGER_DIR.resolve():
        raise ValueError('path outside the single authorized paid run')
    marker = PRIOR_LEDGER.parent / MARKER_NAME
    if marker.is_symlink():
        raise ValueError('invalid authorization marker')
    mark = json.loads(marker.read_text(encoding='utf-8'))
    prior_hash, prior = _prior(PRIOR_LEDGER)
    if mark != {'authorization_id': AUTHORIZATION_ID, 'model': MODEL,
                'prior_ledger_sha256': prior_hash, 'ledger_dir': str(root.resolve())}:
        raise ValueError('authorization marker mismatch')
    prior_expected = [{'attempt_id': r['attempt_id'], 'estimated_cost_yuan': r['estimated_cost_yuan'], 'reserved_yuan': str(RESERVATION)} for r in prior]
    if (not isinstance(obj, dict) or obj.get('kind') != 'paid3_synthetic'
            or obj.get('authorization_id') != AUTHORIZATION_ID or obj.get('model') != MODEL
            or obj.get('prior_ledger_sha256') != prior_hash or obj.get('limit_yuan') != str(LIMIT)
            or obj.get('pricing_input_yuan_per_million') != str(IN_RATE)
            or obj.get('pricing_output_yuan_per_million') != str(OUT_RATE)
            or obj.get('reservation_per_attempt_yuan') != str(RESERVATION)
            or obj.get('prior_attempts') != prior_expected or not isinstance(obj.get('attempts'), list)
            or len(obj['attempts']) > len(STAGES)):
        raise ValueError('invalid budget ledger')
    for i, row in enumerate(obj['attempts']):
        if not isinstance(row, dict) or row.get('stage') != STAGES[i] or row.get('model') != MODEL or row.get('reserved_yuan') != str(RESERVATION):
            raise ValueError('invalid budget attempt')
    return obj


def _answer(stage, result):
    content = result['choices'][0]['message']['content']
    if not isinstance(content, str) or len(content.encode('utf-8')) > 8192:
        raise ValueError('invalid model response')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate key')
            result[key] = value
        return result
    action = json.loads(content, object_pairs_hook=unique)
    if stage == 'intake' and action == SPEC:
        return action
    if stage == 'coding' and isinstance(action, dict) and set(action) == {'source'}:
        return {'source': _source(action['source'])}
    if stage == 'evaluation' and isinstance(action, dict) and set(action) == {'summary'} and isinstance(action['summary'], str) and 1 <= len(action['summary']) <= 500:
        return action
    raise ValueError('model response outside approved schema')


def _safe_id(value):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value) else None


def call(ledger_dir, stage, public_data, key, transport=https_transport):
    """Make exactly one request for the next stage, without retrying.

    `transport` is injectable for offline tests. Caller must call from an
    activity configured with maximum_attempts=1, never from workflow replay.
    """
    if stage not in STAGES:
        raise ValueError('invalid stage')
    data = _data(stage, public_data)
    payload = _payload(stage, data)
    if len(_bytes(payload)) > MAX_INPUT:
        raise ValueError('synthetic payload exceeds input bound')
    if not isinstance(key, str) or not key or '\n' in key or '\r' in key:
        raise ValueError('credential unavailable')
    root = Path(ledger_dir)
    with _locked(root):
        ledger = _read(root)
        rows = ledger['attempts']
        if any(r.get('status') != 'completed' for r in rows):
            raise RuntimeError('prior outcome unknown; reconciliation required; do not retry')
        if len(rows) >= len(STAGES) or STAGES[len(rows)] != stage:
            raise ValueError('stage already attempted or out of order')
        # Ensure downstream material is the exact validated upstream output.
        if stage in ('coding', 'evaluation') and data['spec'] != rows[0].get('action'):
            raise ValueError('spec does not match intake result')
        if stage == 'evaluation' and data['source'] != rows[1].get('action', {}).get('source'):
            raise ValueError('source does not match coding result')
        # Use maximum reservations, not estimated charges, for all five calls.
        if RESERVATION * (len(ledger['prior_attempts']) + len(rows) + 1) > LIMIT:
            raise ValueError('budget reservation unavailable')
        row = {'attempt_id': uuid4().hex, 'stage': stage, 'model': MODEL,
               'status': 'in_flight_unknown', 'reserved_yuan': str(RESERVATION),
               'payload_sha256': hashlib.sha256(_bytes(payload)).hexdigest(),
               'started_at_unix': time.time(), 'estimated_cost_yuan': None, 'actual_cost_yuan': None}
        rows.append(row)
        _atomic(root / 'ledger.json', ledger)
        try:
            response = transport(payload, key, 30)
            usage = response['usage']
            n_in, n_out = usage['prompt_tokens'], usage['completion_tokens']
            if type(n_in) is not int or type(n_out) is not int or not 0 <= n_in <= MAX_INPUT or not 0 <= n_out <= MAX_OUTPUT:
                raise ValueError('provider usage invalid or exceeds reservation')
            http = response.get('_p2a_http', {})
            status = http.get('status') if isinstance(http, dict) else None
            row.update(input_tokens=n_in, output_tokens=n_out,
                       provider_response_id=_safe_id(response.get('id')),
                       provider_reported_model=_safe_id(response.get('model')),
                       http_status=status if type(status) is int and 100 <= status <= 599 else None,
                       http_request_id=_safe_id(http.get('request_id')) if isinstance(http, dict) else None)
            if response.get('model') != MODEL:
                raise ValueError('provider model mismatch')
            answer = _answer(stage, response)
            estimated = (Decimal(n_in) * IN_RATE + Decimal(n_out) * OUT_RATE) / Decimal(1000000)
            row.update(status='completed', action=answer, estimated_cost_yuan=str(estimated), finished_at_unix=time.time())
            _atomic(root / 'ledger.json', ledger)
            return answer
        except BaseException as exc:
            row.update(status='outcome_or_cost_unknown', error_type=type(exc).__name__, finished_at_unix=time.time())
            if isinstance(exc, HTTPFailure):
                row.update(http_status=exc.status, http_request_id=exc.request_id)
            _atomic(root / 'ledger.json', ledger)
            raise RuntimeError('paid outcome or cost unknown; stop and do not retry') from None
