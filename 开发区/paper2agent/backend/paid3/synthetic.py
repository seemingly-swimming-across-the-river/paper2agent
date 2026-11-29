"""One opt-in, synthetic paid experiment. Not a general research runner."""
from __future__ import annotations

import ast
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from backend.d10.evaluator import evaluate_fixture
from backend.d10.paid_provider import read_key_file
from backend.runner.d10_sandbox import run_fixture

STAGES = ('intake', 'coding', 'evaluation')
_EXPECTED = ast.dump(ast.parse('def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n'), include_attributes=False)


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    with tmp.open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def validate_ids(ids):
    if not isinstance(ids, dict) or set(ids) != {'account_id', 'run_id'} or any(
        not isinstance(ids[k], str) or not re.fullmatch(r'[0-9a-f]{32}', ids[k]) for k in ids
    ):
        raise ValueError('invalid identifiers')


def run_root(ids, database):
    validate_ids(ids)
    base = Path(database).absolute().parent
    paths = [base / 'paid3-runs', base / 'paid3-runs' / ids['account_id'],
             base / 'paid3-runs' / ids['account_id'] / ids['run_id']]
    if any(p.is_symlink() or not p.is_dir() for p in paths) or paths[-1].resolve() != paths[-1]:
        raise ValueError('invalid run directory')
    return paths[-1]


def init_run(root, ids):
    """Initialize an already-created private run directory before dispatch."""
    validate_ids(ids)
    root = Path(root)
    if root.is_symlink() or not root.is_dir() or root.name != ids['run_id'] or root.parent.name != ids['account_id']:
        raise ValueError('invalid run directory')
    state = {'schema_version': '1.0.0', 'run_id': ids['run_id'], 'account_id': ids['account_id'],
             'driver_source': 'deepseek_paid_api', 'status': 'queued', 'model_calls': 0,
             'attempted_model_calls': 0, 'actual_cost_yuan': None,
             'limitation': 'fixed synthetic fixture only; not paper or scientific evaluation',
             'stages': [{'stage': s, 'status': 'pending', 'summary': ''} for s in STAGES]}
    # exclusive creation prevents accidental replacement on a duplicate request
    path = root / 'state.json'
    with path.open('x', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    return state


def _read(path, max_size=16384):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > max_size:
        raise ValueError('invalid persisted artifact')
    return json.loads(path.read_text(encoding='utf-8'))


def _state(root, ids):
    state = _read(root / 'state.json')
    if (not isinstance(state, dict) or state.get('run_id') != ids['run_id'] or
        state.get('account_id') != ids['account_id'] or state.get('driver_source') != 'deepseek_paid_api' or
        [s.get('stage') for s in state.get('stages', [])] != list(STAGES)):
        raise ValueError('invalid state')
    return state


def _save(root, state):
    atomic_json(root / 'state.json', state)


def _validate_source(source):
    if not isinstance(source, str) or len(source.encode()) > 4096:
        raise ValueError('invalid source')
    try:
        candidate = ast.dump(ast.parse(source), include_attributes=False)
    except (SyntaxError, ValueError, MemoryError):
        raise ValueError('invalid synthetic program') from None
    if candidate != _EXPECTED:
        raise ValueError('program outside allowed fixed synthetic structure')
    return source


def process_stage(ids, database, ledger_dir, key_file, stage, *, transport=None,
                  sandbox=run_fixture, evaluator=evaluate_fixture):
    """Run exactly one activity, writing an intent before any model call.

    Do not retry a failed/uncertain activity. Lock and state guard duplicate
    scheduling; the shared provider ledger is the authority on budget/cost.
    """
    from backend.paid3 import provider
    if stage not in STAGES:
        raise ValueError('invalid stage')
    root = run_root(ids, database)
    lock_path = root / '.lock'
    if lock_path.is_symlink():
        raise ValueError('invalid lock')
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = _state(root, ids)
        index = STAGES.index(stage)
        item = state['stages'][index]
        if item['status'] == 'succeeded':
            return {'status': 'succeeded', 'stage': stage}
        if state['status'] in ('failed', 'blocked', 'completed') or item['status'] != 'pending':
            raise RuntimeError('stage has an uncertain or terminal outcome; no retry')
        if any(s['status'] != 'succeeded' for s in state['stages'][:index]):
            raise RuntimeError('previous stage incomplete')
        if stage == 'intake':
            public = {}
        elif stage == 'coding':
            public = {'spec': _read(root / 'spec.json')}
        else:
            public = {'spec': _read(root / 'spec.json'),
                      'source': (root / 'source.py').read_text(encoding='utf-8'),
                      'execution_status': 'succeeded'}
            _validate_source(public['source'])
            if _read(root / 'manifest.json').get('status') != 'succeeded':
                raise RuntimeError('no successful sandbox execution')
        state['status'] = 'running'
        item.update(status='running', summary='模型请求或执行进行中')
        _save(root, state)
        try:
            if stage == 'intake':
                check = sandbox("print('sandbox-ready')\n", root / 'sandbox-preflight')
                if (check.get('status') != 'succeeded' or not check.get('sandbox_started')
                        or check.get('stdout', '').strip() != 'sandbox-ready'):
                    raise RuntimeError('required sandbox preflight failed')
            key = read_key_file(key_file)
            state['attempted_model_calls'] += 1
            _save(root, state)
            kwargs = {} if transport is None else {'transport': transport}
            result = provider.call(ledger_dir, stage, public, key, **kwargs)
            state['model_calls'] += 1
            if stage == 'intake':
                atomic_json(root / 'spec.json', result)
                summary = '合成论文规格已生成并校验'
            elif stage == 'coding':
                source = _validate_source(result['source'])
                (root / 'source.py').write_text(source, encoding='utf-8')
                feedback = sandbox(source, root / 'job')
                manifest = {'schema_version': '1.0.0', 'run_id': ids['run_id'],
                            'driver_source': 'deepseek_paid_api',
                            'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                            'status': feedback['status'], 'sandbox_started': feedback['sandbox_started'],
                            'exit_code': feedback['exit_code'], 'source_kind': 'synthetic',
                            'limitation': 'fixed fixture, not real training'}
                atomic_json(root / 'manifest.json', manifest)
                if feedback['status'] != 'succeeded' or not feedback['sandbox_started']:
                    raise RuntimeError('synthetic sandbox failed')
                summary = '模型代码已在受限隔离环境运行'
            else:
                atomic_json(root / 'report.json', result)
                source = public['source']
                evaluation = evaluator(source, root / 'evaluation-job')
                atomic_json(root / 'evaluation.json', evaluation)
                if not evaluation.get('passed'):
                    raise RuntimeError('independent synthetic check failed')
                summary = '模型说明已生成；宿主独立合成检查通过'
            item.update(status='succeeded', summary=summary)
            if stage == 'evaluation':
                state['status'] = 'completed'
            _save(root, state)
            return {'status': 'succeeded', 'stage': stage}
        except BaseException as exc:
            # Never persist SDK/network exception messages or credentials.
            state['status'] = 'blocked'
            item.update(status='blocked', summary='结果或执行状态需人工核对；未自动重试')
            state['error_type'] = type(exc).__name__
            _save(root, state)
            raise RuntimeError('paid stage blocked; no automatic retry') from None
