import asyncio
import fcntl
import json
import os
from uuid import uuid4

import pytest
from backend.config import Settings
from backend.d10 import dialogue_bridge as bridge
from backend.d10.temporal_flow import _inspect, _apply, _mark_uncertain, D10Activities, D10Workflow


@pytest.fixture
def run(tmp_path):
    account = 'a' * 32
    parent = tmp_path / 'd10-runs' / account
    parent.mkdir(parents=True)
    temporary = parent / 'new'
    state = bridge.init_run(temporary)
    root = parent / state['run_id']
    temporary.rename(root)
    ids = {'account_id': account, 'run_id': state['run_id']}
    return root, ids, str(tmp_path / 'state.sqlite')


def response(root):
    req = bridge.read_json(root / 'request.json')
    return {k: req[k] for k in ('schema_version', 'run_id', 'request_id', 'revision')} | {'action': 'run'}


def test_wait_match_and_stale_response(run, monkeypatch):
    root, ids, db = run
    called = []
    monkeypatch.setattr(bridge, 'run_fixture', lambda *args: called.append(args) or {'status': 'failed', 'exit_code': 1, 'stdout': '', 'stderr': 'NameError'})
    assert _inspect(ids, db)['status'] == 'waiting'
    req = response(root)
    bridge.atomic_json(root / 'incoming.json', req | {'request_id': 'f' * 32})
    assert _inspect(ids, db)['status'] == 'waiting' and not called
    bridge.atomic_json(root / 'incoming.json', req)
    assert _inspect(ids, db)['status'] == 'ready'
    assert _apply(ids, db)['status'] == 'failed_awaiting_repair'
    assert len(called) == 1
    assert not (root / 'incoming.json').exists()
    assert _inspect(ids, db)['status'] == 'waiting'
    assert _apply(ids, db)['status'] == 'not_ready' and len(called) == 1


def test_unknown_and_path_rejection(run, tmp_path):
    root, ids, db = run
    state = bridge.read_json(root / 'state.json')
    state['status'] = 'running'
    bridge.atomic_json(root / 'state.json', state)
    assert _inspect(ids, db)['status'] == 'unknown'
    assert _mark_uncertain(ids, db)['status'] == 'blocked'
    assert bridge.read_json(root / 'state.json')['error_type'] == 'TemporalOutcomeUnknownManualReconciliation'
    for bad in ({'account_id': '../x', 'run_id': ids['run_id']}, {'account_id': ids['account_id'], 'run_id': ids['run_id'], 'path': '/etc'}):
        with pytest.raises(ValueError): _inspect(bad, db)
    (root / 'state.json').unlink()
    (root / 'state.json').symlink_to(tmp_path / 'state.sqlite')
    with pytest.raises(ValueError): _inspect(ids, db)


def test_uncertain_does_not_change_state_while_lock_is_held(run):
    root, ids, db = run
    state = bridge.read_json(root / 'state.json')
    state['status'] = 'running'
    bridge.atomic_json(root / 'state.json', state)
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert _mark_uncertain(ids, db)['status'] == 'unknown'
        assert bridge.read_json(root / 'state.json')['status'] == 'running'


@pytest.mark.skipif(os.getenv('P2A_TEMPORAL_TEST') != '1', reason='explicit local Temporal integration test')
async def test_wait_worker_restart_and_complete(run):
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker
    root, ids, db = run
    acts = D10Activities(Settings(database=db))
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1', dev_server_database_filename=str(root.parent.parent.parent / 'temporal.sqlite')) as env:
        queue = 'd10-' + uuid4().hex
        def worker():
            return Worker(env.client, task_queue=queue, workflows=[D10Workflow], activities=[acts.inspect, acts.apply, acts.mark_uncertain])
        async with worker():
            handle = await env.client.start_workflow(D10Workflow.run, ids, id='d10-' + ids['run_id'], task_queue=queue)
            await asyncio.sleep(2)
            assert bridge.read_json(root / 'state.json')['status'] == 'waiting_response'
        # Same history survives Worker replacement; complete state is observed
        # without launching any code in this test.
        state = bridge.read_json(root / 'state.json')
        state['status'] = 'completed'
        bridge.atomic_json(root / 'state.json', state)
        async with worker():
            assert (await asyncio.wait_for(handle.result(), 20))['status'] == 'completed'


@pytest.mark.skipif(os.getenv('P2A_TEMPORAL_TEST') != '1', reason='explicit local Temporal integration test')
async def test_failed_activity_never_retries_and_marks_unknown(run):
    from temporalio import activity
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker
    root, ids, db = run
    bridge.atomic_json(root / 'incoming.json', response(root))
    calls = []
    class FailingActivities(D10Activities):
        @activity.defn(name='d10_apply')
        async def fail_after_start(self, params):
            calls.append(params)
            state = bridge.read_json(root / 'state.json')
            state['status'] = 'running'
            bridge.atomic_json(root / 'state.json', state)
            raise RuntimeError('simulated lost execution outcome')
    acts = FailingActivities(Settings(database=db))
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1', dev_server_database_filename=str(root.parent.parent.parent / 'temporal.sqlite')) as env:
        queue = 'd10-' + uuid4().hex
        async with Worker(env.client, task_queue=queue, workflows=[D10Workflow], activities=[acts.inspect, acts.fail_after_start, acts.mark_uncertain]):
            handle = await env.client.start_workflow(D10Workflow.run, ids, id='d10-' + ids['run_id'], task_queue=queue)
            assert (await asyncio.wait_for(handle.result(), 20))['status'] == 'blocked'
    assert len(calls) == 1
    assert bridge.read_json(root / 'state.json')['error_type'] == 'TemporalOutcomeUnknownManualReconciliation'
