"""Additive v1.1 contracts and actual API fixtures. v1.0 files are left intact."""

import asyncio
import json
from pathlib import Path
import tempfile
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.contracts import models, review
from backend.workflow.activities import Activities

ROOT = Path(__file__).resolve().parents[1] / "contracts"


def write(name, value):
    (ROOT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def main():
    with tempfile.TemporaryDirectory() as directory:
        app = create_app(
            Settings(
                database=directory + "/db.sqlite",
                origin="http://testserver",
                secure_cookie=False,
                dispatch=False,
            )
        )
        write("openapi-v1.1.0.json", app.openapi())
        schemas = {}
        for module in (models, review):
            schemas.update(
                {
                    name: cls.model_json_schema()
                    for name, cls in vars(module).items()
                    if isinstance(cls, type)
                    and issubclass(cls, models.Model)
                    and cls != models.Model
                }
            )
        write("schemas-v1.1.0.json", schemas)
        client = TestClient(app, headers={"Origin": "http://testserver"})
        credentials = {
            "email": "fixture@example.org",
            "password": "fixture-password-123",
        }
        client.post("/api/v1/auth/register", json=credentials)
        client.post("/api/v1/auth/login", json=credentials)
        acts = Activities(app.state.store)
        fixtures = {
            "schema_version": "1.1.0",
            "model_response": "simulated",
            "purposes": {},
            "note": "formal_reproduction is requested intent only; all generated artifacts remain demo; formal_training_allowed=false",
        }
        for purpose in ("demo", "diagnostic", "formal_reproduction"):
            body = {
                "title": "Traffic date conflict",
                "paper_text": "demo paper",
                "experiment_request": "Resolve Traffic data identity before dependent execution",
                "review_scenario": "traffic_date_conflict",
                "requested_purpose": purpose,
            }
            tid = client.post(
                "/api/v1/tasks", json=body, headers={"Idempotency-Key": purpose}
            ).json()["task_id"]
            await acts.transition(
                {"task_id": tid, "stage": "intake", "action": "needs_input"}
            )
            fixtures["purposes"][purpose] = {
                "request": body,
                "waiting": client.get(f"/api/v1/tasks/{tid}/review").json(),
            }
            if purpose == "formal_reproduction":
                decision = {
                    "revision": 1,
                    "gap_id": "traffic-date-identity",
                    "choice": "use_alternative",
                    "note": "用户确认仅用于替代实验",
                }
                fixtures["decision_request"] = decision
                fixtures["decision_receipt"] = client.post(
                    f"/api/v1/tasks/{tid}/decisions",
                    json=decision,
                    headers={"Idempotency-Key": "fixture-confirm"},
                ).json()
                for stage in ("intake", "coding", "evaluation"):
                    for action in ("start", "finish"):
                        await acts.transition(
                            {"task_id": tid, "stage": stage, "action": action}
                        )
                fixtures["resumed"] = client.get(f"/api/v1/tasks/{tid}/review").json()
                fixtures["events"] = client.get(
                    f"/api/v1/tasks/{tid}/review/events"
                ).json()
        write("traffic-review-fixtures-v1.1.0.json", fixtures)


if __name__ == "__main__":
    asyncio.run(main())
