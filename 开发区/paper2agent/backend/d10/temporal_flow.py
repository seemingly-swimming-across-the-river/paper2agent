"""Temporal adapter for the local Codex dialogue fixture, not a general runner.

No workflow timeout or user cancellation is implemented. A failed or uncertain
activity is never retried and requires manual reconciliation.
"""
from datetime import timedelta
from temporalio import activity, workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import asyncio
    import fcntl
    import hashlib
    import json
    import os
    import re
    from pathlib import Path
    from backend.config import Settings
    from backend.d10 import dialogue_bridge as bridge


def _root(ids, database):
    if not isinstance(ids, dict) or set(ids) != {'account_id', 'run_id'}:
        raise ValueError('expected account_id and run_id')
    if any(not isinstance(ids[k], str) or not re.fullmatch(r'[0-9a-f]{32}', ids[k]) for k in ids):
        raise ValueError('invalid identifier')
    base = Path(database).absolute().parent
    paths = [base / 'd10-runs', base / 'd10-runs' / ids['account_id'],
             base / 'd10-runs' / ids['account_id'] / ids['run_id']]
    if any(p.is_symlink() or not p.is_dir() for p in paths):
        raise ValueError('invalid run directory')
    root = paths[-1]
    if root.resolve() != root:
        raise ValueError('run directory escapes configured path')
    return root


def _read(root, name):
    path = root / name
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError('invalid bridge file')
    return json.loads(path.read_text(encoding='utf-8'))


def _inspect(ids, database):
    root = _root(ids, database)
    state = _read(root, 'state.json')
    if not isinstance(state, dict) or state.get('run_id') != ids['run_id']:
        raise ValueError('invalid run state')
    status = state.get('status')
    if status in ('completed', 'blocked'):
        return {'status': status}
    if status == 'running':
        return {'status': 'unknown'}
    if status not in ('waiting_response', 'failed_awaiting_repair'):
        return {'status': 'unknown'}
    request = _read(root, 'request.json')
    if not isinstance(request, dict) or any(request.get(k) != state.get(k) for k in ('run_id', 'request_id', 'revision', 'round')):
        return {'status': 'unknown'}
    incoming = root / 'incoming.json'
    if not incoming.exists() and not incoming.is_symlink():
        return {'status': 'waiting'}
    try:
        response = _read(root, 'incoming.json')
    except (ValueError, OSError, json.JSONDecodeError):
        return {'status': 'waiting'}
    if not isinstance(response, dict) or any(response.get(k) != request.get(k) for k in ('schema_version', 'run_id', 'request_id', 'revision')):
        return {'status': 'waiting'}
    return {'status': 'ready'}


def _apply(ids, database):
    # Recheck after the workflow schedules this activity. A stale response is
    # left untouched and cannot launch a job for the new request.
    if _inspect(ids, database)['status'] != 'ready':
        return {'status': 'not_ready'}
    root = _root(ids, database)
    incoming = root / 'incoming.json'
    response = _read(root, 'incoming.json')
    original = incoming.read_bytes()
    if json.loads(original) != response:
        raise ValueError('incoming response changed while being read')
    digest = hashlib.sha256(original).digest()
    state = bridge.process_response(root, response)
    # The queue writer also takes this lock. Delete only the response actually
    # processed, never a newer response delivered during the lock gap.
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if incoming.is_file() and not incoming.is_symlink():
            if hashlib.sha256(incoming.read_bytes()).digest() == digest:
                incoming.unlink()
    return {'status': state['status']}


def _mark_uncertain(ids, database):
    root = _root(ids, database)
    lock_path = root / '.lock'
    if lock_path.is_symlink():
        return {'status': 'unknown'}
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # A possibly live job owns the lock. Never alter its state.
            return {'status': 'unknown'}
        state = _read(root, 'state.json')
        if state.get('status') in ('completed', 'blocked'):
            return {'status': state['status']}
        state['status'] = 'blocked'
        state['error_type'] = 'TemporalOutcomeUnknownManualReconciliation'
        bridge.atomic_json(root / 'state.json', state)
        return {'status': 'blocked'}


class D10Activities:
    def __init__(self, settings=None):
        self.database = (settings or Settings()).database

    @activity.defn(name='d10_inspect')
    async def inspect(self, ids):
        return await asyncio.to_thread(_inspect, ids, self.database)

    @activity.defn(name='d10_apply')
    async def apply(self, ids):
        return await asyncio.to_thread(_apply, ids, self.database)

    @activity.defn(name='d10_mark_uncertain')
    async def mark_uncertain(self, ids):
        return await asyncio.to_thread(_mark_uncertain, ids, self.database)


@workflow.defn
class D10Workflow:
    @workflow.run
    async def run(self, ids: dict):
        while True:
            try:
                result = await workflow.execute_activity(
                    'd10_inspect', ids, start_to_close_timeout=timedelta(seconds=10),
                    retry_policy=RetryPolicy(maximum_attempts=1))
                status = result['status']
                if status in ('completed', 'blocked'):
                    return result
                if status == 'unknown':
                    break
                if status == 'ready':
                    # This activity can run real code. It must never retry.
                    await workflow.execute_activity(
                        'd10_apply', ids, start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=RetryPolicy(maximum_attempts=1))
                await workflow.sleep(1)
            except Exception:
                break
        try:
            return await workflow.execute_activity(
                'd10_mark_uncertain', ids, start_to_close_timeout=timedelta(seconds=10),
                retry_policy=RetryPolicy(maximum_attempts=1))
        except Exception:
            return {'status': 'unknown'}
