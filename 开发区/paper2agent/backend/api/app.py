import asyncio
import base64
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Literal
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import FastAPI, Request, Response, Header, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException
from backend.config import Settings
from backend import review as reviews
from backend.contracts.review import (
    ReviewState,
    DecisionInput,
    DecisionReceipt,
    ReviewEvents,
)
from backend.contracts.models import (
    ArtifactRef,
    Created,
    Credentials,
    Error,
    Identity,
    InputPatch,
    TaskInput,
    TaskItem,
    TaskList,
    TaskView,
)
from backend.store import Store, Conflict, Missing, dumps, now, uid

hasher = PasswordHasher()
DUMMY = hasher.hash("dummy-password-never-valid")
TERMINAL = {"succeeded", "failed", "cancelled"}


class D10Create(BaseModel):
    # A web client may select only the built-in synthetic exercise.
    model_config = ConfigDict(extra="forbid")


class D10Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["succeeded", "failed", "timed_out", "sandbox_unavailable", "blocked", "setup_failed"]
    exit_code: int | None
    stdout: str
    stderr: str
    elapsed_seconds: float = Field(ge=0)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    stdout_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    stderr_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sandbox_started: bool
    round: int = Field(ge=1, le=2)
    recorded_at_unix: float = Field(ge=0)


class D10FixtureCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1.0.0"]
    kind: Literal["synthetic_fixture_evaluator"]
    candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    structure_ok: bool
    passed: bool
    limitation: str
    reason: str | None = None
    job_status: Literal["succeeded", "failed", "timed_out", "sandbox_unavailable"] | None = None
    exit_code: int | None = None
    observed_stdout: str | None = None
    expected_stdout: str | None = None


class D10State(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0.0"]
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=1)
    round: int = Field(ge=1, le=2)
    status: Literal["initializing", "waiting_response", "running", "failed_awaiting_repair", "completed", "blocked"]
    driver_source: Literal["codex_dialogue_simulation"]
    model_calls: Literal[0]
    api_cost: float = Field(ge=0, le=0)
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    feedback: D10Feedback | None = None
    independent_fixture_check: D10FixtureCheck | None = None
    error_type: str | None = None


class ApiError(Exception):
    def __init__(self, status, code, message, fields=None):
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


