import json
from decimal import Decimal
from pathlib import Path

import pytest
from backend.paid3 import provider as p

SOURCE = 'def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n'


def setup(tmp_path, monkeypatch):
    old = tmp_path / 'old' / 'ledger.json'
    old.parent.mkdir()
    rows = []
    for i in (1, 2):
        rows.append({'attempt_id': str(i) * 32, 'phase': i, 'model': p.MODEL,
                     'provider_reported_model': p.MODEL, 'status': 'completed',
                     'pricing_input_yuan_per_million': '9', 'pricing_output_yuan_per_million': '27',
                     'http_status': 200, 'input_tokens': 100, 'output_tokens': 10,
                     'estimated_cost_yuan': '0.00117', 'payload_sha256': str(i) * 64})
    old.write_text(json.dumps({'schema_version': '1.0.0', 'limit_yuan': '1', 'attempts': rows}))
    new = tmp_path / 'new' / 'provider'
    new.parent.mkdir()
    monkeypatch.setattr(p, 'PRIOR_LEDGER', old)
    monkeypatch.setattr(p, 'AUTHORIZED_LEDGER_DIR', new)
    return old, new


def transport(response):
    def run(payload, key, timeout):
        assert key == 'fake-secret' and timeout == 30
        assert payload['model'] == p.MODEL and payload['max_tokens'] == 512
        assert payload['stream'] is False and 'tools' not in payload
        assert '/home/' not in json.dumps(payload) and 'fake-secret' not in json.dumps(payload)
        return {'id': 'response-id', 'model': p.MODEL, 'usage': {'prompt_tokens': 100, 'completion_tokens': 10},
                'choices': [{'message': {'content': json.dumps(response)}}],
                '_p2a_http': {'status': 200, 'request_id': 'request-id'}}
    return run


def invoke(root, stage, data, answer):
    return p.call(root, stage, data, 'fake-secret', transport=transport(answer))


