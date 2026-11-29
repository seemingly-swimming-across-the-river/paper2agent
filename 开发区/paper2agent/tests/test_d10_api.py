import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app, D10State
from backend.config import Settings

ORIGIN = 'http://testserver'


@pytest.fixture
def clients(tmp_path):
    app = create_app(Settings(database=str(tmp_path / 'state.sqlite'), origin=ORIGIN,
                              secure_cookie=False, dispatch=False))
    def new_account(email):
        c = TestClient(app, headers={'Origin': ORIGIN, 'Idempotency-Key': 'task-1'})
        credentials = {'email': email, 'password': 'test-password-123'}
        registered = c.post('/api/v1/auth/register', json=credentials)
        assert registered.status_code == 201
        assert c.post('/api/v1/auth/login', json=credentials).status_code == 200
        return c, registered.json()['account_id']
    a, account_a = new_account('d10-a@example.org')
    b, account_b = new_account('d10-b@example.org')
    return tmp_path, app, a, account_a, b, account_b


def test_create_status_and_account_isolation(clients):
    root, app, a, account_a, b, account_b = clients
    response = a.post('/api/v1/d10/runs', json={})
    assert response.status_code == 201, response.text
    state = response.json()
    run_id = state['run_id']
    assert re.fullmatch('[0-9a-f]{32}', run_id)
    assert state['status'] == 'waiting_response'
    assert state['driver_source'] == 'codex_dialogue_simulation'
    assert state['model_calls'] == 0 and state['api_cost'] == 0
    D10State.model_validate(state)
    location = root / 'd10-runs' / account_a / run_id
    assert location.is_dir() and (location / 'request.json').is_file()
    assert not list((root / 'd10-runs' / account_a).glob('.init-*'))
    assert a.get('/api/v1/d10/runs/' + run_id).json() == state
    assert b.get('/api/v1/d10/runs/' + run_id).status_code == 404
    assert a.get('/api/v1/d10/runs/' + ('A' * 32)).status_code == 404
    assert a.get('/api/v1/d10/runs/invalid').status_code == 404
    assert TestClient(app).get('/api/v1/d10/runs/' + run_id).status_code == 401
    stored = json.loads((location / 'state.json').read_text())
    stored['status'] = 'failed_awaiting_repair'
    stored['round'] = 2
    (location / 'state.json').write_text(json.dumps(stored))
    assert a.get('/api/v1/d10/runs/' + run_id).json()['status'] == 'failed_awaiting_repair'


def test_http_cannot_supply_code_or_paths_and_origin_required(clients):
    root, app, a, _, _, _ = clients
    for body in ({'code': "print('bad')"}, {'path': '/etc/passwd'},
                 {'action': 'run'}, {'run_id': '0' * 32}):
        assert a.post('/api/v1/d10/runs', json=body).status_code == 422
    assert a.post('/api/v1/d10/runs', json={}, headers={'Origin': 'https://evil.example'}).status_code == 403
    assert TestClient(app, headers={'Origin': ORIGIN, 'Idempotency-Key': 'task-1'}).post('/api/v1/d10/runs', json={}).status_code == 401
    assert not (root / 'd10-runs').exists()
    assert a.post('/api/v1/d10/runs/' + ('0' * 32) + '/response', json={}).status_code == 404


def test_corrupt_or_symlinked_state_does_not_leak(clients, tmp_path):
    root, app, a, account_a, _, _ = clients
    run_id = a.post('/api/v1/d10/runs', json={}).json()['run_id']
    state = root / 'd10-runs' / account_a / run_id / 'state.json'
    state.write_text('{broken')
    result = a.get('/api/v1/d10/runs/' + run_id)
    assert result.status_code == 500 and result.json()['code'] == 'd10_state_error'
    state.unlink()
    state.symlink_to(tmp_path / 'state.sqlite')
    assert a.get('/api/v1/d10/runs/' + run_id).status_code == 404


def test_state_feedback_and_evaluator_contract(clients):
    root, app, a, account_a, _, _ = clients
    run_id = a.post('/api/v1/d10/runs', json={}).json()['run_id']
    path = root / 'd10-runs' / account_a / run_id / 'state.json'
    stored = json.loads(path.read_text())
    stored.update(status='completed', round=2, feedback={
        'status': 'succeeded', 'exit_code': 0, 'stdout': '2\n', 'stderr': '',
        'elapsed_seconds': 0.2, 'source_sha256': 'a' * 64,
        'stdout_sha256': 'b' * 64, 'stderr_sha256': 'c' * 64,
        'sandbox_started': True, 'round': 2, 'recorded_at_unix': 123.0,
    }, independent_fixture_check={
        'version': '1.0.0', 'kind': 'synthetic_fixture_evaluator',
        'candidate_sha256': 'a' * 64, 'structure_ok': True, 'passed': True,
        'limitation': 'synthetic only', 'job_status': 'succeeded',
        'exit_code': 0, 'observed_stdout': '2\n0\n1\n3\n',
        'expected_stdout': '2\n0\n1\n3\n',
    })
    path.write_text(json.dumps(stored))
    response = a.get('/api/v1/d10/runs/' + run_id)
    assert response.status_code == 200
    view = D10State.model_validate(response.json())
    assert view.independent_fixture_check.passed and view.feedback.round == 2
    stored['feedback']['status'] = 'invented'
    path.write_text(json.dumps(stored))
    assert a.get('/api/v1/d10/runs/' + run_id).status_code == 500


