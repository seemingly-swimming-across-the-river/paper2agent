import json
import os
from pathlib import Path

import pytest
from backend.d10 import paid_provider as paid


def ok(payload, key, timeout):
    assert key == 'only-in-memory'
    assert payload['model'] == 'deepseek-v4-pro'
    assert payload['thinking'] == {'type': 'disabled'}
    assert payload['stream'] is False
    assert payload['max_tokens'] == 512
    assert 'tools' not in payload
    assert all('/home/' not in m['content'] and '/tmp/' not in m['content'] for m in payload['messages'])
    if 'action must be' in payload['messages'][-1]['content']:
        action = {'action': 'run'}
    else:
        action = {'action': 'replace_and_run', 'content': 'def add(a,b):\n return a+b\nprint(add(1,1))\n'}
    return {'id': 'test-response', 'model': 'deepseek-v4-pro', 'usage': {'prompt_tokens': 100, 'completion_tokens': 20},
            'choices': [{'message': {'content': json.dumps(action)}}]}


def call(root, phase, transport=ok, **kwargs):
    return paid.attempt(root, phase=phase, model='deepseek-v4-pro', key='only-in-memory',
                        input_yuan_per_million=kwargs.get('input', 9),
                        output_yuan_per_million=kwargs.get('output', 27), transport=transport)


def ledger(root):
    return json.loads((root / 'ledger.json').read_text())


def test_two_calls_pricing_reservation_and_no_secret(tmp_path):
    root = tmp_path / 'audit'
    assert call(root, 1) == {'action': 'run'}
    assert call(root, 2)['action'] == 'replace_and_run'
    entries = ledger(root)['attempts']
    assert len(entries) == 2 and all(e['status'] == 'completed' for e in entries)
    assert all(e['estimated_cost_yuan'] == '0.00144' and e['actual_cost_yuan'] is None for e in entries)
    assert 'only-in-memory' not in (root / 'ledger.json').read_text()
    with pytest.raises(ValueError):
        call(root, 3)


def test_uncertain_network_result_is_durable_and_blocks_retry(tmp_path):
    calls = []
    def timeout(payload, key, seconds):
        calls.append(1)
        assert ledger(tmp_path)['attempts'][0]['status'] == 'in_flight_unknown'
        raise TimeoutError('potential secret must not be persisted')
    with pytest.raises(RuntimeError):
        call(tmp_path, 1, timeout)
    entry = ledger(tmp_path)['attempts'][0]
    assert entry['status'] == 'outcome_or_cost_unknown'
    assert entry['actual_cost_yuan'] is None and entry['estimated_cost_yuan'] is None
    assert 'secret' not in (tmp_path / 'ledger.json').read_text()
    with pytest.raises(RuntimeError):
        call(tmp_path, 1, timeout)
    assert len(calls) == 1


def test_crash_state_refuses_next_attempt(tmp_path):
    (tmp_path / 'ledger.json').write_text(json.dumps({'limit_yuan': '1', 'attempts': [{'status': 'in_flight_unknown'}]}))
    with pytest.raises(RuntimeError):
        call(tmp_path, 1)


def test_bad_response_and_over_budget_fail_closed(tmp_path):
    calls = []
    def malformed(payload, key, timeout):
        calls.append(1)
        return {'usage': {'prompt_tokens': 100, 'completion_tokens': 10}, 'choices': []}
    with pytest.raises(RuntimeError):
        call(tmp_path / 'a', 1, malformed)
    assert ledger(tmp_path / 'a')['attempts'][0]['status'] == 'outcome_or_cost_unknown'
    with pytest.raises(ValueError):
        call(tmp_path / 'b', 1, malformed, input=100000)
    assert len(calls) == 1 and not (tmp_path / 'b').exists()
    with pytest.raises(ValueError):
        call(tmp_path / 'c', 2, malformed)
    assert len(calls) == 1


def test_keyfile_permissions_and_symlink(tmp_path):
    path = tmp_path / 'key'
    path.write_text('fake-key\n')
    path.chmod(0o600)
    assert paid.read_key_file(path) == 'fake-key'
    path.chmod(0o644)
    with pytest.raises(ValueError):
        paid.read_key_file(path)
    link = tmp_path / 'link'
    link.symlink_to(path)
    with pytest.raises(OSError):
        paid.read_key_file(link)


def test_payload_hash_matches_actual_serialization(tmp_path):
    import hashlib
    seen = []
    def capture(payload, key, timeout):
        seen.append(paid._payload_bytes(payload))
        return ok(payload, key, timeout)
    call(tmp_path, 1, capture)
    assert ledger(tmp_path)['attempts'][0]['payload_sha256'] == hashlib.sha256(seen[0]).hexdigest()


