import json
import hashlib
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.contracts.models import TaskView, StageEvent
from backend.workflow.activities import Activities

ORIGIN = "http://testserver"


@pytest.fixture
def setup(tmp_path):
    app = create_app(
        Settings(
            database=str(tmp_path / "state.sqlite"),
            origin=ORIGIN,
            secure_cookie=False,
            dispatch=False,
        )
    )
    return app


def account(app, email):
    client = TestClient(app, headers={"Origin": ORIGIN})
    body = {"email": email, "password": "test-password-123"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 201
    assert client.post("/api/v1/auth/login", json=body).status_code == 200
    return client


def task(client, key="one", **kw):
    return client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": key},
        json={
            "title": "演示",
            "paper_text": "demo paper",
            "experiment_request": "demo",
            **kw,
        },
    )


async def complete(app, tid):
    acts = Activities(app.state.store)
    for stage in ("intake", "coding", "evaluation"):
        for action in ("start", "finish"):
            await acts.transition({"task_id": tid, "action": action, "stage": stage})


@pytest.mark.parametrize(
    "scenario,status",
    [
        ("success", "succeeded"),
        ("coding_failure", "failed"),
        ("budget_exhausted", "failed"),
    ],
)
async def test_pipeline_authorization_idempotency(setup, scenario, status):
    a = account(setup, "A@example.org")
    b = account(setup, "b@example.org")
    r = task(a, demo_scenario=scenario)
    assert r.status_code == 201
    tid = r.json()["task_id"]
    assert task(a, demo_scenario=scenario).json()["task_id"] == tid
    assert task(a, title="different").status_code == 409
    assert task(b).json()["task_id"] != tid
    assert len(a.get("/api/v1/tasks").json()["items"]) == 1
    for method, path, kwargs in [
        ("get", f"/tasks/{tid}", {}),
        ("get", f"/tasks/{tid}/events", {}),
        (
            "post",
            f"/tasks/{tid}/inputs",
            {"json": {"revision": 1, "paper_text": "new"}},
        ),
        ("post", f"/tasks/{tid}/cancel", {}),
    ]:
        assert getattr(b, method)("/api/v1" + path, **kwargs).status_code == 404
    await complete(setup, tid)
    view = a.get("/api/v1/tasks/" + tid).json()
    TaskView.model_validate(view)
    assert view["status"] == status
    assert len(view["artifact_refs"]) == 8
    for ref in view["artifact_refs"]:
        result = a.get(ref["uri"])
        assert result.status_code == 200
        assert hashlib.sha256(result.content).hexdigest() == ref["sha256"]
        assert b.get(ref["uri"]).status_code == 404
    events = a.get(f"/api/v1/tasks/{tid}/events").text
    parsed = [json.loads(l[6:]) for l in events.splitlines() if l.startswith("data: ")]
    assert [x["event_id"] for x in parsed] == list(range(1, 7))
    for x in parsed:
        StageEvent.model_validate(x)
    resumed = a.get(f"/api/v1/tasks/{tid}/events", headers={"Last-Event-ID": "4"}).text
    assert "id: 5\n" in resumed and "id: 4\n" not in resumed
    assert a.get(f"/api/v1/tasks/{tid}/events?after=6").text == ""
    await complete(setup, tid)
    assert len(setup.state.store.events(tid, 0)) == 6
    cookie = a.cookies.get("p2a_session")
    assert a.post("/api/v1/auth/logout").status_code == 204
    a.cookies.set("p2a_session", cookie)
    assert a.get("/api/v1/auth/me").status_code == 401


async def test_inputs_cancel_upload(setup):
    a = account(setup, "a@example.org")
    acts = Activities(setup.state.store)
    tid = task(a, paper_text=None).json()["task_id"]
    await acts.transition({"task_id": tid, "action": "needs_input", "stage": "intake"})
    assert (
        a.post(
            f"/api/v1/tasks/{tid}/inputs", json={"revision": 2, "paper_text": "x"}
        ).status_code
        == 409
    )
    assert (
        a.post(f"/api/v1/tasks/{tid}/inputs", json={"revision": 1}).status_code == 422
    )
    assert (
        a.post(
            f"/api/v1/tasks/{tid}/inputs", json={"revision": 1, "paper_text": "new"}
        ).json()["revision"]
        == 2
    )
    await complete(setup, tid)
    assert a.get("/api/v1/tasks/" + tid).json()["status"] == "succeeded"
    cancel_id = task(a, key="cancel").json()["task_id"]
    await acts.transition({"task_id": cancel_id, "action": "start", "stage": "intake"})
    await acts.transition({"task_id": cancel_id, "action": "finish", "stage": "intake"})
    assert a.post(f"/api/v1/tasks/{cancel_id}/cancel").status_code == 202
    await acts.transition({"task_id": cancel_id, "action": "cancel", "stage": "coding"})
    assert a.get("/api/v1/tasks/" + cancel_id).json()["status"] == "cancelled"
    assert len(a.get("/api/v1/tasks/" + cancel_id).json()["artifact_refs"]) == 2
    assert a.post(f"/api/v1/tasks/{cancel_id}/cancel").status_code == 202
    ref = a.post("/api/v1/artifacts", content=b"paper").json()
    assert a.get(ref["uri"]).content == b"paper"
    assert task(a, key="ref", paper_text=None, paper_ref=ref).status_code == 201
    ref["sha256"] = "0" * 64
    assert task(a, key="bad-ref", paper_ref=ref).status_code == 422
    assert (
        a.post("/api/v1/artifacts", content=b"x" * (2 * 1024 * 1024 + 1)).status_code
        == 413
    )


async def test_auth_validation_pagination(setup):
    a = account(setup, "User@example.org")
    assert a.get("/api/v1/auth/me").json()["email"] == "user@example.org"
    assert (
        a.post(
            "/api/v1/auth/register",
            json={"email": "USER@example.org", "password": "test-password-123"},
        ).status_code
        == 409
    )
    for email in ["user@example.org", "unknown@example.org"]:
        r = a.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong-password"}
        )
        assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    assert task(a, owner="injected").status_code == 422
    assert (
        a.post(
            "/api/v1/tasks", headers={"Origin": "https://evil.example"}, json={}
        ).status_code
        == 403
    )
    for i in range(3):
        assert task(a, key=str(i)).status_code == 201
    first = a.get("/api/v1/tasks?limit=2").json()
    second = a.get(
        "/api/v1/tasks", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not (
        {r["task_id"] for r in first["items"]} & {r["task_id"] for r in second["items"]}
    )
    assert a.get("/api/v1/tasks?cursor=broken").status_code == 422
    assert TestClient(setup).get("/api/v1/tasks").status_code == 401


def test_secure_cookie_and_error_schema(tmp_path):
    app = create_app(
        Settings(
            database=str(tmp_path / "secure.sqlite"),
            origin="https://testserver",
            secure_cookie=True,
            dispatch=False,
        )
    )
    client = TestClient(
        app, base_url="https://testserver", headers={"Origin": "https://testserver"}
    )
    body = {"email": "secure@example.org", "password": "password-12345"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 201
    response = client.post("/api/v1/auth/login", json=body)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert client.get("/api/v1/auth/me").status_code == 200
    response = client.post("/api/v1/tasks", json={})
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message", "field_errors", "request_id"}
