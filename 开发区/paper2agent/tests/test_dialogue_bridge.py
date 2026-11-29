import json
import pytest
from backend.d10 import dialogue_bridge as bridge


def reply(request, action, **kwargs):
    return dict(schema_version=request['schema_version'], run_id=request['run_id'],
                request_id=request['request_id'], revision=request['revision'], action=action, **kwargs)


def test_two_rounds_and_idempotency(tmp_path, monkeypatch):
    calls = []
    def runner(source, job_dir):
        calls.append((source, job_dir))
        if len(calls) == 1:
            return {'status': 'failed', 'exit_code': 1, 'stdout': '', 'stderr': 'NameError: missing_total'}
        return {'status': 'succeeded', 'exit_code': 0, 'stdout': '2\n', 'stderr': ''}
    monkeypatch.setattr(bridge, 'run_fixture', runner)
    monkeypatch.setattr(bridge, 'evaluate_fixture', lambda source, path: {'passed': True})
    root = tmp_path / 'run'
    bridge.init_run(root)
    first = bridge.read_json(root / 'request.json')
    a = reply(first, 'run')
    state = bridge.process_response(root, a)
    assert state['status'] == 'failed_awaiting_repair'
    assert bridge.process_response(root, a)['round'] == 2 and len(calls) == 1
    with pytest.raises(ValueError):
        bridge.process_response(root, {**a, 'content': 'different'})
    second = bridge.read_json(root / 'request.json')
    assert second['previous_feedback']['stderr'].startswith('NameError')
    state = bridge.process_response(root, reply(second, 'replace_and_run', content='print(2)\n'))
    assert state['status'] == 'completed' and state['model_calls'] == 0
    assert state['independent_fixture_check']['passed'] and len(calls) == 2


def test_stale_and_invalid_response_do_not_execute(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: pytest.fail('must not execute'))
    root = tmp_path / 'run'; bridge.init_run(root)
    request = bridge.read_json(root / 'request.json')
    with pytest.raises(ValueError): bridge.process_response(root, {**reply(request, 'run'), 'revision': 2})
    with pytest.raises(ValueError): bridge.process_response(root, reply(request, 'replace_and_run', content='print(2)'))
    assert bridge.read_json(root / 'state.json')['status'] == 'waiting_response'


def test_sandbox_failure_does_not_advance(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: {'status': 'sandbox_unavailable', 'exit_code': None, 'stdout': '', 'stderr': 'unavailable'})
    root = tmp_path / 'run'; bridge.init_run(root)
    request = bridge.read_json(root / 'request.json')
    result = bridge.process_response(root, reply(request, 'run'))
    assert result['status'] == 'blocked' and result['round'] == 1


def test_running_state_does_not_replay_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: pytest.fail('must not execute'))
    root = tmp_path / 'run'; bridge.init_run(root)
    req = bridge.read_json(root / 'request.json'); state = bridge.read_json(root / 'state.json')
    state['status'] = 'running'; bridge.atomic_json(root / 'state.json', state)
    with pytest.raises(RuntimeError): bridge.process_response(root, reply(req, 'run'))


def test_evaluator_rejects_hardcoded_and_checks_multiple_cases(tmp_path, monkeypatch):
    from backend.d10 import evaluator
    result = evaluator.evaluate_fixture('def add(a, b):\n    return 2\n\nprint(add(1, 1))\n', tmp_path / 'bad')
    assert not result['passed'] and not result['structure_ok']
    monkeypatch.setattr(evaluator, 'run_fixture', lambda source, job: {'status': 'succeeded', 'exit_code': 0, 'stdout': '2\n0\n1\n3\n'})
    result = evaluator.evaluate_fixture('def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n', tmp_path / 'good')
    assert result['passed'] and result['structure_ok']


def test_request_state_mismatch_blocks_before_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: pytest.fail('must not execute'))
    root = tmp_path / 'run'; bridge.init_run(root)
    req = bridge.read_json(root / 'request.json')
    state = bridge.read_json(root / 'state.json'); state['request_id'] = 'different'
    bridge.atomic_json(root / 'state.json', state)
    with pytest.raises(RuntimeError, match='mismatch'): bridge.process_response(root, reply(req, 'run'))


def test_replayed_inflight_response_does_not_execute(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: pytest.fail('must not execute'))
    root = tmp_path / 'run'; bridge.init_run(root)
    req = bridge.read_json(root / 'request.json'); response = reply(req, 'run')
    digest = hashlib.sha256(json.dumps(response, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    state = bridge.read_json(root / 'state.json'); state['status'] = 'running'; state['processed'][req['request_id']] = digest
    bridge.atomic_json(root / 'state.json', state)
    with pytest.raises(RuntimeError, match='unknown'): bridge.process_response(root, response)


def test_queue_never_executes_and_reuses_exact_response(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, 'run_fixture', lambda *a: pytest.fail('queue must not execute'))
    root = tmp_path / 'run'; bridge.init_run(root); req = bridge.read_request(root)
    response = reply(req, 'run')
    assert bridge.queue_response(root, response)['status'] == 'queued'
    assert bridge.queue_response(root, response)['status'] == 'already_queued'
    with pytest.raises(ValueError): bridge.queue_response(root, {**response, 'action':'other'})
    assert bridge.read_json(root / 'state.json')['status'] == 'waiting_response'
    assert (root / 'read-1.json').exists() and (root / 'queued-1.json').exists()
