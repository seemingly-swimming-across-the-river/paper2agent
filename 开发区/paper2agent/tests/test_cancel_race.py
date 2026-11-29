"""Deterministic final-snapshot/commit interleavings through the real cancel API."""

import json
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.workflow.activities import Activities


@pytest.mark.parametrize("cancel_first", [True, False])
@pytest.mark.parametrize("scenario", ["success", "coding_failure"])
async def test_final_commit_race(tmp_path, cancel_first, scenario):
    app = create_app(
        Settings(
            database=str(tmp_path / "db.sqlite"),
            origin="http://testserver",
            secure_cookie=False,
            dispatch=False,
        )
    )
    client = TestClient(app, headers={"Origin": "http://testserver"})
    credentials = {"email": "race@example.org", "password": "race-password-123"}
    assert client.post("/api/v1/auth/register", json=credentials).status_code == 201
    assert client.post("/api/v1/auth/login", json=credentials).status_code == 200
    tid = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": "race"},
        json={
            "title": "race",
            "paper_text": "demo",
            "experiment_request": "demo",
            "demo_scenario": scenario,
        },
    ).json()["task_id"]
    acts = Activities(app.state.store)
    for stage in ("intake", "coding"):
        for action in ("start", "finish"):
            await acts.transition({"task_id": tid, "action": action, "stage": stage})
    await acts.transition({"task_id": tid, "action": "start", "stage": "evaluation"})
    snapshot = await acts.snapshot(tid)
    assert not snapshot["cancel"]
    before = snapshot["view"]["artifact_refs"]
    final = {"task_id": tid, "action": "finish", "stage": "evaluation"}
    if cancel_first:
        assert client.post(f"/api/v1/tasks/{tid}/cancel").status_code == 202
    await acts.transition(final)
    if not cancel_first:
        assert client.post(f"/api/v1/tasks/{tid}/cancel").status_code == 202
    expected = (
        "cancelled"
        if cancel_first
        else ("succeeded" if scenario == "success" else "failed")
    )
    view = client.get(f"/api/v1/tasks/{tid}").json()
    assert view["status"] == expected
    assert view["artifact_refs"][: len(before)] == before
    if cancel_first:
        assert view["artifact_refs"] == before
    cursor = app.state.store.events(tid, 0)[-1]["event_id"] - 1
    terminal = app.state.store.events(tid, cursor)
    assert len(terminal) == 1
    assert terminal[0]["stage"] == "evaluation"
    assert terminal[0]["status"] == ("skipped" if cancel_first else "succeeded")
    # Lost acknowledgement/repeated cancellation cannot duplicate a terminal event.
    await acts.transition(final)
    await acts.transition({"task_id": tid, "action": "cancel", "stage": "evaluation"})
    assert app.state.store.events(tid, cursor) == terminal
    assert client.get(f"/api/v1/tasks/{tid}").json() == view
    stream = client.get(
        f"/api/v1/tasks/{tid}/events", headers={"Last-Event-ID": str(cursor)}
    ).text
    replay = [
        json.loads(line[6:])
        for line in stream.splitlines()
        if line.startswith("data: ")
    ]
    assert replay == terminal
