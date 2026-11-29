"""Run against separately started API, Worker and Temporal; no model credentials."""

import os
import time
from uuid import uuid4
import httpx

origin = os.getenv("P2A_ORIGIN", "http://localhost:8101")
with httpx.Client(base_url=origin, headers={"Origin": origin}) as client:
    body = {
        "email": f"smoke-{uuid4().hex}@example.org",
        "password": "smoke-password-123",
    }
    assert client.get("/health").status_code == 200
    assert client.post("/api/v1/auth/register", json=body).status_code == 201
    assert client.post("/api/v1/auth/login", json=body).status_code == 200
    response = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "title": "live smoke",
            "paper_text": "demo",
            "experiment_request": "demo",
        },
    )
    response.raise_for_status()
    tid = response.json()["task_id"]
    for _ in range(60):
        view = client.get("/api/v1/tasks/" + tid).json()
        if view["status"] in ("failed", "succeeded", "cancelled"):
            break
        time.sleep(0.5)
    assert view["status"] == "succeeded", view
    for ref in view["artifact_refs"]:
        assert client.get(ref["uri"]).status_code == 200
    print(
        {
            "task_id": tid,
            "status": view["status"],
            "artifacts": len(view["artifact_refs"]),
            "provenance": "demo",
            "model_calls": 0,
        }
    )
