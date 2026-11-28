import asyncio
import json
import os
from uuid import uuid4
import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from backend.store import Store
from backend.contracts.models import TaskInput
from backend.workflow.activities import Activities
from backend.workflow.flow import DemoWorkflow

pytestmark = pytest.mark.skipif(
    os.getenv("P2A_TEMPORAL_TEST") != "1",
    reason="explicit Temporal server integration test",
)


async def until(store, tid, status):
    for _ in range(100):
        if json.loads(store.get(tid)["view"])["status"] == status:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"Task did not reach {status}: {store.get(tid)}")


async def test_worker_restart_input_and_cancel(tmp_path):
    store = Store(str(tmp_path / "state.sqlite"))
    acts = Activities(store)
    env = await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_database_filename=str(tmp_path / "temporal.sqlite"),
    )
    async with env:
        queue = "d01-" + uuid4().hex

        def worker():
            return Worker(
                env.client,
                task_queue=queue,
                workflows=[DemoWorkflow],
                activities=[acts.snapshot, acts.transition],
            )

        payload = TaskInput(title="restart", experiment_request="demo").model_dump(
            mode="json"
        )
        tid = store.create("owner", payload, "restart")["task_id"]
        handle = await env.client.start_workflow(
            DemoWorkflow.run, tid, id=tid, task_queue=queue
        )
        async with worker():
            await until(store, tid, "needs_input")
        # New Worker instance must replay history and observe durable replacement input.
        with store.tx() as c:
            row = store.get(tid, c=c)
            data = json.loads(row["input"])
            data["paper_text"] = "provided after restart"
            view = json.loads(row["view"])
            view["revision"] = 2
            c.execute(
                "UPDATE tasks SET input=?,view=? WHERE id=?",
                (json.dumps(data), json.dumps(view), tid),
            )
        async with worker():
            await asyncio.wait_for(handle.result(), 30)
        assert json.loads(store.get(tid)["view"])["status"] == "succeeded"
        assert len(store.events(tid, 0)) == 7
        # A second task cancelled during intake must not publish later-stage artifacts.
        payload["paper_text"] = "demo"
        tid = store.create("owner", payload, "cancel")["task_id"]
        handle = await env.client.start_workflow(
            DemoWorkflow.run, tid, id=tid, task_queue=queue
        )
        async with worker():
            await until(store, tid, "running")
            with store.tx() as c:
                c.execute("UPDATE tasks SET cancel_requested=1 WHERE id=?", (tid,))
            await asyncio.wait_for(handle.result(), 30)
        view = json.loads(store.get(tid)["view"])
        assert view["status"] == "cancelled"
        assert not view["artifact_refs"]


async def test_api_outbox_survives_restart(tmp_path):
    import httpx
    from backend.api.app import create_app
    from backend.config import Settings

    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_database_filename=str(tmp_path / "temporal.sqlite"),
    ) as env:
        settings = Settings(
            database=str(tmp_path / "api.sqlite"),
            origin="http://test",
            secure_cookie=False,
            dispatch=False,
            temporal_address=env.client.service_client.config.target_host,
            queue="api-" + uuid4().hex,
        )
        app = create_app(settings)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Origin": "http://test"},
        ) as client:
            credentials = {"email": "api@example.org", "password": "password-12345"}
            assert (
                await client.post("/api/v1/auth/register", json=credentials)
            ).status_code == 201
            assert (
                await client.post("/api/v1/auth/login", json=credentials)
            ).status_code == 200
            body = {
                "title": "outbox",
                "paper_text": "demo",
                "experiment_request": "demo",
            }
            response = await client.post(
                "/api/v1/tasks", json=body, headers={"Idempotency-Key": "recover"}
            )
            tid = response.json()["task_id"]
            cookies = client.cookies
        # Recreate API against same database. Pending outbox submission is dispatched.
        settings.dispatch = True
        restarted = create_app(settings)
        acts = Activities(restarted.state.store)
        async with Worker(
            env.client,
            task_queue=settings.queue,
            workflows=[DemoWorkflow],
            activities=[acts.snapshot, acts.transition],
        ):
            async with restarted.router.lifespan_context(restarted):
                await until(restarted.state.store, tid, "succeeded")
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=restarted),
                    base_url="http://test",
                    headers={"Origin": "http://test"},
                    cookies=cookies,
                ) as client:
                    response = await client.post(
                        "/api/v1/tasks",
                        json=body,
                        headers={"Idempotency-Key": "recover"},
                    )
                    assert response.json()["task_id"] == tid
                    assert (await client.get("/api/v1/tasks/" + tid)).json()[
                        "status"
                    ] == "succeeded"
                assert len(restarted.state.store.events(tid, 0)) == 6
                # Simulate lost submission acknowledgement; restart dispatch must not duplicate workflow.
                with restarted.state.store.tx() as c:
                    c.execute("UPDATE tasks SET submitted=0 WHERE id=?", (tid,))
                await asyncio.sleep(1.5)
                assert restarted.state.store.get(tid)["submitted"] == 1
                assert len(restarted.state.store.events(tid, 0)) == 6


