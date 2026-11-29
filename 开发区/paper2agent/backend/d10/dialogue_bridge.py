"""D10 local synthetic-fixture bridge; no model API calls and no private data.

This is a CLI-level prototype, not yet connected to the HTTP/Temporal workflow.
The only editable target is the generated synthetic task.py in a fresh run root.
"""
import argparse
import difflib
import fcntl
import hashlib
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from backend.runner.d10_sandbox import run_fixture
from backend.d10.evaluator import evaluate_fixture

VERSION = '1.0.0'
INITIAL = 'def add(a, b):\n    return missing_total\n\nprint(add(1, 1))\n'
MAX_SOURCE_BYTES = 4096


def atomic_json(path, data):
    tmp = path.with_name('.' + path.name + '.' + uuid4().hex + '.tmp')
    with tmp.open('x', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def create_request(root, state, feedback=None):
    request = {
        'schema_version': VERSION, 'run_id': state['run_id'],
        'request_id': uuid4().hex, 'revision': state['revision'],
        'round': state['round'], 'created_at_unix': time.time(), 'allowed_actions': ['run'] if state['round'] == 1 else ['replace_and_run'],
        'allowed_target': 'task.py', 'driver_source': 'codex_dialogue_simulation',
        'remaining_jobs': 3 - state['round'], 'previous_feedback': feedback,
        'source': (root / 'task.py').read_text(encoding='utf-8'),
    }
    state['request_id'] = request['request_id']
    state['status'] = 'waiting_response' if state['round'] == 1 else 'failed_awaiting_repair'
    atomic_json(root / f"request-{state['round']}.json", request)
    atomic_json(root / 'request.json', request)
    atomic_json(root / 'state.json', state)
    return request


def init_run(root):
    root = Path(root).absolute()
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    (root / 'task.py').write_text(INITIAL, encoding='utf-8')
    state = {'schema_version': VERSION, 'run_id': uuid4().hex, 'revision': 1, 'round': 1,
             'status': 'initializing', 'driver_source': 'codex_dialogue_simulation',
             'model_calls': 0, 'api_cost': 0, 'processed': {}}
    create_request(root, state)
    return state


def process_response(root, response):
    root = Path(root).resolve(strict=True)
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_json(root / 'state.json')
        if not isinstance(response, dict):
            raise ValueError('response must be an object')
        encoded = json.dumps(response, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        rid = response.get('request_id')
        if state['status'] == 'running':
            raise RuntimeError('previous execution outcome unknown; manual reconciliation required')
        if rid in state['processed']:
            if state['processed'][rid] != digest:
                raise ValueError('request_id already consumed with different response')
            return state
        request = read_json(root / 'request.json')
        if (request.get('request_id') != state.get('request_id') or request.get('round') != state.get('round') or request.get('revision') != state.get('revision')):
            raise RuntimeError('request/state mismatch; manual reconciliation required')
        if state['status'] not in ('waiting_response', 'failed_awaiting_repair'):
            raise ValueError('run not awaiting response')
        if set(response) - {'schema_version','run_id','request_id','revision','action','content'}:
            raise ValueError('invalid response fields')
        if type(response.get('revision')) is not int or any(response.get(k) != request[k] for k in ('schema_version','run_id','request_id','revision')):
            raise ValueError('stale or mismatched response')
        action = response.get('action')
        if action not in request['allowed_actions']:
            raise ValueError('action not allowed')
        if action == 'replace_and_run':
            content = response.get('content')
            if not isinstance(content, str) or not content or len(content.encode()) > MAX_SOURCE_BYTES:
                raise ValueError('invalid source content')
        elif 'content' in response:
            raise ValueError('unexpected content')
        round_no = state['round']
        # Persist an uncertain in-flight state before any response/source mutation.
        # If the process dies at any later point, it must never auto-replay.
        state['status'] = 'running'
        state['processed'][rid] = digest
        atomic_json(root / 'state.json', state)
        atomic_json(root / f'response-{round_no}.json', response)
        atomic_json(root / f'response-meta-{round_no}.json', {'received_at_unix': time.time(), 'request_id': rid, 'response_sha256': digest})
        if action == 'replace_and_run':
            original = (root / 'task.py').read_text(encoding='utf-8')
            patch = ''.join(difflib.unified_diff(original.splitlines(True), content.splitlines(True), fromfile='a/task.py', tofile='b/task.py'))
            (root / f'patch-{round_no}.diff').write_text(patch, encoding='utf-8')
            tmp = root / '.task.py.pending'
            tmp.write_text(content, encoding='utf-8')
            os.replace(tmp, root / 'task.py')
        try:
            feedback = run_fixture((root / 'task.py').read_text(encoding='utf-8'), root / f'job-{round_no}')
        except BaseException as exc:
            state['status'] = 'blocked'
            state['error_type'] = type(exc).__name__
            atomic_json(root / 'state.json', state)
            raise
        feedback['round'] = round_no
        feedback['source_sha256'] = hashlib.sha256((root / 'task.py').read_bytes()).hexdigest()
        feedback['recorded_at_unix'] = time.time()
        atomic_json(root / f'feedback-{round_no}.json', feedback)
        if feedback.get('status') in ('blocked', 'setup_failed', 'sandbox_unavailable', 'timed_out'):
            state['status'] = 'blocked'
            state['feedback'] = feedback
            atomic_json(root / 'state.json', state)
        elif round_no == 1 and feedback.get('exit_code') not in (None, 0):
            state['round'] = 2
            state['feedback'] = feedback
            create_request(root, state, feedback)
        else:
            passed = round_no == 2 and feedback.get('exit_code') == 0 and feedback.get('stdout', '').strip() == '2'
            if passed:
                evaluation = evaluate_fixture((root / 'task.py').read_text(encoding='utf-8'), root / 'evaluation')
                atomic_json(root / 'evaluation.json', evaluation)
                passed = evaluation['passed']
                state['independent_fixture_check'] = evaluation
            state['status'] = 'completed' if passed else 'blocked'
            state['feedback'] = feedback
            atomic_json(root / 'state.json', state)
        return state


def queue_response(root, response):
    """Atomically enqueue one dialogue response for the D10 worker, never execute it."""
    root = Path(root).resolve(strict=True)
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_json(root / 'state.json')
        request = read_json(root / 'request.json')
        if state['status'] not in ('waiting_response', 'failed_awaiting_repair'):
            raise ValueError('run not awaiting response')
        if request.get('request_id') != state.get('request_id') or request.get('round') != state.get('round'):
            raise RuntimeError('request/state mismatch; manual reconciliation required')
        if not isinstance(response, dict) or set(response) - {'schema_version','run_id','request_id','revision','action','content'}:
            raise ValueError('invalid response fields')
        if type(response.get('revision')) is not int or any(response.get(k) != request[k] for k in ('schema_version','run_id','request_id','revision')):
            raise ValueError('stale or mismatched response')
        action = response.get('action')
        if action not in request['allowed_actions']:
            raise ValueError('action not allowed')
        if action == 'replace_and_run':
            content = response.get('content')
            if not isinstance(content, str) or not content or len(content.encode()) > MAX_SOURCE_BYTES:
                raise ValueError('invalid source content')
        elif 'content' in response:
            raise ValueError('unexpected content')
        incoming = root / 'incoming.json'
        if incoming.exists():
            previous = read_json(incoming)
            if previous == response:
                return {'request_id': request['request_id'], 'status': 'already_queued'}
            old_id = previous.get('request_id') if isinstance(previous, dict) else None
            if old_id not in state.get('processed', {}):
                raise ValueError('unconsumed response already queued')
        atomic_json(incoming, response)
        atomic_json(root / f"queued-{request['round']}.json", {'request_id': request['request_id'], 'queued_at_unix': time.time()})
        return {'request_id': request['request_id'], 'status': 'queued'}


def read_request(root):
    root = Path(root).resolve(strict=True)
    request = read_json(root / 'request.json')
    atomic_json(root / f"read-{request['round']}.json", {'request_id': request['request_id'], 'read_at_unix': time.time(), 'driver_source': 'codex_dialogue_simulation'})
    return request


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    create = sub.add_parser('init'); create.add_argument('run_dir')
    process = sub.add_parser('process'); process.add_argument('run_dir'); process.add_argument('response_json')
    status = sub.add_parser('status'); status.add_argument('run_dir')
    read = sub.add_parser('read-request'); read.add_argument('run_dir')
    queue = sub.add_parser('queue-response'); queue.add_argument('run_dir'); queue.add_argument('response_json')
    args = p.parse_args()
    result = init_run(args.run_dir) if args.cmd == 'init' else process_response(args.run_dir, read_json(Path(args.response_json))) if args.cmd == 'process' else queue_response(args.run_dir, read_json(Path(args.response_json))) if args.cmd == 'queue-response' else read_request(args.run_dir) if args.cmd == 'read-request' else read_json(Path(args.run_dir) / 'state.json')
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
