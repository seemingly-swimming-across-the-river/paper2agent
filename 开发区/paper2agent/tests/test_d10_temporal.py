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
        # Queue twice while the Worker is stopped, so the duplicate is real and
        # cannot race a consuming activity.
        first = bridge.read_request(root)
        reply1 = {k: first[k] for k in ('schema_version', 'run_id', 'request_id', 'revision')} | {'action': 'run'}
        assert bridge.queue_response(root, reply1)['status'] == 'queued'
        assert bridge.queue_response(root, reply1)['status'] == 'already_queued'
        async with worker():
            for _ in range(150):
                state = bridge.read_json(root / 'state.json')
                if state['status'] in ('failed_awaiting_repair', 'blocked'):
                    break
                await asyncio.sleep(0.1)
            assert state['status'] == 'failed_awaiting_repair', state
            assert state['feedback']['sandbox_started'] is True
            assert state['feedback']['exit_code'] != 0
            assert 'NameError' in state['feedback']['stderr']
        # The second response is authored from the real first failure; the
        # executor and the separate fixed synthetic evaluator both run for real.
        second = bridge.read_request(root)
        assert second['previous_feedback']['stderr'] == state['feedback']['stderr']
        reply2 = {k: second[k] for k in ('schema_version', 'run_id', 'request_id', 'revision')} | {
            'action': 'replace_and_run',
            'content': 'def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n',
        }
        assert bridge.queue_response(root, reply2)['status'] == 'queued'
        assert bridge.queue_response(root, reply2)['status'] == 'already_queued'
        async with worker():
            assert (await asyncio.wait_for(handle.result(), 30))['status'] == 'completed'
        final = bridge.read_json(root / 'state.json')
        assert final['run_id'] == ids['run_id']
        assert final['status'] == 'completed'
        assert final['feedback']['sandbox_started'] is True
        assert final['feedback']['exit_code'] == 0
        assert final['independent_fixture_check']['passed'] is True
        assert bridge.read_json(root / 'evaluation.json')['passed'] is True
        assert set(final['processed']) == {first['request_id'], second['request_id']}
        assert sorted(p.name for p in root.glob('job-*')) == ['job-1', 'job-2']
        assert (root / 'patch-2.diff').is_file()
        assert final['model_calls'] == 0 and final['api_cost'] == 0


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