@pytest.mark.parametrize("cancel_first", [True, False])
async def test_final_activity_cancel_race(tmp_path, cancel_first):
    from temporalio import activity

    store = Store(str(tmp_path / "db.sqlite"))
    reached = asyncio.Event()
    release = asyncio.Event()

    class GatedActivities(Activities):
        @activity.defn(name="transition")
        async def gated(self, args: dict) -> dict:
            if args["stage"] == "evaluation" and args["action"] == "finish":
                reached.set()
                await release.wait()
            return await self.transition(args)

    acts = GatedActivities(store)
    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_database_filename=str(tmp_path / "temporal.sqlite"),
    ) as env:
        tid = store.create(
            "owner",
            TaskInput(
                title="race", paper_text="demo", experiment_request="demo"
            ).model_dump(mode="json"),
            "race",
        )["task_id"]
        queue = "race-" + uuid4().hex
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[DemoWorkflow],
            activities=[acts.snapshot, acts.gated],
        ):
            handle = await env.client.start_workflow(
                DemoWorkflow.run, tid, id=tid, task_queue=queue
            )
            await asyncio.wait_for(reached.wait(), 20)
            # Gate is reached after the Workflow's last snapshot, before the transaction.
            before = json.loads(store.get(tid)["view"])["artifact_refs"]
            if cancel_first:
                with store.tx() as c:
                    c.execute("UPDATE tasks SET cancel_requested=1 WHERE id=?", (tid,))
            release.set()
            await asyncio.wait_for(handle.result(), 20)
            if not cancel_first:
                # Matches API semantics: a cancellation after terminal commit is a no-op.
                with store.tx() as c:
                    view = json.loads(store.get(tid, c=c)["view"])
                    if view["status"] not in ("succeeded", "failed", "cancelled"):
                        c.execute(
                            "UPDATE tasks SET cancel_requested=1 WHERE id=?", (tid,)
                        )
        view = json.loads(store.get(tid)["view"])
        assert view["status"] == ("cancelled" if cancel_first else "succeeded")
        assert view["artifact_refs"][: len(before)] == before
        events = store.events(tid, 5)
        assert len(events) == 1 and events[0]["stage"] == "evaluation"
        await acts.transition(
            {"task_id": tid, "action": "finish", "stage": "evaluation"}
        )
        assert store.events(tid, 5) == events


async def test_traffic_review_survives_worker_restart(tmp_path):
    from fastapi.testclient import TestClient
    from backend.api.app import create_app
    from backend.config import Settings

    app = create_app(
        Settings(
            database=str(tmp_path / "api.sqlite"),
            origin="http://testserver",
            secure_cookie=False,
            dispatch=False,
        )
    )
    client = TestClient(app, headers={"Origin": "http://testserver"})
    credentials = {"email": "traffic@example.org", "password": "traffic-password-123"}
    client.post("/api/v1/auth/register", json=credentials)
    client.post("/api/v1/auth/login", json=credentials)
    tid = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": "traffic"},
        json={
            "title": "Traffic",
            "paper_text": "demo",
            "experiment_request": "demo",
            "review_scenario": "traffic_date_conflict",
            "requested_purpose": "formal_reproduction",
        },
    ).json()["task_id"]
    acts = Activities(app.state.store)
    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_database_filename=str(tmp_path / "temporal.sqlite"),
    ) as env:
        queue = "review-" + uuid4().hex

        def worker():
            return Worker(
                env.client,
                task_queue=queue,
                workflows=[DemoWorkflow],
                activities=[acts.snapshot, acts.transition],
            )

        handle = await env.client.start_workflow(
            DemoWorkflow.run, tid, id=tid, task_queue=queue
        )
        async with worker():
            await until(app.state.store, tid, "needs_input")
        # Worker restart with no answer must preserve exact gap, revision and no coding.
        before = client.get(f"/api/v1/tasks/{tid}/review").json()
        async with worker():
            await asyncio.sleep(1.2)
            assert client.get(f"/api/v1/tasks/{tid}/review").json() == before
            assert all(e["stage"] == "intake" for e in app.state.store.events(tid, 0))
        body = {
            "revision": 1,
            "gap_id": "traffic-date-identity",
            "choice": "use_alternative",
        }
        headers = {"Idempotency-Key": "confirm"}
        response = client.post(
            f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers
        )
        assert response.status_code == 200
        assert (
            client.post(
                f"/api/v1/tasks/{tid}/decisions", json=body, headers=headers
            ).json()
            == response.json()
        )
        async with worker():
            await asyncio.wait_for(handle.result(), 30)
        review = client.get(f"/api/v1/tasks/{tid}/review").json()
        assert review["task_status"] == "succeeded" and review["locked_revision"] == 2
        assert (
            review["purpose"] == "diagnostic" and not review["formal_training_allowed"]
        )
        assert len(review["decisions"]) == 1
        events = app.state.store.events(tid, 0)
        assert (
            len(
                [
                    e
                    for e in events
                    if e["stage"] == "coding" and e["status"] == "succeeded"
                ]
            )
            == 1
        )