def test_paid_fixture_runs_only_after_real_failure(tmp_path):
    from backend.d10 import paid_fixture
    calls = []
    def synthetic_sandbox(source, job):
        calls.append(job.name)
        if job.name == 'sandbox-preflight':
            return {'sandbox_started': True, 'status': 'succeeded', 'stdout': 'sandbox-ready\n'}
        if job.name == 'job-1':
            return {'sandbox_started': True, 'status': 'failed', 'stderr': "NameError: name 'missing_total' is not defined"}
        return {'sandbox_started': True, 'status': 'succeeded'}
    def evaluation(source, job):
        assert job.name == 'independent-check' and 'return a+b' in source
        return {'passed': True, 'kind': 'test-double'}
    result = paid_fixture.run(tmp_path / 'run', lambda: 'only-in-memory', transport=ok,
                              sandbox=synthetic_sandbox, evaluator=evaluation)
    assert result['status'] == 'completed' and result['driver_source'] == 'deepseek_paid_api'
    assert result['actual_cost_yuan'] is None
    assert calls == ['sandbox-preflight', 'job-1', 'job-2']
    assert len(ledger(tmp_path / 'run' / 'provider')['attempts']) == 2
    assert (tmp_path / 'run' / 'repair.patch').exists()
    with pytest.raises(FileExistsError):
        paid_fixture.run(tmp_path / 'run', lambda: 'only-in-memory', transport=ok,
                         sandbox=synthetic_sandbox, evaluator=evaluation)


def test_paid_fixture_no_second_request_without_expected_failure(tmp_path):
    from backend.d10 import paid_fixture
    requests = []
    def counting(payload, key, timeout):
        requests.append(1)
        return ok(payload, key, timeout)
    def other_failure(source, job):
        if job.name == 'sandbox-preflight':
            return {'sandbox_started': True, 'status': 'succeeded', 'stdout': 'sandbox-ready'}
        return {'sandbox_started': True, 'status': 'failed', 'stderr': 'other failure'}
    with pytest.raises(RuntimeError):
        paid_fixture.run(tmp_path / 'run', lambda: 'only-in-memory', transport=counting, sandbox=other_failure)
    assert requests == [1]
    assert json.loads((tmp_path / 'run' / 'run-status.json').read_text())['status'] == 'blocked'


def test_paid_fixture_unavailable_sandbox_prevents_any_request(tmp_path):
    from backend.d10 import paid_fixture
    def unavailable(source, job):
        return {'sandbox_started': False, 'status': 'sandbox_unavailable', 'stdout': ''}
    def no_request(*args):
        pytest.fail('must not call provider')
    with pytest.raises(RuntimeError):
        paid_fixture.run(tmp_path / 'run', lambda: pytest.fail('must not load key'),
                         transport=no_request, sandbox=unavailable)
    assert not (tmp_path / 'run' / 'provider').exists()


def test_other_model_rejected_before_provider_or_audit(tmp_path):
    def no_request(*args):
        pytest.fail('must not call provider')
    root = tmp_path / 'audit'
    with pytest.raises(ValueError):
        paid.attempt(root, phase=1, model='deepseek-chat', key='fake',
                     input_yuan_per_million=9, output_yuan_per_million=27, transport=no_request)
    assert not root.exists()


def test_http_error_metadata_is_bounded_without_body_or_retry(tmp_path):
    count = []
    def http_failure(payload, key, timeout):
        count.append(1)
        raise paid.HTTPFailure(429, 'safe-request-id')
    with pytest.raises(RuntimeError):
        call(tmp_path, 1, http_failure)
    entry = ledger(tmp_path)['attempts'][0]
    assert entry['http_status'] == 429 and entry['http_request_id'] == 'safe-request-id'
    assert entry['actual_cost_yuan'] is None and entry['status'] == 'outcome_or_cost_unknown'
    with pytest.raises(RuntimeError):
        call(tmp_path, 1, http_failure)
    assert len(count) == 1
    assert paid.HTTPFailure(500, 'bad id with spaces').request_id is None


def test_http_success_audit_separates_identifiers(tmp_path):
    def transport(payload, key, timeout):
        result = ok(payload, key, timeout)
        result['model'] = 'deepseek-v4-pro'
        result['_p2a_http'] = {'status': 200, 'request_id': 'http-id'}
        return result
    call(tmp_path, 1, transport)
    entry = ledger(tmp_path)['attempts'][0]
    assert entry['http_status'] == 200 and entry['http_request_id'] == 'http-id'
    assert entry['provider_response_id'] == 'test-response'
    assert entry['provider_reported_model'] == 'deepseek-v4-pro'


