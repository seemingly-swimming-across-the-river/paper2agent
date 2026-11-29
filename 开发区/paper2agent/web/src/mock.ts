import {
  stages,
  type Task,
  type TaskItem,
  type Input,
  type User,
  type Event,
  type Artifact,
} from "./types";
type DB = {
  users: Record<string, { password: string; user: User }>;
  session?: string;
  tasks: Record<
    string,
    {
      owner: string;
      task: Task & TaskItem;
      input: Input;
      created: number;
      events: Event[];
    }
  >;
  keys: Record<string, { body: string; id: string }>;
  files: Record<string, { owner: string; text: string; ref: Artifact }>;
};
const key = "p2a-d06-mock-v1";
const read = (): DB =>
  JSON.parse(
    localStorage.getItem(key) || '{"users":{},"tasks":{},"keys":{},"files":{}}',
  );
const save = (db: DB) => localStorage.setItem(key, JSON.stringify(db));
const reply = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const failure = (status: number, message: string) =>
  reply(
    {
      code: "MOCK_" + status,
      message,
      field_errors: {},
      request_id: crypto.randomUUID(),
    },
    status,
  );
export async function mockFetch(
  url: RequestInfo | URL,
  init: RequestInit = {},
): Promise<Response> {
  const db = read(),
    u = new URL(String(url), location.origin),
    path = u.pathname.replace("/api/v1", ""),
    method = init.method || "GET";
  const body = typeof init.body === "string" ? JSON.parse(init.body) : {};
  if (path === "/auth/register") {
    const email = body.email.toLowerCase();
    if (db.users[email]) return failure(409, "邮箱已注册，请登录");
    db.users[email] = {
      password: body.password,
      user: {
        email,
        user_id: crypto.randomUUID(),
        account_id: crypto.randomUUID(),
      },
    };
    save(db);
    return reply({}, 201);
  }
  if (path === "/auth/login") {
    const email = body.email.toLowerCase();
    if (db.users[email]?.password !== body.password)
      return failure(401, "邮箱或密码错误");
    db.session = email;
    save(db);
    return reply(db.users[email].user);
  }
  const owner = db.session;
  if (!owner) return failure(401, "会话已过期，请重新登录");
  if (path === "/auth/me") return reply(db.users[owner].user);
  if (path === "/auth/logout") {
    delete db.session;
    save(db);
    return reply(null, 204);
  }
  const addFile = (text: string, media_type: string): Artifact => {
    const artifact_id = crypto.randomUUID();
    const ref = {
      artifact_id,
      uri: "mock:" + artifact_id,
      sha256: "",
      size_bytes: new Blob([text]).size,
      media_type,
    };
    db.files[artifact_id] = { owner, text, ref };
    return ref;
  };
  if (path === "/artifacts" && method === "POST") {
    const file = init.body as File;
    const ref = addFile(await file.text(), file.type);
    save(db);
    return reply(ref, 201);
  }
  if (path.startsWith("/artifacts/")) {
    const f = db.files[path.split("/")[2]];
    return f?.owner === owner
      ? new Response(f.text, { headers: { "Content-Type": f.ref.media_type } })
      : failure(404, "文件不可用");
  }
  if (path === "/tasks" && method === "POST") {
    const k = owner + ":" + new Headers(init.headers).get("Idempotency-Key");
    if (db.keys[k])
      return db.keys[k].body === JSON.stringify(body)
        ? reply(db.tasks[db.keys[k].id].task, 201)
        : failure(409, "创建内容已变更，请重新提交");
    const task_id = crypto.randomUUID();
    const task: Task & TaskItem = {
      task_id,
      title: body.title,
      status: "queued",
      revision: 1,
      updated_at: new Date().toISOString(),
      stages: stages.map((stage) => ({
        stage,
        status: "pending",
        summary: "等待执行",
        artifact_refs: [],
      })),
      artifact_refs: [],
    };
    db.tasks[task_id] = {
      owner,
      task,
      input: body,
      created: Date.now(),
      events: [],
    };
    db.keys[k] = { body: JSON.stringify(body), id: task_id };
    save(db);
    return reply(task, 201);
  }
  if (path === "/tasks") {
    const all = Object.values(db.tasks)
      .filter((x) => x.owner === owner)
      .map((x) => x.task)
      .sort(
        (a, b) =>
          b.updated_at.localeCompare(a.updated_at) ||
          b.task_id.localeCompare(a.task_id),
      );
    const start = Number(u.searchParams.get("cursor") || 0),
      limit = 12;
    return reply({
      items: all.slice(start, start + limit),
      next_cursor: start + limit < all.length ? String(start + limit) : null,
    });
  }
  const [, , id, action] = path.split("/");
  const row = db.tasks[id];
  if (!row || row.owner !== owner) return failure(404, "任务不可用");
  const t = row.task;
  if (action === "cancel" && method === "POST") {
    if (!["succeeded", "failed", "cancelled"].includes(t.status))
      t.status = "cancelled";
    save(db);
    return reply(t);
  }
  if (action === "inputs" && method === "POST") {
    if (body.revision !== t.revision)
      return failure(409, "材料版本已更新，请刷新后重试");
    row.input.paper_text = body.paper_text;
    t.revision++;
    t.status = "queued";
    row.created = Date.now();
    delete t.field_errors;
    save(db);
    return reply(t);
  }
  if (!["succeeded", "failed", "cancelled"].includes(t.status)) {
    const step = Math.min(5, Math.floor((Date.now() - row.created) / 2000));
    if (!row.input.paper_text && !row.input.paper_ref) {
      t.status = "needs_input";
      t.field_errors = { paper_text: "请补充论文文字或 PDF" };
      t.stages[0].summary = "缺少论文材料";
    } else {
      t.status = step === 5 ? "succeeded" : "running";
      t.stages.forEach((s, i) => {
        s.status =
          step > i * 2 ? "succeeded" : step === i * 2 ? "running" : "pending";
        s.summary =
          s.status === "succeeded"
            ? "演示步骤完成"
            : s.status === "running"
              ? "正在执行演示步骤"
              : "等待前置节点";
      });
      if (row.input.experiment_request.includes("[fail]") && step >= 3) {
        t.status = "failed";
        t.stages[1].status = "failed";
        t.stages[1].summary = "演示：执行预算耗尽";
        t.stages[2].status = "skipped";
      }
      if (step >= 3 && !t.artifact_refs.length) {
        t.artifact_refs.push(
          addFile('# 演示代码\nprint("demo")\n', "text/x-python"),
        );
      }
      if (t.status === "succeeded" && t.artifact_refs.length === 1) {
        t.artifact_refs.push(
          addFile(
            "# 演示实验报告\n\n三个模拟节点已完成。\n\n指标：演示 MAE 0.12，不代表论文复现结果。",
            "text/markdown",
          ),
        );
        t.stages[2].summary = "演示 MAE：0.12；真实指标尚未计算";
      }
    }
    const signature = t.status + ":" + t.stages.map((s) => s.status).join(":");
    if (row.events.at(-1)?.message !== signature) {
      row.events.push({
        event_id: row.events.length + 1,
        task_id: id,
        revision: t.revision,
        schema_version: "1.0.0",
        stage:
          t.stages.find((s) => s.status === "running")?.stage || "evaluation",
        status: t.status,
        timestamp: new Date().toISOString(),
        message: signature,
      });
      t.updated_at = new Date().toISOString();
    }
    save(db);
  }
  if (action === "events")
    return reply(
      row.events.filter(
        (e) => Number(e.event_id) > Number(u.searchParams.get("after") || 0),
      ),
    );
  return reply(t);
}
