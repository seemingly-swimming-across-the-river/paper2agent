"""D10 paid3 stage logic; all model traffic is replaced locally."""
import asyncio
import json
import os
from uuid import uuid4

import pytest
from backend.config import Settings
from backend.paid3 import synthetic, provider
from backend.paid3.flow import Paid3Activities, Paid3Workflow
from backend.api import paid3_gate

SOURCE = 'def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n'
SPEC = {'task': 'add', 'operation': 'addition', 'entrypoint': 'add'}


@pytest.fixture
def context(tmp_path):
    ids = {'account_id': 'a' * 32, 'run_id': 'b' * 32}
    root = tmp_path / 'paid3-runs' / ids['account_id'] / ids['run_id']
    root.mkdir(parents=True)
    synthetic.init_run(root, ids)
    key = tmp_path / 'key'
    key.write_text('test-key')
    key.chmod(0o600)
    return tmp_path, root, ids, key


def sandbox(source, directory):
    directory.mkdir()
    preflight = "sandbox-ready" in source
    return {'status': 'succeeded', 'sandbox_started': True, 'exit_code': 0,
            'stdout': 'sandbox-ready\n' if preflight else '2\n'}


def evaluator(source, directory):
    directory.mkdir()
    assert source == SOURCE
    return {'passed': True, 'expected_private': 'fixture-private-marker'}


def fake_provider(calls):
    def call(ledger, stage, public_data, key, **kwargs):
        assert key == 'test-key'
        assert 'fixture-private-marker' not in json.dumps(public_data)
        calls.append((stage, public_data))
        return {'intake': SPEC, 'coding': {'source': SOURCE},
                'evaluation': {'summary': 'synthetic-only'}}[stage]
    return call


def run_stage(context, stage, **kwargs):
    tmp, _, ids, key = context
    return synthetic.process_stage(ids, str(tmp / 'db.sqlite'), str(tmp / 'ledger'),
                                   str(key), stage, sandbox=sandbox, evaluator=evaluator, **kwargs)


def test_three_nodes_actual_dataflow_and_duplicate_is_idempotent(context, monkeypatch):
    calls = []
    monkeypatch.setattr(provider, 'call', fake_provider(calls))
    for stage in synthetic.STAGES:
        assert run_stage(context, stage)['status'] == 'succeeded'
    assert run_stage(context, 'intake')['status'] == 'succeeded'
    assert [x[0] for x in calls] == list(synthetic.STAGES)
    assert calls[1][1] == {'spec': SPEC}
    assert calls[2][1] == {'spec': SPEC, 'source': SOURCE, 'execution_status': 'succeeded'}
    root = context[1]
    state = json.loads((root / 'state.json').read_text())
    assert state['status'] == 'completed' and state['model_calls'] == 3
    assert state['actual_cost_yuan'] is None
    assert [s['status'] for s in state['stages']] == ['succeeded'] * 3
    assert json.loads((root / 'manifest.json').read_text())['sandbox_started'] is True
    assert json.loads((root / 'evaluation.json').read_text())['expected_private'] == 'fixture-private-marker'


def test_unknown_provider_result_blocks_repeat_and_downstream(context, monkeypatch):
    calls = []
    def lost(*args, **kwargs):
        calls.append(1)
        raise TimeoutError('secret must not persist')
    monkeypatch.setattr(provider, 'call', lost)
    with pytest.raises(RuntimeError):
        run_stage(context, 'intake')
    with pytest.raises(RuntimeError):
        run_stage(context, 'intake')
    with pytest.raises(RuntimeError):
        run_stage(context, 'coding')
    state = json.loads((context[1] / 'state.json').read_text())
    assert state['status'] == 'blocked' and state['attempted_model_calls'] == 1
    assert len(calls) == 1 and 'secret' not in json.dumps(state)


def test_reject_wrong_stage_and_unsafe_source(context, monkeypatch):
    calls = []
    monkeypatch.setattr(provider, 'call', fake_provider(calls))
    with pytest.raises(RuntimeError):
        run_stage(context, 'coding')
    assert not calls
    for source in ['import os\nos.system("id")', 'def add(a,b): return a-b\nprint(add(1,1))']:
        with pytest.raises(ValueError):
            synthetic._validate_source(source)


