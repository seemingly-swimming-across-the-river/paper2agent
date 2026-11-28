import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.workflow.activities import Activities


def client(app, email="a@example.org"):
    c = TestClient(app, headers={"Origin": "http://testserver"})
    body = {"email": email, "password": "review-password-123"}
    assert c.post("/api/v1/auth/register", json=body).status_code == 201
    assert c.post("/api/v1/auth/login", json=body).status_code == 200
    return c


def new_task(c, **kwargs):
    r = c.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": "traffic"},
        json={
            "title": "Traffic date conflict",
            "paper_text": "demo",
            "experiment_request": "Traffic demo",
            "review_scenario": "traffic_date_conflict",
            "requested_purpose": "formal_reproduction",
            **kwargs,
        },
    )
    assert r.status_code == 201
    return r.json()["task_id"]


async def wait_gap(app, tid):
    acts = Activities(app.state.store)
    assert (await acts.snapshot(tid))["review_pending"]
    await acts.transition({"task_id": tid, "stage": "intake", "action": "needs_input"})
    return acts


@pytest.mark.parametrize("choice", ["use_alternative", "replace_data"])
async def test_review_decision_resume(tmp_path, choice):
    settings = Settings(
        database=str(tmp_path / "db.sqlite"),
        origin="http://testserver",
        secure_cookie=False,
        dispatch=False,
    )
    app = create_app(settings)
    a = client(app)
    b = client(app, "b@example.org")
    tid = new_task(a)
    acts = await wait_gap(app, tid)
    review = a.get(f"/api/v1/tasks/{tid}/review").json()
    assert (
        review["purpose"] == "formal_reproduction"
        and review["formal_training_allowed"] is False
    )
    assert (
        review["scientific_conclusion"] == "unavailable"
        and review["artifact_provenance"] == "demo"
    )
    assert review["gaps"][0]["evidence_refs"]
    # No response: repeated worker transitions cannot publish dependent artifacts.
    for _ in range(2):
        await acts.transition({"task_id": tid, "stage": "intake", "action": "start"})
    assert a.get(f"/api/v1/tasks/{tid}").json()["status"] == "needs_input"
    assert not a.get(f"/api/v1/tasks/{tid}").json()["artifact_refs"]
    assert (
        a.post(
            f"/api/v1/tasks/{tid}/inputs", json={"revision": 1, "paper_text": "bypass"}
        ).status_code
        == 409
    )
    for path in ("review", "review/events"):
        assert b.get(f"/api/v1/tasks/{tid}/{path}").status_code == 404
    body = {"gap_id": "traffic-date-identity", "revision": 1, "choice": choice}
    if choice == "replace_data":
        ref = a.post(
            "/api/v1/artifacts", content=b"date,value\n2015-01-01,1\n2015-01-02,2\n"
        ).json()
        body["artifact_refs"] = [ref]
    headers = {"Idempotency-Key": "decision-1"}
    assert (
        b.post(f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers).status_code
        == 404
    )
    first = a.post(f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers)
    assert first.status_code == 200 and first.json()["revision"] == 2
    assert (
        a.post(f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers).json()
        == first.json()
    )
    assert (
        a.post(
            f"/api/v1/tasks/{tid}/decisions",
            json=body,
            headers={"Idempotency-Key": "old-revision"},
        ).status_code
        == 409
    )
    assert (
        a.post(
            f"/api/v1/tasks/{tid}/decisions",
            json={**body, "note": "changed"},
            headers=headers,
        ).status_code
        == 409
    )
    # Reconstruct API/store from durable state before executing new revision.
    restarted = create_app(settings)
    acts = Activities(restarted.state.store)
    assert not (await acts.snapshot(tid))["review_pending"]
    with pytest.raises(ValueError):
        await acts.transition({"task_id": tid, "stage": "coding", "action": "start"})
    for stage in ("intake", "coding", "evaluation"):
        for action in ("start", "finish"):
            await acts.transition({"task_id": tid, "stage": stage, "action": action})
    view = a.get(f"/api/v1/tasks/{tid}").json()
    assert view["status"] == "succeeded" and view["revision"] == 2
    review = a.get(f"/api/v1/tasks/{tid}/review").json()
    assert review["locked_revision"] == 2 and len(review["decisions"]) == 1
    assert review["purpose"] == (
        "diagnostic" if choice == "use_alternative" else "demo"
    )
    assert not review["formal_training_allowed"]
    assert len(review["spec_versions"]) == 1
    assert review["spec_versions"][0]["revision"] == 2
    with app.state.store.tx() as db:
        versions = db.execute(
            "SELECT revision FROM input_revisions WHERE task=? ORDER BY revision",
            (tid,),
        ).fetchall()
        assert [r[0] for r in versions] == [1, 2]
    spec = a.get(review["spec_versions"][0]["spec_ref"]["uri"]).json()
    if choice == "replace_data":
        assert spec["data"][0]["ref"] == body["artifact_refs"][0]["uri"]
    # Replaying committed decision after workflow completion remains idempotent.
    assert (
        a.post(f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers).json()
        == first.json()
    )
    reports = [
        a.get(ref["uri"]).text
        for ref in view["artifact_refs"]
        if ref["media_type"] == "text/markdown"
    ]
    if choice == "use_alternative":
        assert any("替代实验" in report for report in reports)
    events = a.get(f"/api/v1/tasks/{tid}/review/events").json()
    assert sum(e["kind"] == "decision_accepted" for e in events["items"]) == 1
    assert (
        a.get(
            f"/api/v1/tasks/{tid}/review/events?after={events['next_cursor']}"
        ).json()["items"]
        == []
    )


