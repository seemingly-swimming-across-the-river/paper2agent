"""Persistent real HTTP + Temporal mock-driver acceptance, without paid calls."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import httpx
from examples.local_stack import LocalStack
from examples.verify_isolation import wait


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    stack = LocalStack(
        root / "runtime",
        18301,
        17341,
        "p2a-d01-r3",
        "p2a-d01-r3",
        "http://localhost:5173",
    )
    evidence = {
        "source_sha": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "source_dirty": bool(
            subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()
        ),
        "provenance": "demo",
        "model_calls": 0,
        "cases": {},
    }

    def save(name, value):
        (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")

    try:
        stack.start()
        with httpx.Client(
            base_url=stack.url, headers={"Origin": "http://localhost:5173"}, timeout=20
        ) as client:
            credentials = {
                "email": "review@example.org",
                "password": "review-password-123",
            }
            assert (
                client.post("/api/v1/auth/register", json=credentials).status_code
                == 201
            )
            assert (
                client.post("/api/v1/auth/login", json=credentials).status_code == 200
            )
            for choice in ("use_alternative", "replace_data"):
                body = {
                    "title": choice,
                    "paper_text": "demo",
                    "experiment_request": "Traffic identity",
                    "review_scenario": "traffic_date_conflict",
                    "requested_purpose": "formal_reproduction",
                }
                r = client.post(
                    "/api/v1/tasks", json=body, headers={"Idempotency-Key": choice}
                )
                r.raise_for_status()
                tid = r.json()["task_id"]
                waiting = wait(client, tid, "needs_input")
                assert not waiting["artifact_refs"]
                before = client.get(f"/api/v1/tasks/{tid}/review").json()
                save(choice + "-waiting.json", before)
                stack.stop_worker()
                stack.start_worker()
                time.sleep(1.2)
                assert client.get(f"/api/v1/tasks/{tid}/review").json() == before
                assert (
                    client.get(f"/api/v1/tasks/{tid}").json()["status"] == "needs_input"
                )
                stack.stop_worker()
                decision = {
                    "gap_id": "traffic-date-identity",
                    "revision": 1,
                    "choice": choice,
                }
                if choice == "replace_data":
                    ref = client.post(
                        "/api/v1/artifacts",
                        content=b"date,value\n2015-01-01,1\n2015-01-02,2\n",
                    ).json()
                    decision["artifact_refs"] = [ref]
                headers = {"Idempotency-Key": "confirm-" + choice}
                first = client.post(
                    f"/api/v1/tasks/{tid}/decisions", json=decision, headers=headers
                )
                assert first.status_code == 200 and first.json()["revision"] == 2
                assert (
                    client.post(
                        f"/api/v1/tasks/{tid}/decisions", json=decision, headers=headers
                    ).json()
                    == first.json()
                )
                assert (
                    client.post(
                        f"/api/v1/tasks/{tid}/decisions",
                        json=decision,
                        headers={"Idempotency-Key": "stale-" + choice},
                    ).status_code
                    == 409
                )
                stack.start_worker()
                view = wait(client, tid, "succeeded")
                review = client.get(f"/api/v1/tasks/{tid}/review").json()
                assert (
                    review["locked_revision"] == 2
                    and not review["formal_training_allowed"]
                )
                assert len(review["decisions"]) == 1
                save(choice + "-resumed.json", review)
                save(choice + "-task.json", view)
                events = client.get(f"/api/v1/tasks/{tid}/review/events").json()
                save(choice + "-events.json", events)
                (root / (choice + "-stages.sse")).write_text(
                    client.get(f"/api/v1/tasks/{tid}/events").text
                )
                refs = view["artifact_refs"] + before["gaps"][0]["evidence_refs"]
                for ref in refs:
                    data = client.get(ref["uri"]).content
                    assert hashlib.sha256(data).hexdigest() == ref["sha256"]
                    (root / ref["artifact_id"]).write_bytes(data)
                evidence["cases"][choice] = {
                    "task_id": tid,
                    "revision": view["revision"],
                    "status": view["status"],
                    "purpose": review["purpose"],
                }
            for fault in ("tool_timeout", "environment_missing"):
                body = {
                    "title": fault,
                    "paper_text": "demo",
                    "experiment_request": "demo",
                    "fault_scenario": fault,
                }
                tid = client.post(
                    "/api/v1/tasks", json=body, headers={"Idempotency-Key": fault}
                ).json()["task_id"]
                wait(client, tid, "failed")
                review = client.get(f"/api/v1/tasks/{tid}/review").json()
                save(fault + ".json", review)
                assert review["failures"][0]["code"] == fault
                evidence["cases"][fault] = {
                    "task_id": tid,
                    "status": "failed",
                    "category": review["failures"][0]["category"],
                }
        evidence["status"] = "passed"
    except BaseException as exc:
        evidence["status"] = "failed"
        evidence["error_type"] = type(exc).__name__
        raise
    finally:
        stack.close()
        save("result.json", evidence)
        save(
            "sha256.json",
            {
                str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*")
                if p.is_file()
            },
        )
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output.resolve())