def test_preflight_failure_happens_before_any_billable_request(context, monkeypatch):
    calls = []
    monkeypatch.setattr(provider, 'call', fake_provider(calls))
    tmp, root, ids, key = context
    def unavailable(*args):
        return {'status': 'sandbox_unavailable', 'sandbox_started': False}
    with pytest.raises(RuntimeError):
        synthetic.process_stage(ids, str(tmp / 'db.sqlite'), str(tmp / 'ledger'), str(key),
                                'intake', sandbox=unavailable, evaluator=evaluator)
    state = json.loads((root / 'state.json').read_text())
    assert state['attempted_model_calls'] == 0 and not calls


def authorize_for_test(context, monkeypatch):
    tmp, root, ids, key = context
    ledger = tmp / 'ledger'
    ledger.mkdir()
    monkeypatch.setattr(provider, 'AUTHORIZED_LEDGER_DIR', ledger)
    settings = Settings(database=str(tmp / 'db.sqlite'))
    auth = tmp / 'authorization.json'
    auth.write_text(json.dumps(ids | {'database': str((tmp / 'db.sqlite').resolve()),
        'ledger': str(ledger.resolve()), 'temporal_address': settings.temporal_address,
        'namespace': settings.namespace, 'queue': settings.queue}))
    auth.chmod(0o600)
    monkeypatch.setenv('P2A_PAID3_AUTH_FILE', str(auth))
    monkeypatch.setenv('P2A_PAID3_LEDGER', str(ledger))
    monkeypatch.setenv('P2A_PAID3_KEY_FILE', str(key))
    grant = paid3_gate.config(settings)
    assert grant is not None and paid3_gate.claim(grant)
    return settings


@pytest.mark.skipif(os.getenv('P2A_TEMPORAL_TEST') != '1', reason='explicit local Temporal test')
async def test_temporal_three_stages_with_mock_provider(context, monkeypatch):
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker
    tmp, root, ids, key = context
    calls = []
    monkeypatch.setattr(provider, 'call', fake_provider(calls))
    settings = authorize_for_test(context, monkeypatch)
    acts = Paid3Activities(settings, ledger_dir=str(tmp / 'ledger'),
                           key_file=str(key), sandbox=sandbox, evaluator=evaluator)
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1',
                                                      dev_server_database_filename=str(tmp / 'temporal.sqlite')) as env:
        queue = 'paid3-' + uuid4().hex
        async with Worker(env.client, task_queue=queue, workflows=[Paid3Workflow],
                          activities=[acts.intake, acts.coding, acts.evaluation, acts.mark_uncertain]):
            handle = await env.client.start_workflow(Paid3Workflow.run, ids, id='paid3-' + ids['run_id'], task_queue=queue)
            assert (await asyncio.wait_for(handle.result(), 30))['status'] == 'completed'
    assert [x[0] for x in calls] == list(synthetic.STAGES)
    assert json.loads((root / 'state.json').read_text())['status'] == 'completed'


@pytest.mark.skipif(os.getenv('P2A_TEMPORAL_TEST') != '1', reason='explicit local Temporal test')
async def test_temporal_unknown_call_is_not_retried(context, monkeypatch):
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker
    tmp, root, ids, key = context
    calls = []
    def fail(*args, **kwargs):
        calls.append(1)
        raise TimeoutError('network')
    monkeypatch.setattr(provider, 'call', fail)
    settings = authorize_for_test(context, monkeypatch)
    acts = Paid3Activities(settings, ledger_dir=str(tmp / 'ledger'),
                           key_file=str(key), sandbox=sandbox, evaluator=evaluator)
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1',
                                                      dev_server_database_filename=str(tmp / 'temporal.sqlite')) as env:
        queue = 'paid3-' + uuid4().hex
        async with Worker(env.client, task_queue=queue, workflows=[Paid3Workflow],
                          activities=[acts.intake, acts.coding, acts.evaluation, acts.mark_uncertain]):
            handle = await env.client.start_workflow(Paid3Workflow.run, ids, id='paid3-' + ids['run_id'], task_queue=queue)
            assert (await asyncio.wait_for(handle.result(), 30))['status'] == 'blocked'
    assert len(calls) == 1
    assert json.loads((root / 'state.json').read_text())['status'] == 'blocked'