def test_three_stages_single_authorization_and_reserved_budget(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    ledger = p.initialize(root, old)
    assert len(ledger['prior_attempts']) == 2
    assert {r['reserved_yuan'] for r in ledger['prior_attempts']} == {'0.050688'}
    with pytest.raises(FileExistsError):
        p.initialize(root, old)
    spec = invoke(root, 'intake', {}, p.SPEC)
    source = invoke(root, 'coding', {'spec': spec}, {'source': SOURCE})['source']
    summary = invoke(root, 'evaluation', {'spec': spec, 'source': source, 'execution_status': 'succeeded'}, {'summary': '仅描述合成任务'})
    assert summary == {'summary': '仅描述合成任务'}
    ledger = json.loads((root / 'ledger.json').read_text())
    assert [r['stage'] for r in ledger['attempts']] == list(p.STAGES)
    assert sum(Decimal(r['reserved_yuan']) for r in ledger['prior_attempts'] + ledger['attempts']) == Decimal('0.253440')
    assert all(r['status'] == 'completed' and r['actual_cost_yuan'] is None for r in ledger['attempts'])
    assert 'fake-secret' not in json.dumps(ledger)
    with pytest.raises(ValueError):
        invoke(root, 'intake', {}, p.SPEC)


def test_unknown_outcome_is_durable_and_prevents_retry(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    sent = []
    def timeout(*_):
        sent.append(1)
        row = json.loads((root / 'ledger.json').read_text())['attempts'][0]
        assert row['status'] == 'in_flight_unknown'
        raise TimeoutError('do not expose secret')
    with pytest.raises(RuntimeError):
        p.call(root, 'intake', {}, 'fake-secret', transport=timeout)
    with pytest.raises(RuntimeError):
        p.call(root, 'intake', {}, 'fake-secret', transport=timeout)
    assert len(sent) == 1
    assert 'secret' not in (root / 'ledger.json').read_text()
    with pytest.raises(ValueError):
        p.initialize(root.parent / 'other', old)


def test_invalid_prior_does_not_consume_authorization(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    doc = json.loads(old.read_text())
    doc['attempts'][1]['status'] = 'outcome_or_cost_unknown'
    old.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        p.initialize(root, old)
    assert not (old.parent / p.MARKER_NAME).exists()
    assert not root.exists()


def test_marker_blocks_reinit_even_if_ledger_disappears(tmp_path, monkeypatch):
    import shutil
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    shutil.rmtree(root)
    with pytest.raises(FileExistsError):
        p.initialize(root, old)


def test_inputs_and_responses_fail_closed(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    with pytest.raises(ValueError):
        invoke(root, 'intake', {'paper': 'private'}, p.SPEC)
    assert json.loads((root / 'ledger.json').read_text())['attempts'] == []
    invoke(root, 'intake', {}, p.SPEC)
    with pytest.raises(ValueError):
        invoke(root, 'coding', {'spec': {'task': 'private'}}, {'source': SOURCE})
    with pytest.raises(RuntimeError):
        invoke(root, 'coding', {'spec': p.SPEC}, {'source': 'import os\nos.system("echo no")'})
    with pytest.raises(RuntimeError):
        invoke(root, 'coding', {'spec': p.SPEC}, {'source': SOURCE})


def test_evaluation_must_use_exact_upstream_source(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    invoke(root, 'intake', {}, p.SPEC)
    invoke(root, 'coding', {'spec': p.SPEC}, {'source': SOURCE})
    with pytest.raises(ValueError):
        invoke(root, 'evaluation', {'spec': p.SPEC, 'source': SOURCE + '\n', 'execution_status': 'succeeded'}, {'summary': 'x'})
    with pytest.raises(ValueError):
        invoke(root, 'evaluation', {'spec': p.SPEC, 'source': SOURCE, 'execution_status': 'succeeded', 'private_evaluation': 'hidden'}, {'summary': 'x'})
    assert len(json.loads((root / 'ledger.json').read_text())['attempts']) == 2


@pytest.mark.parametrize('model', [None, 'deepseek-chat'])
def test_model_mismatch_is_uncertain_and_blocks(tmp_path, monkeypatch, model):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    def wrong(payload, key, timeout):
        result = transport(p.SPEC)(payload, key, timeout)
        result['model'] = model
        return result
    with pytest.raises(RuntimeError):
        p.call(root, 'intake', {}, 'fake-secret', transport=wrong)
    row = json.loads((root / 'ledger.json').read_text())['attempts'][0]
    assert row['status'] == 'outcome_or_cost_unknown' and row['estimated_cost_yuan'] is None
    assert row['provider_reported_model'] == model


def test_marker_is_bound_to_prior_and_exact_directory(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    fake = old.parent / 'copy.json'
    fake.write_text(old.read_text())
    with pytest.raises(ValueError):
        p.initialize(root, fake)
    p.initialize(root, old)
    old.write_text(old.read_text() + '\n')
    with pytest.raises(ValueError):
        invoke(root, 'intake', {}, p.SPEC)


def test_request_payload_bound_before_any_payment(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    invoke(root, 'intake', {}, p.SPEC)
    huge_source = SOURCE + '#' + ('a' * 4100)
    with pytest.raises(RuntimeError):
        invoke(root, 'coding', {'spec': p.SPEC}, {'source': huge_source})
    # A source larger than 4096 bytes was rejected after provider response,
    # leaving the account in an unknown-cost state rather than being forwarded.
    rows = json.loads((root / 'ledger.json').read_text())['attempts']
    assert len(rows) == 2 and rows[-1]['status'] == 'outcome_or_cost_unknown'


def test_evaluation_request_size_checked_before_transport(tmp_path, monkeypatch):
    old, root = setup(tmp_path, monkeypatch)
    p.initialize(root, old)
    invoke(root, 'intake', {}, p.SPEC)
    huge_source = SOURCE + '#' + ('a' * 3900)
    invoke(root, 'coding', {'spec': p.SPEC}, {'source': huge_source})
    with pytest.raises(ValueError, match='input bound'):
        invoke(root, 'evaluation', {'spec': p.SPEC, 'source': huge_source, 'execution_status': 'succeeded'}, {'summary': 'x'})
    assert len(json.loads((root / 'ledger.json').read_text())['attempts']) == 2
