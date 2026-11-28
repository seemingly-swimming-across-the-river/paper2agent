"""Generate front-end contract examples from actual API and Activity responses."""

import asyncio
import json
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.contracts import models
from backend.workflow.activities import Activities

ROOT = Path(__file__).resolve().parents[1] / "contracts"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def main():
    ROOT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="p2a-contracts-") as directory:
        app = create_app(
            Settings(
                database=directory + "/db.sqlite",
                origin="http://testserver",
                secure_cookie=False,
                dispatch=False,
            )
        )
        write(ROOT / "openapi-v1.0.0.json", app.openapi())
        schemas = {
            name: cls.model_json_schema()
            for name, cls in vars(models).items()
            if isinstance(cls, type)
            and issubclass(cls, models.Model)
            and cls not in (models.Model,)
        }
        write(ROOT / "schemas-v1.0.0.json", schemas)
        clients = {}
        identities = {}
        for label in ("A", "B"):
            client = TestClient(app, headers={"Origin": "http://testserver"})
            body = {
                "email": f"{label.lower()}@example.org",
                "password": "fixture-password-123",
            }
            client.post("/api/v1/auth/register", json=body)
            identities[label] = client.post("/api/v1/auth/login", json=body).json()
            clients[label] = client
        acts = Activities(app.state.store)

        async def create(label, key, **kwargs):
            body = {"title": key, "experiment_request": "演示链路", **kwargs}
            tid = (
                clients[label]
                .post(
                    "/api/v1/tasks",
                    json=body,
                    headers={"Idempotency-Key": key.encode().hex()},
                )
                .json()["task_id"]
            )
            return tid

        async def finish(tid):
            for stage in ("intake", "coding", "evaluation"):
                for action in ("start", "finish"):
                    await acts.transition(
                        {"task_id": tid, "stage": stage, "action": action}
                    )

        success = await create("A", "成功报告", paper_text="示例论文文字")
        await acts.transition(
            {"task_id": success, "stage": "intake", "action": "start"}
        )
        running = clients["A"].get("/api/v1/tasks/" + success).json()
        await finish(success)
        needs = await create("A", "待补料")
        await acts.transition(
            {"task_id": needs, "stage": "intake", "action": "needs_input"}
        )
        failure = await create(
            "B", "失败留存", paper_text="示例论文文字", demo_scenario="coding_failure"
        )
        await finish(failure)
        fixtures = {
            "schema_version": "1.0.0",
            "provenance": "demo",
            "identities": identities,
            "lists": {
                label: client.get("/api/v1/tasks").json()
                for label, client in clients.items()
            },
            "running": running,
            "needs_input": clients["A"].get("/api/v1/tasks/" + needs).json(),
            "success": clients["A"].get("/api/v1/tasks/" + success).json(),
            "failure": clients["B"].get("/api/v1/tasks/" + failure).json(),
            "reconnect_after_4": app.state.store.events(success, 4),
            "artifact_bodies": {},
        }
        for label, tid in [("A", success), ("B", failure)]:
            for ref in (
                clients[label].get("/api/v1/tasks/" + tid).json()["artifact_refs"]
            ):
                response = clients[label].get(ref["uri"])
                fixtures["artifact_bodies"][ref["artifact_id"]] = (
                    response.json()
                    if ref["media_type"] == "application/json"
                    else response.text
                )
        write(ROOT / "fixtures-v1.0.0.json", fixtures)


if __name__ == "__main__":
    asyncio.run(main())