@pytest.mark.skipif(os.getenv('P2A_TEMPORAL_TEST') != '1', reason='explicit local Temporal test')
async def test_temporal_real_provider_adapter_with_fake_transport_and_real_sandbox(context, monkeypatch):
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker
    tmp, root, ids, key = context
    old = tmp / 'old' / 'ledger.json'
    old.parent.mkdir()
    rows = [{'attempt_id': str(i) * 32, 'phase': i, 'model': provider.MODEL,
             'provider_reported_model': provider.MODEL, 'status': 'completed',
             'pricing_input_yuan_per_million': '9', 'pricing_output_yuan_per_million': '27',
             'http_status': 200, 'input_tokens': 100, 'output_tokens': 10,
             'estimated_cost_yuan': '0.00117', 'payload_sha256': str(i) * 64}
            for i in (1, 2)]
    old.write_text(json.dumps({'schema_version': '1.0.0', 'limit_yuan': '1', 'attempts': rows}))
    ledger = tmp / 'ledger'
    monkeypatch.setattr(provider, 'PRIOR_LEDGER', old)
    monkeypatch.setattr(provider, 'AUTHORIZED_LEDGER_DIR', ledger)
    provider.initialize(ledger, old)
    settings = Settings(database=str(tmp / 'db.sqlite'))
    auth = tmp / 'authorization.json'
    auth.write_text(json.dumps(ids | {'database': str((tmp / 'db.sqlite').resolve()),
        'ledger': str(ledger.resolve()), 'temporal_address': settings.temporal_address,
        'namespace': settings.namespace, 'queue': settings.queue}))
    auth.chmod(0o600)
    monkeypatch.setenv('P2A_PAID3_AUTH_FILE', str(auth))
    monkeypatch.setenv('P2A_PAID3_LEDGER', str(ledger))
    monkeypatch.setenv('P2A_PAID3_KEY_FILE', str(key))
    grant = paid3_gate.config(settings)
    assert grant is not None and paid3_gate.claim(grant)
    payloads = []
    responses = [SPEC, {'source': SOURCE}, {'summary': '固定合成任务'}]
    def transport(payload, secret, timeout):
        assert secret == 'test-key' and timeout == 30
        serialized = json.dumps(payload, ensure_ascii=False)
        assert str(tmp) not in serialized and 'expected_stdout' not in serialized
        payloads.append(payload)
        return {'id': 'fake-response', 'model': provider.MODEL,
                'usage': {'prompt_tokens': 100, 'completion_tokens': 10},
                'choices': [{'message': {'content': json.dumps(responses[len(payloads) - 1])}}],
                '_p2a_http': {'status': 200, 'request_id': 'fake-request'}}
    acts = Paid3Activities(settings, ledger_dir=str(ledger), key_file=str(key), transport=transport)
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1',
                                                      dev_server_database_filename=str(tmp / 'temporal.sqlite')) as env:
        queue = 'paid3-' + uuid4().hex
        async with Worker(env.client, task_queue=queue, workflows=[Paid3Workflow],
                          activities=[acts.intake, acts.coding, acts.evaluation, acts.mark_uncertain]):
            handle = await env.client.start_workflow(Paid3Workflow.run, ids, id='paid3-' + ids['run_id'], task_queue=queue)
            assert (await asyncio.wait_for(handle.result(), 30))['status'] == 'completed'
    assert len(payloads) == 3
    assert [r['stage'] for r in json.loads((ledger / 'ledger.json').read_text())['attempts']] == list(synthetic.STAGES)
    assert json.loads((root / 'evaluation.json').read_text())['passed'] is True
    assert json.loads((root / 'job' / 'feedback.json').read_text())['sandbox_started'] is True
