import asyncio
import base64
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import FastAPI, Request, Response, Header, Query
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


class ApiError(Exception):
    def __init__(self, status, code, message, fields=None):
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


def create_app(settings=None):
    s = settings or Settings()
    store = Store(s.database)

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
        version="1.1.0",
        lifespan=lifespan,
        responses={
            status: {"model": Error} for status in (401, 403, 404, 409, 413, 422, 500)
        },
    )
    app.state.store = store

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
