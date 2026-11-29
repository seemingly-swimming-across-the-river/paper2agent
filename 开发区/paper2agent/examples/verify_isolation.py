"""Real HTTP + Temporal processes, two queues/databases, persisted audit evidence."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import time
from uuid import uuid4
import httpx
from examples.local_stack import LocalStack


def wait(client, tid, status):
    for _ in range(150):
        response = client.get(f"/api/v1/tasks/{tid}")
        response.raise_for_status()
        view = response.json()
        if view["status"] == status:
            return view
        if view["status"] in ("succeeded", "failed", "cancelled"):
            raise AssertionError(view)
        time.sleep(0.1)
    raise TimeoutError(f"{tid} did not reach {status}")


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    origin = "http://localhost:5173"
    a = LocalStack(root / "env-a", 18201, 17241, "p2a-d01-r2-a", "p2a-d01-r2-a", origin)
    b = LocalStack(root / "env-b", 18202, 17242, "p2a-d01-r2-b", "p2a-d01-r2-b", origin)
    clients = []
    evidence = {
        "schema_version": "1.0.0",
        "provenance": "demo",
        "model_calls": 0,
        "source_sha": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "source_dirty": bool(
            subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()
        ),
        "environments": {},
        "tasks": {},
    }

    def task(client, title, paper="demo"):
        r = client.post(
            "/api/v1/tasks",
            headers={"Idempotency-Key": uuid4().hex},
            json={"title": title, "paper_text": paper, "experiment_request": "demo"},
        )
        r.raise_for_status()
        return r.json()["task_id"]

    def collect(label, client, tid, status):
        view = wait(client, tid, status)
        downloaded = []
        output = root / label
        output.mkdir()
        for ref in view["artifact_refs"]:
            r = client.get(ref["uri"])
            r.raise_for_status()
            assert hashlib.sha256(r.content).hexdigest() == ref["sha256"]
            (output / ref["artifact_id"]).write_bytes(r.content)
            downloaded.append(ref)
        stream = client.get(f"/api/v1/tasks/{tid}/events").text
        (output / "events.sse").write_text(stream)
        (output / "view.json").write_text(
            json.dumps(view, ensure_ascii=False, indent=2)
        )
        evidence["tasks"][label] = {
            "task_id": tid,
            "status": status,
            "artifacts": downloaded,
        }
        return view

    try:
        a.start()
        b.start(worker=False)
        for label, stack in [("a", a), ("b", b)]:
            client = httpx.Client(
                base_url=stack.url, headers={"Origin": origin}, timeout=20
            )
            clients.append(client)
            body = {
                "email": f"{label}@example.org",
                "password": "isolation-password-123",
            }
            assert client.post("/api/v1/auth/register", json=body).status_code == 201
            assert client.post("/api/v1/auth/login", json=body).status_code == 200
            evidence["environments"][label] = {
                key: value for key, value in stack.env.items() if key.startswith("P2A_")
            }
        ca, cb = clients
        ta = task(ca, "environment-a")
        tb = task(cb, "environment-b")
        va = collect("a-success", ca, ta, "succeeded")
        # Only A's worker exists. B must remain queued with no stages/events/artifacts.
        vb = cb.get("/api/v1/tasks/" + tb).json()
        assert vb["status"] == "queued" and not vb["artifact_refs"]
        import sqlite3

        with closing(sqlite3.connect(b.root / "state.sqlite")) as db:
            assert (
                db.execute(
                    "SELECT count(*) FROM events WHERE task=?", (tb,)
                ).fetchone()[0]
                == 0
            )
        evidence["b_without_worker"] = {
            "task_id": tb,
            "status": vb["status"],
            "event_count": 0,
        }
        b.start_worker()
        vb = collect("b-success", cb, tb, "succeeded")
        assert cb.get("/api/v1/tasks/" + ta).status_code == 404
        assert ca.get("/api/v1/tasks/" + tb).status_code == 404
        for ref in va["artifact_refs"]:
            assert cb.get(ref["uri"]).status_code == 404
        for ref in vb["artifact_refs"]:
            assert ca.get(ref["uri"]).status_code == 404
        # Stop a real worker while task waits for input; patch through HTTP and restart.
        tr = task(ca, "restart", None)
        wait(ca, tr, "needs_input")
        a.stop_worker()
        response = ca.post(
            f"/api/v1/tasks/{tr}/inputs",
            json={"revision": 1, "paper_text": "provided after restart"},
        )
        assert response.status_code == 200 and response.json()["revision"] == 2
        a.start_worker()
        collect("a-restarted", ca, tr, "succeeded")
        tc = task(ca, "cancel")
        wait(ca, tc, "running")
        assert ca.post(f"/api/v1/tasks/{tc}/cancel").status_code == 202
        collect("a-cancelled", ca, tc, "cancelled")
        evidence["status"] = "passed"
    except BaseException as exc:
        evidence["status"] = "failed"
        evidence["error_type"] = type(exc).__name__
        raise
    finally:
        for client in clients:
            client.close()
        a.close()
        b.close()
        (root / "result.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2)
        )
        hashes = {
            str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*")
            if p.is_file()
        }
        (root / "sha256.json").write_text(json.dumps(hashes, indent=2))
    print(
        json.dumps(
            {
                "status": evidence["status"],
                "tasks": {k: v["task_id"] for k, v in evidence["tasks"].items()},
                "evidence": str(root),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output.resolve())