def create_app(settings=None):
    s = settings or Settings()
    store = Store(s.database)
    # An outbox entry is created only after a machine-local, single-use grant.
    with store.tx() as db:
        db.execute("CREATE TABLE IF NOT EXISTS paid3_runs(owner TEXT NOT NULL, run_id TEXT PRIMARY KEY, submitted INTEGER NOT NULL DEFAULT 0)")

    async def dispatch_paid3_once(client):
        from backend.api.paid3_gate import config, claimed
        from backend.paid3.flow import Paid3Workflow
        from temporalio.common import WorkflowIDReusePolicy
        from temporalio.exceptions import WorkflowAlreadyStartedError
        grant = config(s)
        if not grant or not claimed(grant):
            return
        with store.tx() as db:
            row = db.execute("SELECT owner,run_id FROM paid3_runs WHERE submitted=0 AND owner=? AND run_id=?", (grant["account_id"], grant["run_id"])).fetchone()
        if row is None:
            return
        try:
            try:
                await client.start_workflow(Paid3Workflow.run, {"account_id": row["owner"], "run_id": row["run_id"]}, id="p2a-paid3-" + row["run_id"], task_queue=s.queue, id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE)
            except WorkflowAlreadyStartedError:
                pass
            with store.tx() as db:
                db.execute("UPDATE paid3_runs SET submitted=1 WHERE owner=? AND run_id=?", (row["owner"], row["run_id"]))
        except Exception:
            # The fixed Temporal ID prevents a second workflow after uncertain dispatch.
            return

    async def dispatch_d10_once(client):
        from temporalio.common import WorkflowIDReusePolicy
        from temporalio.exceptions import WorkflowAlreadyStartedError
        from backend.d10.temporal_flow import D10Workflow
        import logging

        with store.tx() as c:
            pending = [dict(row) for row in c.execute(
                "SELECT owner, run_id FROM d10_runs WHERE submitted=0"
            )]
        for row in pending:
            try:
                try:
                    await client.start_workflow(
                        D10Workflow.run,
                        {"account_id": row["owner"], "run_id": row["run_id"]},
                        id=f"p2a-d10-{row['run_id']}",
                        task_queue=s.queue,
                        id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                    )
                except WorkflowAlreadyStartedError:
                    pass
                with store.tx() as c:
                    c.execute("UPDATE d10_runs SET submitted=1 WHERE owner=? AND run_id=?",
                              (row["owner"], row["run_id"]))
            except Exception as e:
                logging.getLogger(__name__).warning(
                    "D10 dispatch unavailable: %s", type(e).__name__
                )

    async def dispatch():
        from temporalio.client import Client
        from temporalio.common import WorkflowIDReusePolicy
        from temporalio.exceptions import WorkflowAlreadyStartedError
        from backend.workflow.flow import DemoWorkflow
        import logging

        while True:
            try:
                client = await Client.connect(s.temporal_address, namespace=s.namespace)
                with store.tx() as c:
                    pending = [
                        r[0]
                        for r in c.execute("SELECT id FROM tasks WHERE submitted=0")
                    ]
                for tid in pending:
                    try:
                        await client.start_workflow(
                            DemoWorkflow.run,
                            tid,
                            id=f"p2a-{tid}",
                            task_queue=s.queue,
                            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                        )
                    except WorkflowAlreadyStartedError:
                        pass
                    with store.tx() as c:
                        c.execute("UPDATE tasks SET submitted=1 WHERE id=?", (tid,))
                await dispatch_d10_once(client)
                await dispatch_paid3_once(client)
            except Exception as e:
                logging.getLogger(__name__).warning(
                    "Temporal dispatch unavailable: %s", type(e).__name__
                )
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(dispatch()) if s.dispatch else None
        yield
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="Paper2Agent D01",
        version="1.2.0",
        lifespan=lifespan,
        responses={
            status: {"model": Error} for status in (401, 403, 404, 409, 413, 422, 500)
        },
    )
    app.state.store = store
    app.state.dispatch_d10_once = dispatch_d10_once
    app.state.dispatch_paid3_once = dispatch_paid3_once

    @app.middleware("http")
    async def guard(request, call_next):
        request.state.request_id = uid()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            # Required on all writes including login to prevent login CSRF.
            if request.headers.get("origin") != s.origin:
                return error(
                    request, 403, "origin_rejected", "写操作要求配置的同源 Origin"
                )
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def error(request, status, code, message, fields=None):
        return JSONResponse(
            status_code=status,
            content=Error(
                code=code,
                message=message,
                field_errors=fields or {},
                request_id=request.state.request_id,
            ).model_dump(),
        )

    @app.exception_handler(ApiError)
    async def api_error(request, e):
        return error(request, e.status, e.code, e.message, e.fields)

    @app.exception_handler(reviews.ReviewRejected)
    async def review_error(request, e):
        return error(request, 422, e.code, e.message)

    @app.exception_handler(Missing)
    async def missing(request, e):
        return error(request, 404, "not_found", "资源不存在")

    @app.exception_handler(Conflict)
    async def conflict(request, e):
        return error(request, 409, "conflict", str(e))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, e):
        return error(
            request,
            422,
            "invalid_request",
            "请求校验失败",
            {".".join(map(str, x["loc"])): x["msg"] for x in e.errors()},
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, e):
        return error(request, e.status_code, "http_error", str(e.detail))

    def identity(request):
        token = hashlib.sha256(
            request.cookies.get("p2a_session", "").encode()
        ).hexdigest()
        with store.tx() as c:
            r = c.execute(
                "SELECT u.* FROM sessions s JOIN users u ON s.user=u.id WHERE s.token=? AND s.expires>?",
                (token, time.time()),
            ).fetchone()
        if not r:
            raise ApiError(401, "unauthenticated", "请先登录")
        return Identity(user_id=r["id"], account_id=r["account"], email=r["email"])

    def owned(request, tid):
        return store.get(tid, identity(request).account_id)

    def validate_refs(c, owner, inp):
        for ref in ([inp.paper_ref] if inp.paper_ref else []) + inp.code_refs:
            r = c.execute(
                "SELECT ref FROM artifacts WHERE id=? AND owner=?",
                (ref.artifact_id, owner),
            ).fetchone()
            if not r or json.loads(r[0]) != ref.model_dump():
                raise ApiError(422, "invalid_reference", "产物引用不可用")

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": "demo", "schema_version": "1.0.0"}

    def d10_owner_dir(request):
        account_id = identity(request).account_id
        if not re.fullmatch(r"[0-9a-f]{32}", account_id):
            raise ApiError(500, "d10_storage_error", "运行目录不可用")
        base = Path(s.database).absolute().parent / "d10-runs"
        account = base / account_id
        # Do not follow pre-existing links in the managed run tree.
        for path in (base, account):
            if path.is_symlink():
                raise ApiError(500, "d10_storage_error", "运行目录不可用")
            path.mkdir(mode=0o700, exist_ok=True)
            if not path.is_dir():
                raise ApiError(500, "d10_storage_error", "运行目录不可用")
        return account

    def d10_view(state, expected_id):
        fields = (
            "schema_version", "run_id", "revision", "round", "status",
            "driver_source", "model_calls", "api_cost", "request_id",
            "feedback", "independent_fixture_check", "error_type",
        )
        if (not isinstance(state, dict) or state.get("run_id") != expected_id
                or state.get("driver_source") != "codex_dialogue_simulation"
                or type(state.get("model_calls")) is not int or state["model_calls"] != 0
                or type(state.get("api_cost")) not in (int, float) or state["api_cost"] != 0):
            raise ApiError(500, "d10_state_error", "运行状态不可用")
        try:
            return D10State.model_validate({key: state[key] for key in fields if key in state}).model_dump(exclude_unset=True)
        except ValidationError:
            raise ApiError(500, "d10_state_error", "运行状态不可用")

    def read_d10_state(account, run_id):
        run = account / run_id
        state_file = run / "state.json"
        if run.is_symlink() or state_file.is_symlink() or not run.is_dir():
            raise Missing()
        with state_file.open("r", encoding="utf-8") as f:
            return d10_view(json.load(f), run_id)

    @app.post("/api/v1/d10/runs", status_code=201, response_model=D10State, response_model_exclude_unset=True)
    def create_d10_run(request: Request, body: D10Create,
                       idempotency_key: str = Header(min_length=1, max_length=200)):
        from backend.d10.dialogue_bridge import init_run
        try:
            account = d10_owner_dir(request)
            owner = account.name
            # BEGIN IMMEDIATE serializes same-key creators across API processes.
            with store.tx() as c:
                existing = c.execute(
                    "SELECT run_id FROM d10_runs WHERE owner=? AND idem=?",
                    (owner, idempotency_key),
                ).fetchone()
                if existing:
                    return read_d10_state(account, existing["run_id"])
                with tempfile.TemporaryDirectory(prefix=".init-", dir=account) as scratch:
                    temporary_run = Path(scratch) / "run"
                    state = init_run(temporary_run)
                    run_id = state.get("run_id", "")
                    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
                        raise ApiError(500, "d10_state_error", "运行状态不可用")
                    result = d10_view(state, run_id)
                    target = account / run_id
                    if target.exists() or target.is_symlink():
                        raise ApiError(409, "d10_conflict", "运行编号冲突，请重试")
                    os.rename(temporary_run, target)
                    # The outbox row is committed with its owner and idempotency key.
                    c.execute("INSERT INTO d10_runs(owner,run_id,idem) VALUES(?,?,?)",
                              (owner, run_id, idempotency_key))
                return result
        except ApiError:
            raise
        except Missing:
            raise ApiError(500, "d10_state_error", "运行状态不可用")
        except (OSError, ValueError, TypeError, sqlite3.Error):
            raise ApiError(500, "d10_storage_error", "运行创建失败")

    @app.get("/api/v1/d10/runs/{run_id}", response_model=D10State, response_model_exclude_unset=True)
    def get_d10_run(run_id: str, request: Request):
        try:
            account = d10_owner_dir(request)
            if not re.fullmatch(r"[0-9a-f]{32}", run_id):
                raise Missing()
            with store.tx() as c:
                row = c.execute("SELECT 1 FROM d10_runs WHERE owner=? AND run_id=?",
                                (account.name, run_id)).fetchone()
            if row is None:
                raise Missing()
            return read_d10_state(account, run_id)
        except (ApiError, Missing):
            raise
        except FileNotFoundError:
            raise Missing()
        except (OSError, ValueError, TypeError, sqlite3.Error):
            raise ApiError(500, "d10_state_error", "运行状态不可用")

    def paid3_grant(request):
        from backend.api.paid3_gate import config
        grant = config(s, request)
        actor = identity(request)
        if not grant or grant["account_id"] != actor.account_id:
            raise Missing()
        return grant

    def paid3_state(grant):
        from backend.paid3.synthetic import _state, run_root
        ids = {"account_id": grant["account_id"], "run_id": grant["run_id"]}
        state = _state(run_root(ids, s.database), ids)
        # Only project public progress: never return logs, paths, prompts or private scores.
        stages = state.get("stages", [])
        if len(stages) != 3 or [v.get("stage") for v in stages] != ["intake", "coding", "evaluation"]:
            raise ValueError("invalid state")
        if state.get("status") not in ("queued", "running", "completed", "failed", "blocked"):
            raise ValueError("invalid state")
        for stage in stages:
            if stage.get("status") not in ("pending", "running", "succeeded", "failed", "blocked"):
                raise ValueError("invalid state")
        return {"run_id": ids["run_id"], "status": state["status"], "driver_source": "deepseek_paid_api", "model_calls": state.get("model_calls", 0), "attempted_model_calls": state.get("attempted_model_calls", 0), "actual_cost_yuan": None, "stages": [{"stage": v["stage"], "status": v["status"]} for v in stages]}

    @app.get("/api/v1/paid3/current", include_in_schema=False)
    def paid3_current(request: Request):
        from backend.api.paid3_gate import claimed, used
        grant = paid3_grant(request)
        try:
            with store.tx() as db:
                row = db.execute("SELECT 1 FROM paid3_runs WHERE owner=? AND run_id=?", (grant["account_id"], grant["run_id"])).fetchone()
            if row is None:
                return {"available": not used(grant), "state": None}
            if not claimed(grant):
                raise ApiError(409, "paid3_uncertain", "授权状态不明确，需要人工核对")
            return {"available": False, "state": paid3_state(grant)}
        except ApiError:
            raise
        except (OSError, ValueError, TypeError, sqlite3.Error):
            raise ApiError(500, "paid3_state_error", "运行状态不可用")

    @app.post("/api/v1/paid3/current", status_code=201, include_in_schema=False)
    def paid3_start(request: Request, body: D10Create):
        from backend.api.paid3_gate import claim, claimed
        from backend.paid3.synthetic import init_run
        grant = paid3_grant(request)
        ids = {"account_id": grant["account_id"], "run_id": grant["run_id"]}
        try:
            with store.tx() as db:
                row = db.execute("SELECT 1 FROM paid3_runs WHERE owner=? AND run_id=?", (ids["account_id"], ids["run_id"])).fetchone()
                if row:
                    if not claimed(grant):
                        raise ApiError(409, "paid3_uncertain", "授权状态不明确，需要人工核对")
                    return paid3_state(grant)
                # A failed or interrupted creation consumes the grant and blocks re-creation.
                if not claim(grant):
                    raise ApiError(409, "paid3_uncertain", "授权已消耗或状态不明确，需要人工核对")
                base = Path(s.database).absolute().parent / "paid3-runs"
                account = base / ids["account_id"]
                for path in (base, account):
                    if path.is_symlink():
                        raise ValueError("invalid path")
                    path.mkdir(mode=0o700, exist_ok=True)
                    if not path.is_dir() or path.resolve() != path:
                        raise ValueError("invalid path")
                root = account / ids["run_id"]
                root.mkdir(mode=0o700)
                init_run(root, ids)
                db.execute("INSERT INTO paid3_runs(owner,run_id) VALUES(?,?)", (ids["account_id"], ids["run_id"]))
            return paid3_state(grant)
        except ApiError:
            raise
        except (OSError, ValueError, TypeError, sqlite3.Error):
            raise ApiError(500, "paid3_creation_error", "创建失败，授权状态需要人工核对")

    @app.post("/api/v1/auth/register", status_code=201, response_model=Identity)
    def register(body: Credentials):
        ident = Identity(user_id=uid(), account_id=uid(), email=body.email)
        password = hasher.hash(body.password)
        try:
            with store.tx() as c:
                c.execute(
                    "INSERT INTO users VALUES(?,?,?,?)",
                    (ident.user_id, ident.account_id, ident.email, password),
                )
        except sqlite3.IntegrityError:
            raise ApiError(409, "email_exists", "邮箱已注册")
        return ident

    @app.post("/api/v1/auth/login", response_model=Identity)
    def login(body: Credentials, response: Response):
        with store.tx() as c:
            row = c.execute(
                "SELECT * FROM users WHERE email=?", (body.email,)
            ).fetchone()
        try:
            valid = hasher.verify(row["password"] if row else DUMMY, body.password)
        except VerificationError:
            valid = False
        if not valid or not row:
            raise ApiError(401, "invalid_credentials", "邮箱或密码错误")
        token = secrets.token_urlsafe(32)
        with store.tx() as c:
            c.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (
                    hashlib.sha256(token.encode()).hexdigest(),
                    row["id"],
                    time.time() + 86400,
                ),
            )
        response.set_cookie(
            "p2a_session",
            token,
            httponly=True,
            secure=s.secure_cookie,
            samesite="strict",
            max_age=86400,
            path="/",
        )
        return Identity(
            user_id=row["id"], account_id=row["account"], email=row["email"]
        )

    @app.get("/api/v1/auth/me", response_model=Identity)
    def me(request: Request):
        return identity(request)

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request):
        identity(request)
        with store.tx() as c:
            c.execute(
                "DELETE FROM sessions WHERE token=?",
                (hashlib.sha256(request.cookies["p2a_session"].encode()).hexdigest(),),
            )
        res = Response(status_code=204)
        res.delete_cookie(
            "p2a_session",
            path="/",
            secure=s.secure_cookie,
            httponly=True,
            samesite="strict",
        )
        return res

    @app.post("/api/v1/tasks", status_code=201, response_model=Created)
    def create(
        body: TaskInput,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=200),
    ):
        owner = identity(request).account_id
        with store.tx() as c:
            validate_refs(c, owner, body)
        payload = body.model_dump(mode="json", by_alias=True)
        for field, default in (
            ("review_scenario", "none"),
            ("requested_purpose", "demo"),
            ("fault_scenario", "none"),
        ):
            if payload[field] == default:
                payload.pop(field)
        view = store.create(owner, payload, idempotency_key)
        return {k: view[k] for k in ("task_id", "revision", "status")}

    @app.get("/api/v1/tasks", response_model=TaskList)
    def listing(
        request: Request,
        cursor: str | None = None,
        limit: int = Query(20, ge=1, le=100),
    ):
        owner = identity(request).account_id
        boundary = None
        if cursor:
            try:
                boundary = json.loads(base64.urlsafe_b64decode(cursor).decode())
                if (
                    not isinstance(boundary, list)
                    or len(boundary) != 2
                    or not all(isinstance(x, str) for x in boundary)
                ):
                    raise ValueError()
            except Exception:
                raise ApiError(422, "invalid_cursor", "游标无效")
        with store.tx() as c:
            sql = "SELECT id,view,updated FROM tasks WHERE owner=?"
            args = [owner]
            if boundary:
                sql += " AND (updated < ? OR (updated = ? AND id < ?))"
                args += [boundary[0], boundary[0], boundary[1]]
            rows = c.execute(
                sql + " ORDER BY updated DESC,id DESC LIMIT ?", args + [limit + 1]
            ).fetchall()
        items = [
            TaskItem(
                task_id=r["id"],
                title=json.loads(r["view"])["title"],
                status=json.loads(r["view"])["status"],
                updated_at=r["updated"],
            )
            for r in rows[:limit]
        ]
        nxt = (
            base64.urlsafe_b64encode(
                dumps([rows[limit - 1]["updated"], rows[limit - 1]["id"]]).encode()
            ).decode()
            if len(rows) > limit
            else None
        )
        return TaskList(items=items, next_cursor=nxt)

    @app.get("/api/v1/tasks/{tid}", response_model=TaskView)
    def detail(tid: str, request: Request):
        return json.loads(owned(request, tid)["view"])

    @app.get("/api/v1/tasks/{tid}/review", response_model=ReviewState)
    def review_state(tid: str, request: Request):
        owner = identity(request).account_id
        with store.tx() as c:
            row = store.get(tid, owner, c)
            return reviews.state(c, row)

    @app.get("/api/v1/tasks/{tid}/review/events", response_model=ReviewEvents)
    def review_events(tid: str, request: Request, after: int = Query(0, ge=0)):
        owner = identity(request).account_id
        with store.tx() as c:
            store.get(tid, owner, c)
            items = [
                json.loads(r[0])
                for r in c.execute(
                    "SELECT body FROM review_events WHERE task=? AND seq>? ORDER BY seq LIMIT 100",
                    (tid, after),
                )
            ]
        return {
            "items": items,
            "next_cursor": items[-1]["event_id"] if items else after,
        }

    @app.post("/api/v1/tasks/{tid}/decisions", response_model=DecisionReceipt)
    def decision(
        tid: str,
        body: DecisionInput,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=200),
    ):
        actor = identity(request)
        return reviews.submit(
            store, tid, actor.account_id, actor.user_id, body, idempotency_key
        )

    @app.post("/api/v1/tasks/{tid}/inputs", response_model=Created)
    def inputs(tid: str, body: InputPatch, request: Request):
        owner = identity(request).account_id
        with store.tx() as c:
            row = store.get(tid, owner, c)
            view = json.loads(row["view"])
            if (
                view["revision"] != body.revision
                or view["status"] != "needs_input"
                or row["cancel_requested"]
            ):
                raise Conflict("仅待补料且 revision 匹配时可更新")
            if reviews.pending(c, row):
                raise Conflict("请通过 decisions 接口确认当前实验缺口")
            data = json.loads(row["input"])
            data.update(body.model_dump(exclude={"revision"}, exclude_none=True))
            if not data.get("paper_text") and not data.get("paper_ref"):
                raise ApiError(
                    422,
                    "missing_input",
                    "论文材料仍缺失",
                    {"paper_text": "请补充论文文字"},
                )
            TaskInput.model_validate(data)
            c.execute(
                "INSERT OR IGNORE INTO input_revisions VALUES(?,?,?)",
                (tid, view["revision"], row["input"]),
            )
            view["revision"] += 1
            c.execute(
                "INSERT INTO input_revisions VALUES(?,?,?)",
                (tid, view["revision"], dumps(data)),
            )
            c.execute(
                "UPDATE tasks SET input=?,view=?,updated=? WHERE id=?",
                (dumps(data), dumps(view), now(), tid),
            )
        return {k: view[k] for k in ("task_id", "revision", "status")}

    @app.post("/api/v1/tasks/{tid}/cancel", status_code=202, response_model=Created)
    def cancel(tid: str, request: Request):
        owner = identity(request).account_id
        with store.tx() as c:
            row = store.get(tid, owner, c)
            view = json.loads(row["view"])
            if view["status"] not in TERMINAL:
                c.execute("UPDATE tasks SET cancel_requested=1 WHERE id=?", (tid,))
        return {k: view[k] for k in ("task_id", "revision", "status")}

    @app.get(
        "/api/v1/tasks/{tid}/events",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def events(
        tid: str,
        request: Request,
        after: int | None = Query(None, ge=0),
        last_event_id: str | None = Header(None),
    ):
        owned(request, tid)
        try:
            cursor = after if after is not None else int(last_event_id or 0)
        except ValueError:
            raise ApiError(422, "invalid_cursor", "事件游标无效")
        if cursor < 0:
            raise ApiError(422, "invalid_cursor", "事件游标无效")

        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                try:
                    row = owned(request, tid)
                except ApiError:
                    break
                batch = store.events(tid, cursor)
                for event in batch:
                    cursor = event["event_id"]
                    yield f"id: {cursor}\nevent: stage\ndata: {dumps(event)}\n\n"
                if json.loads(row["view"])["status"] in TERMINAL:
                    break
                yield ": keepalive\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post(
        "/api/v1/artifacts",
        status_code=201,
        response_model=ArtifactRef,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
            }
        },
    )
    async def upload(request: Request):
        owner = identity(request).account_id
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 2 * 1024 * 1024:
                raise ApiError(413, "upload_too_large", "小文件上限为 2 MiB")
            chunks.append(chunk)
        with store.tx() as c:
            return store.artifact(
                c,
                {"id": None, "owner": owner},
                uid(),
                b"".join(chunks),
                "application/octet-stream",
            )

    @app.get(
        "/api/v1/artifacts/{aid}",
        response_class=Response,
        responses={
            200: {
                "content": {
                    "application/octet-stream": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                }
            }
        },
    )
    def download(aid: str, request: Request):
        owner = identity(request).account_id
        with store.tx() as c:
            row = c.execute(
                "SELECT * FROM artifacts WHERE id=? AND owner=?", (aid, owner)
            ).fetchone()
        if not row:
            raise Missing()
        ref = json.loads(row["ref"])
        if hashlib.sha256(row["data"]).hexdigest() != ref["sha256"]:
            raise ApiError(500, "artifact_corrupt", "产物校验失败")
        return Response(
            row["data"],
            media_type=ref["media_type"],
            headers={"Content-Disposition": f'attachment; filename="{aid}"'},
        )

    return app


app = create_app()