def test_model_code_is_checked_before_sandbox_execution(tmp_path):
    from backend.d10 import paid_fixture
    jobs = []
    def malicious(payload, key, timeout):
        result = ok(payload, key, timeout)
        if 'action must be' not in payload['messages'][-1]['content']:
            result['choices'][0]['message']['content'] = json.dumps({
                'action': 'replace_and_run', 'content': 'import os\nos.system("echo unsafe")'})
        return result
    def synthetic_sandbox(source, job):
        jobs.append(job.name)
        if job.name == 'sandbox-preflight':
            return {'sandbox_started': True, 'status': 'succeeded', 'stdout': 'sandbox-ready'}
        return {'sandbox_started': True, 'status': 'failed',
                'stderr': "NameError: name 'missing_total' is not defined"}
    with pytest.raises(RuntimeError):
        paid_fixture.run(tmp_path / 'run', lambda: 'only-in-memory',
                         transport=malicious, sandbox=synthetic_sandbox)
    assert jobs == ['sandbox-preflight', 'job-1']
    assert len(ledger(tmp_path / 'run' / 'provider')['attempts']) == 2


def test_http_transport_records_header_without_reading_error_body(monkeypatch):
    import io
    import urllib.error
    from email.message import Message
    headers = Message()
    headers['x-request-id'] = 'provider-429'
    class NoBody(io.BytesIO):
        def read(self, *args):
            pytest.fail('error body must not be read')
    class ErrorOpener:
        def open(self, req, timeout):
            assert req.full_url == paid.ENDPOINT
            raise urllib.error.HTTPError(req.full_url, 429, 'unlogged', headers, NoBody(b'secret'))
    monkeypatch.setattr(paid.urllib.request, 'build_opener', lambda *args: ErrorOpener())
    with pytest.raises(paid.HTTPFailure) as caught:
        paid.https_transport({'model': 'deepseek-v4-pro'}, 'fake-key', 3)
    assert caught.value.status == 429 and caught.value.request_id == 'provider-429'


def test_http_transport_hashes_exact_sent_bytes(monkeypatch):
    import io
    import hashlib
    from email.message import Message
    expected = {'model': 'deepseek-v4-pro', 'messages': [{'content': '合成'}]}
    headers = Message()
    headers['x-request-id'] = 'http-200-id'
    class Response(io.BytesIO):
        status = 200
        def __init__(self):
            super().__init__(b'{"id":"response-1"}')
            self.headers = headers
    class SuccessOpener:
        def open(self, req, timeout):
            assert hashlib.sha256(req.data).digest() == hashlib.sha256(paid._payload_bytes(expected)).digest()
            return Response()
    monkeypatch.setattr(paid.urllib.request, 'build_opener', lambda *args: SuccessOpener())
    result = paid.https_transport(expected, 'fake-key', 3)
    assert result['_p2a_http'] == {'status': 200, 'request_id': 'http-200-id'}


@pytest.mark.parametrize('reported_model', [None, 'deepseek-chat'])
def test_mismatched_model_stops_after_first_response(tmp_path, reported_model):
    from backend.d10 import paid_fixture
    requests = []
    jobs = []
    def wrong_model(payload, key, timeout):
        requests.append(1)
        result = ok(payload, key, timeout)
        if reported_model is None:
            del result['model']
        else:
            result['model'] = reported_model
        return result
    def sandbox(source, job):
        jobs.append(job.name)
        return {'sandbox_started': True, 'status': 'succeeded', 'stdout': 'sandbox-ready'}
    with pytest.raises(RuntimeError):
        paid_fixture.run(tmp_path / 'run', lambda: 'only-in-memory',
                         transport=wrong_model, sandbox=sandbox)
    entries = ledger(tmp_path / 'run' / 'provider')['attempts']
    assert len(requests) == len(entries) == 1 and jobs == ['sandbox-preflight']
    assert entries[0]['provider_reported_model'] == reported_model
    assert entries[0]['status'] == 'model_mismatch_cost_unknown'
    assert entries[0]['estimated_cost_yuan'] is None and entries[0]['actual_cost_yuan'] is None
    assert entries[0]['input_tokens'] == 100 and entries[0]['output_tokens'] == 20
    with pytest.raises(RuntimeError):
        call(tmp_path / 'run' / 'provider', 2, wrong_model)
    assert len(requests) == 1