async def test_rejection_and_fault_categories(tmp_path):
    app = create_app(
        Settings(
            database=str(tmp_path / "db.sqlite"),
            origin="http://testserver",
            secure_cookie=False,
            dispatch=False,
        )
    )
    a = client(app)
    b = client(app, "b@example.org")
    tid = new_task(a)
    acts = await wait_gap(app, tid)
    body = {"revision": 1, "gap_id": "traffic-date-identity", "choice": "replace_data"}
    r = a.post(
        f"/api/v1/tasks/{tid}/decisions",
        json=body,
        headers={"Idempotency-Key": "missing"},
    )
    assert r.status_code == 422 and r.json()["code"] == "missing_input"
    foreign = b.post("/api/v1/artifacts", content=b"data").json()
    r = a.post(
        f"/api/v1/tasks/{tid}/decisions",
        json={**body, "artifact_refs": [foreign]},
        headers={"Idempotency-Key": "foreign"},
    )
    assert r.status_code == 422 and r.json()["code"] == "permission_denied"
    malformed = a.post(
        "/api/v1/artifacts", content=b"date,value\n2017-01-01,1\n2017-01-02,2\n"
    ).json()
    r = a.post(
        f"/api/v1/tasks/{tid}/decisions",
        json={**body, "artifact_refs": [malformed]},
        headers={"Idempotency-Key": "bad"},
    )
    assert r.status_code == 422 and r.json()["code"] == "invalid_supplement"
    review = a.get(f"/api/v1/tasks/{tid}/review").json()
    assert review["revision"] == 1 and len(review["decisions"]) == 0
    assert {f["code"] for f in review["failures"]} == {
        "traffic_date_conflict",
        "missing_input",
        "permission_denied",
        "invalid_supplement",
    }
    assert all(not f["evidence_refs"] for f in review["failures"][1:])
    for scenario, category in [
        ("tool_timeout", "tool"),
        ("environment_missing", "environment"),
    ]:
        r = a.post(
            "/api/v1/tasks",
            headers={"Idempotency-Key": scenario},
            json={
                "title": scenario,
                "paper_text": "demo",
                "experiment_request": "demo",
                "fault_scenario": scenario,
            },
        )
        other = r.json()["task_id"]
        for action in ("start", "finish"):
            await acts.transition(
                {"task_id": other, "stage": "intake", "action": action}
            )
        await acts.transition({"task_id": other, "stage": "coding", "action": "start"})
        review = a.get(f"/api/v1/tasks/{other}/review").json()
        assert (
            review["task_status"] == "failed"
            and review["failures"][0]["category"] == category
        )
        assert review["failures"][0]["cost"] == 0
        assert review["failures"][0]["evidence_refs"]