def test_idempotency_persisted_scoped_and_orphans_hidden(clients):
    root, app, a, account_a, b, account_b = clients
    first = a.post('/api/v1/d10/runs', json={}).json()
    again = a.post('/api/v1/d10/runs', json={}).json()
    assert first['run_id'] == again['run_id']
    other_key = a.post('/api/v1/d10/runs', json={}, headers={'Idempotency-Key': 'task-2'}).json()
    assert first['run_id'] != other_key['run_id']
    other_account = b.post('/api/v1/d10/runs', json={}).json()
    assert other_account['run_id'] != first['run_id']
    with app.state.store.tx() as db:
        rows = db.execute('SELECT owner,run_id,idem,submitted FROM d10_runs').fetchall()
    assert len(rows) == 3 and all(row['submitted'] == 0 for row in rows)
    # Restart app on the same database; existing account cookie and key still resolve.
    new_app = create_app(Settings(database=str(root / 'state.sqlite'), origin=ORIGIN,
                                  secure_cookie=False, dispatch=False))
    restarted = TestClient(new_app, headers={'Origin': ORIGIN, 'Idempotency-Key': 'task-1'})
    restarted.cookies.update(a.cookies)
    assert restarted.post('/api/v1/d10/runs', json={}).json()['run_id'] == first['run_id']
    # A directory lacking a committed outbox row is never readable via API.
    orphan = root / 'd10-runs' / account_a / ('a' * 32)
    orphan.mkdir()
    (orphan / 'state.json').write_text('{}')
    assert a.get('/api/v1/d10/runs/' + ('a' * 32)).status_code == 404
    missing_key = TestClient(new_app, headers={'Origin': ORIGIN})
    missing_key.cookies.update(a.cookies)
    assert missing_key.post('/api/v1/d10/runs', json={}).status_code == 422


@pytest.mark.asyncio
async def test_outbox_retries_failure_and_acknowledges_already_started(clients):
    from temporalio.exceptions import WorkflowAlreadyStartedError
    root, app, a, account_a, _, _ = clients
    run_id = a.post('/api/v1/d10/runs', json={}).json()['run_id']
    class FakeClient:
        def __init__(self): self.calls = []; self.fail = True
        async def start_workflow(self, workflow, arg, **kwargs):
            self.calls.append((workflow, arg, kwargs))
            if self.fail: raise ConnectionError('unknown result')
            raise WorkflowAlreadyStartedError(kwargs['id'], 'D10Workflow')
    fake = FakeClient()
    await app.state.dispatch_d10_once(fake)
    with app.state.store.tx() as db:
        assert db.execute('SELECT submitted FROM d10_runs WHERE run_id=?', (run_id,)).fetchone()[0] == 0
    fake.fail = False
    await app.state.dispatch_d10_once(fake)
    with app.state.store.tx() as db:
        assert db.execute('SELECT submitted FROM d10_runs WHERE run_id=?', (run_id,)).fetchone()[0] == 1
    assert len(fake.calls) == 2
    assert fake.calls[0][1] == {'account_id': account_a, 'run_id': run_id}
    assert fake.calls[0][2]['id'] == 'p2a-d10-' + run_id
    await app.state.dispatch_d10_once(fake)
    assert len(fake.calls) == 2


def test_concurrent_requests_with_same_idempotency_key_create_one_run(clients):
    from concurrent.futures import ThreadPoolExecutor
    root, app, a, account_a, _, _ = clients
    token = a.cookies.get('p2a_session')
    def submit(_):
        client = TestClient(app, headers={'Origin': ORIGIN, 'Idempotency-Key': 'race-key'})
        client.cookies.set('p2a_session', token)
        response = client.post('/api/v1/d10/runs', json={})
        assert response.status_code == 201, response.text
        return response.json()['run_id']
    with ThreadPoolExecutor(max_workers=4) as pool:
        run_ids = list(pool.map(submit, range(4)))
    assert len(set(run_ids)) == 1
    with app.state.store.tx() as db:
        rows = db.execute('SELECT run_id FROM d10_runs WHERE owner=? AND idem=?',
                          (account_a, 'race-key')).fetchall()
    assert len(rows) == 1 and rows[0]['run_id'] == run_ids[0]
