import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.paid3 import provider

ORIGIN = 'http://localhost:15201'

@pytest.fixture
def env(tmp_path, monkeypatch):
    ledger = tmp_path / 'ledger'; ledger.mkdir()
    monkeypatch.setattr(provider, 'AUTHORIZED_LEDGER_DIR', ledger)
    monkeypatch.setenv('P2A_PAID3_LEDGER', str(ledger))
    monkeypatch.setenv('P2A_PAID3_KEY_FILE', str(tmp_path / 'secret'))
    auth = tmp_path / 'grant.json'
    monkeypatch.setenv('P2A_PAID3_AUTH_FILE', str(auth))
    settings = Settings(database=str(tmp_path / 'state.sqlite'), origin=ORIGIN, secure_cookie=False, dispatch=False,
                        temporal_address='localhost:7233', namespace='test', queue='test')
    app = create_app(settings)
    def account(email, ip='127.0.0.1'):
        client = TestClient(app, headers={'Origin': ORIGIN}, client=(ip, 4444))
        credentials = {'email': email, 'password': 'test-password-123'}
        created = client.post('/api/v1/auth/register', json=credentials)
        assert created.status_code == 201
        assert client.post('/api/v1/auth/login', json=credentials).status_code == 200
        return client, created.json()['account_id']
    a, owner = account('paid-a@example.org')
    b, other = account('paid-b@example.org')
    grant = {'account_id': owner, 'run_id': 'a'*32, 'database': str(Path(settings.database).resolve()),
             'ledger': str(ledger), 'temporal_address': settings.temporal_address, 'namespace': settings.namespace, 'queue': settings.queue}
    def authorize():
        auth.write_text(json.dumps(grant)); auth.chmod(0o600)
    return tmp_path, app, settings, a, b, grant, authorize, auth


def test_disabled_paths_and_access(env):
    root, app, settings, a, b, grant, authorize, auth = env
    assert a.get('/api/v1/paid3/current').status_code == 404
    authorize()
    assert b.get('/api/v1/paid3/current').status_code == 404
    assert b.post('/api/v1/paid3/current', json={}).status_code == 404
    for body in ({'code':'bad'}, {'path':'/etc/passwd'}, {'run_id':'b'*32}, {'ledger':'/tmp/other'}):
        assert a.post('/api/v1/paid3/current', json=body).status_code == 422
    assert a.post('/api/v1/paid3/current', json={}, headers={'Origin':'https://other.example'}).status_code == 403
    remote = TestClient(app, headers={'Origin':ORIGIN}, client=('192.0.2.1',4444)); remote.cookies.update(a.cookies)
    assert remote.post('/api/v1/paid3/current', json={}).status_code == 404
    auth.chmod(0o644)
    assert a.post('/api/v1/paid3/current', json={}).status_code == 404
    assert not (root/'ledger'/'.api-single-run-claim.json').exists()


def test_single_run_idempotency_restart_and_isolation(env):
    root, app, settings, a, b, grant, authorize, auth = env
    authorize()
    assert a.get('/api/v1/paid3/current').json() == {'available': True, 'state': None}
    first = a.post('/api/v1/paid3/current', json={})
    assert first.status_code == 201, first.text
    assert first.json()['run_id'] == grant['run_id']
    assert first.json()['driver_source'] == 'deepseek_paid_api'
    assert first.json()['status'] == 'queued'
    assert a.post('/api/v1/paid3/current', json={}).json() == first.json()
    assert b.get('/api/v1/paid3/current').status_code == 404
    restarted = TestClient(create_app(settings), headers={'Origin':ORIGIN}, client=('127.0.0.1', 4444)); restarted.cookies.update(a.cookies)
    assert restarted.get('/api/v1/paid3/current').json()['state'] == first.json()
    assert restarted.post('/api/v1/paid3/current', json={}).json() == first.json()
    with app.state.store.tx() as db:
        assert db.execute('select count(*) from paid3_runs').fetchone()[0] == 1
    grant['run_id'] = 'b'*32; authorize()
    assert restarted.get('/api/v1/paid3/current').json()['available'] is False
    assert restarted.post('/api/v1/paid3/current', json={}).status_code == 409


def test_interrupted_or_tampered_claim_fails_closed(env):
    root, app, settings, a, b, grant, authorize, auth = env
    authorize()
    (root/'ledger'/'.api-single-run-claim.json').write_text('incomplete')
    assert a.get('/api/v1/paid3/current').json()['available'] is False
    assert a.post('/api/v1/paid3/current', json={}).status_code == 409
    assert not (root/'paid3-runs').exists()


@pytest.mark.asyncio
async def test_outbox_dispatch_uses_stable_workflow_id(env):
    root, app, settings, a, b, grant, authorize, auth = env
    authorize(); assert a.post('/api/v1/paid3/current', json={}).status_code == 201
    class FakeClient:
        def __init__(self): self.calls=[]
        async def start_workflow(self, workflow, ids, **kwargs): self.calls.append((ids, kwargs))
    fake = FakeClient()
    await app.state.dispatch_paid3_once(fake)
    await app.state.dispatch_paid3_once(fake)
    assert len(fake.calls)==1 and fake.calls[0][0] == {'account_id':grant['account_id'],'run_id':grant['run_id']}
    assert fake.calls[0][1]['id'] == 'p2a-paid3-'+grant['run_id']
