import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import { api, ApiError, mockMode, subscribe } from "./api";
import {
  stages,
  type User,
  type Task,
  type TaskItem,
  type Evaluation,
  type Input,
  type Event as StageEvent,
} from "./types";
import "./style.css";
import { provenanceLabel } from "./result-labels";
import { GapPanel, type GapDecision } from "./gaps/GapPanel";
import { gapView } from "./gaps/adapter";
import { useReview } from "./gaps/useReview";
import { ReviewSummary } from "./gaps/ReviewSummary";
import { D10Workbench } from "./d10/D10Workbench";
import { Paid3Workbench } from "./paid3/Paid3Workbench";
import { storageKey as d10StorageKey } from "./d10/client";
const names = {
  intake: "论文理解",
  coding: "代码编写与实验运行",
  evaluation: "评估与展示",
};
const labels: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  needs_input: "等待补料",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
  pending: "等待中",
  skipped: "已跳过",
};
const empty = {
  title: "",
  paper_text: "",
  experiment_request: "",
  datasets: "",
  evaluation_request: "",
  budget: "300",
  scenario: "none",
};
function App() {
  const [user, setUser] = useState<User | null>(null),
    [ready, setReady] = useState(false),
    [register, setRegister] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [items, setItems] = useState<TaskItem[]>([]),
    [cursor, setCursor] = useState<string | null>(null),
    [selected, setSelected] = useState(location.hash.slice(1)),
    [task, setTask] = useState<Task | null>(null),
    [events, setEvents] = useState<StageEvent[]>([]),
    [draft, setDraft] = useState(empty),
    [pdf, setPdf] = useState<File | null>(null),
    [code, setCode] = useState<File | null>(null),
    [evaluation, setEvaluation] = useState<Evaluation | null>(null),
    [report, setReport] = useState(""),
    [nav, setNav] = useState(false),
    [connection, setConnection] = useState(""),
    [fields, setFields] = useState<Record<string, string>>({});
  const reviewData = useReview(selected, user?.user_id || "");
  const review = reviewData.review;
  const userRef = useRef(user);
  userRef.current = user;
  const accountEpoch = useRef(0);
  const epoch = useRef(0),
    lock = useRef(false),
    createKey = useRef({ body: "", key: "" }),
    serial = useRef(0);
  const reset = () => {
    if (userRef.current) sessionStorage.removeItem(d10StorageKey(userRef.current.user_id));
    if (userRef.current)
      for (const key of Object.keys(sessionStorage))
        if (key.startsWith("gap-draft:" + userRef.current.user_id + ":"))
          sessionStorage.removeItem(key);
    accountEpoch.current++;
    epoch.current++;
    setUser(null);
    setRegister(false);
    setNav(false);
    setItems([]);
    setTask(null);
    setEvents([]);
    setReport("");
    setEvaluation(null);
    setSelected("");
    location.hash = "";
    setDraft(empty);
    setPdf(null);
    setCode(null);
    setCursor(null);
    createKey.current = { body: "", key: "" };
    uploads.current = new WeakMap();
    setFields({});
  };
  const fail = (e: unknown) => {
    setError(
      e instanceof ApiError && e.status === 404
        ? "任务不可用"
        : e instanceof Error
          ? e.message
          : "请求失败，请重试",
    );
    if (e instanceof ApiError) {
      const errors = { ...e.detail.field_errors };
      if (errors["budget_profile.max_seconds"])
        errors.budget = errors["budget_profile.max_seconds"];
      setFields(errors);
    }
  };
  useEffect(() => {
    const expired = () => {
      if (userRef.current)
        sessionStorage.removeItem("draft:" + userRef.current.user_id);
      reset();
      setError("会话已过期，请重新登录");
    };
    window.addEventListener("session-expired", expired);
    void api
      .me()
      .then(setUser)
      .catch(() => {})
      .finally(() => setReady(true));
    const hash = () => setSelected(location.hash.slice(1));
    window.addEventListener("hashchange", hash);
    return () => {
      window.removeEventListener("session-expired", expired);
      window.removeEventListener("hashchange", hash);
    };
  }, []);
  async function list(next = "") {
    const generation = accountEpoch.current;
    try {
      const page = await api.list(next);
      if (generation !== accountEpoch.current) return;
      setItems((old) =>
        next
          ? [
              ...old,
              ...page.items.filter(
                (x) => !old.some((y) => x.task_id === y.task_id),
              ),
            ]
          : page.items,
      );
      setCursor(page.next_cursor);
    } catch (e) {
      if (generation === accountEpoch.current) fail(e);
    }
  }
  useEffect(() => {
    if (user) {
      queueMicrotask(() => void list());
      const saved = sessionStorage.getItem("draft:" + user.user_id);
      setDraft(saved ? JSON.parse(saved) : empty);
    }
  }, [user]);

  useEffect(() => {
    epoch.current++;
    const generation = epoch.current;
    setTask(null);
    setEvents([]);
    setReport("");
    setEvaluation(null);
    setError("");
    if (!user || !selected) return;
    let active = true;
    async function sync() {
      const n = ++serial.current;
      try {
        const snapshot = await api.task(selected);
        if (active && generation === epoch.current && n === serial.current) {
          setTask(snapshot);
          setItems((old) =>
            old.map((t) =>
              t.task_id === snapshot.task_id
                ? { ...t, title: snapshot.title, status: snapshot.status }
                : t,
            ),
          );
          setConnection("已同步");
          return snapshot.status;
        }
      } catch (e) {
        if (active && generation === epoch.current) {
          if (e instanceof TypeError) setConnection("连接中断，正在重连…");
          else fail(e);
          if (e instanceof ApiError && e.status === 404)
            return "failed" as const;
        }
      }
    }
    void sync();
    const stop = subscribe(
      selected,
      (e) => {
        if (active && generation === epoch.current)
          setEvents((old) =>
            old.some((x) => x.event_id === e.event_id) ? old : [...old, e],
          );
      },
      () => sync(),
      () => {
        if (active) setConnection("连接中断，正在重连…");
      },
    );
    return () => {
      active = false;
      stop();
    };
  }, [selected, user]);
  const evaluationIds =
    task?.stages
      .find((s) => s.stage === "evaluation")
      ?.artifact_refs.filter((a) => a.media_type === "application/json")
      .map((a) => a.artifact_id)
      .join(",") || "";
  useEffect(() => {
    let active = true;
    setEvaluation(null);
    if (!evaluationIds) return;
    const generation = epoch.current;
    void (async () => {
      for (const id of evaluationIds.split(",")) {
        try {
          const value = JSON.parse(await (await api.download(id)).text());
          if (
            active &&
            generation === epoch.current &&
            typeof value.evaluator_version === "string" &&
            Array.isArray(value.metrics)
          )
            setEvaluation(value);
        } catch {
          /* Downloads retain their own retry action in the artifact list. */
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [evaluationIds, selected]);
  async function submit(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setFields({});
    try {
      await action();
    } catch (e) {
      fail(e);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function choose(id: string) {
    epoch.current++;
    setSelected(id);
    location.hash = id;
    setNav(false);
  }
  const uploads = useRef(
    new WeakMap<File, Awaited<ReturnType<typeof api.upload>>>(),
  );
  async function uploadOnce(file: File) {
    const cached = uploads.current.get(file);
    if (cached) return cached;
    const ref = await api.upload(file);
    uploads.current.set(file, ref);
    return ref;
  }
  async function create() {
    const generation = epoch.current;
    const paper_ref = pdf ? await uploadOnce(pdf) : undefined;
    const code_refs = code ? [await uploadOnce(code)] : [];
    const input: Input = {
      ...(draft.scenario === "traffic_date_conflict"
        ? {
            review_scenario: "traffic_date_conflict" as const,
            requested_purpose: "formal_reproduction" as const,
          }
        : {}),
      title: draft.title,
      paper_text: draft.paper_text || undefined,
      paper_ref,
      experiment_request: draft.experiment_request,
      datasets: draft.datasets
        .split("\n")
        .filter(Boolean)
        .map((ref) => ({ ref, version: "", schema: {} })),
      code_refs,
      evaluation_request: draft.evaluation_request,
      budget_profile: { max_seconds: Number(draft.budget) },
    };
    const body = JSON.stringify(input);
    if (createKey.current.body !== body)
      createKey.current = { body, key: crypto.randomUUID() };
    const result = await api.create(input, createKey.current.key);
    if (generation !== epoch.current) return;
    setDraft(empty);
    if (user) sessionStorage.removeItem("draft:" + user.user_id);
    setPdf(null);
    setCode(null);
    choose(result.task_id);
    void list();
  }
  async function resolveGap(decision: GapDecision, key: string) {
    if (!task) return;
    const generation = epoch.current;
    if (
      decision.choiceId !== "replace_data" &&
      decision.choiceId !== "use_alternative"
    )
      throw new Error("此处理方式尚未支持，请刷新问题。");
    if (decision.choiceId === "replace_data" && !decision.file)
      throw new Error("请上传一份待校验的演示 CSV，文字说明不能代替文件。");
    const refs = decision.file ? [await uploadOnce(decision.file)] : [];
    if (generation !== epoch.current) return;
    try {
      await api.decide(
        task.task_id,
        {
          revision: decision.revision,
          gap_id: decision.gapId,
          choice: decision.choiceId,
          artifact_refs: refs,
          note: decision.note,
        },
        key,
      );
    } catch (e) {
      void reviewData.refresh().catch(() => {});
      throw e;
    }
    const snapshot = await api.task(task.task_id);
    if (generation === epoch.current) {
      setTask(snapshot);
      await reviewData.refresh();
      void list();
    }
  }
  async function file(id: string, preview = false) {
    const generation = epoch.current;
    const blob = await api.download(id);
    if (generation !== epoch.current) return;
    if (preview) {
      const text = await blob.text();
      if (generation === epoch.current) setReport(text);
    } else {
      const url = URL.createObjectURL(blob),
        a = document.createElement("a");
      a.href = url;
      a.download = id;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }
  function updateDraft(name: keyof typeof empty, value: string) {
    const next = { ...draft, [name]: value };
    setDraft(next);
    if (user)
      sessionStorage.setItem("draft:" + user.user_id, JSON.stringify(next));
  }
  const field = (
    name: keyof typeof empty,
    label: string,
    multiline = false,
    required = false,
  ) => (
    <label>
      {label}
      {multiline ? (
        <textarea
          required={required}
          value={draft[name]}
          onChange={(e) => updateDraft(name, e.target.value)}
        />
      ) : (
        <input
          required={required}
          type={name === "budget" ? "number" : "text"}
          min={name === "budget" ? 1 : undefined}
          max={name === "budget" ? 3600 : undefined}
          maxLength={name === "title" ? 200 : undefined}
          value={draft[name]}
          onChange={(e) => updateDraft(name, e.target.value)}
        />
      )}{" "}
      {fields[name] && <span role="alert">{fields[name]}</span>}
    </label>
  );
  if (!ready) return <main>正在恢复会话…</main>;
  if (!user)
    return (
      <main className="auth">
        <div className="brand">P / Paper2Agent</div>
        <h1>{register ? "创建账号" : "继续你的研究"}</h1>
        <p>让论文、实验与证据连接起来。</p>
        {mockMode && (
          <p className="notice">
            本地 mock 演示 · 请使用虚构邮箱和密码，演示数据保存在浏览器。
          </p>
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            void submit(async () => {
              const email = String(data.get("email")),
                password = String(data.get("password"));
              if (register) await api.register(email, password);
              const u = await api.login(email, password);
              setUser(u);
              setError("");
            });
          }}
        >
          <label>
            邮箱
            <input name="email" type="email" autoComplete="email" required />
            {fields.email && <span role="alert">{fields.email}</span>}
          </label>
          <label>
            密码
            <input
              name="password"
              type="password"
              minLength={12}
              autoComplete={register ? "new-password" : "current-password"}
              required
            />
            {fields.password && <span role="alert">{fields.password}</span>}
          </label>
          <button disabled={busy}>
            {busy ? "正在提交…" : register ? "注册并登录" : "登录"}
          </button>
        </form>
        {error && <p role="alert">{error}</p>}
        <button className="quiet" onClick={() => setRegister(!register)}>
          {register ? "已有账号？登录" : "没有账号？注册"}
        </button>
      </main>
    );
  return (
    <div className="shell">
      <aside className={nav ? "open" : ""}>
        <div className="brand">P / Paper2Agent</div>
        <button onClick={() => choose("")}>＋ 新建复现</button>
        <h2>我的任务</h2>
        {!items.length && <p>还没有任务，从一个研究问题开始。</p>}
        <nav>
          {items.map((t) => (
            <button
              className={
                "task-link " + (selected === t.task_id ? "active" : "")
              }
              key={t.task_id}
              onClick={() => choose(t.task_id)}
            >
              <strong>{t.title}</strong>
              <span>
                {labels[t.status]} ·{" "}
                {new Date(t.updated_at).toLocaleString("zh-CN")}
              </span>
            </button>
          ))}
        </nav>
        {cursor && (
          <button className="quiet" onClick={() => void list(cursor)}>
            加载更多
          </button>
        )}
        <div className="account">
          <span>{user.email}</span>
          <button
            className="quiet"
            disabled={busy}
            onClick={() =>
              void submit(async () => {
                await api.logout();
                sessionStorage.removeItem("draft:" + user.user_id);
                reset();
              })
            }
          >
            退出登录
          </button>
        </div>
      </aside>
      <main>
        <header>
          <button
            className="mobile quiet"
            onClick={() => setNav(!nav)}
            aria-expanded={nav}
          >
            ☰ 任务列表
          </button>
          <span>研究工作台 / {selected ? "任务详情" : "新建复现"}</span>
          <span>{mockMode ? "MOCK · 演示模式" : "API · 服务端模式"}</span>
        </header>
        {error && (
          <div className="notice" role="alert">
            {error}
            <button
              className="quiet"
              onClick={() => (selected ? choose("") : void list())}
            >
              返回 / 刷新列表
            </button>
          </div>
        )}
        {!selected ? (
          <>
            <section className="intro">
              <p className="eyebrow">从论文到可验证的实验</p>
              <h1>今天，复现什么？</h1>
              <p>提交研究材料，沿三个阶段查看执行过程与证据。</p>
            </section>
            {!mockMode && <><D10Workbench key={user.user_id} userId={user.user_id} /><Paid3Workbench key={`paid3:${user.user_id}`} /></>}
            {!mockMode && (
              <button
                className="quiet"
                onClick={() => {
                  const sample = {
                    ...empty,
                    title: "Traffic 数据日期核对",
                    paper_text:
                      "论文描述2015–2016，当前CSV日期为2016–2018，数据等价性尚未确认。",
                    experiment_request: "先核对数据身份，再恢复演示流程。",
                    scenario: "traffic_date_conflict",
                  };
                  setDraft(sample);
                  sessionStorage.setItem(
                    "draft:" + user.user_id,
                    JSON.stringify(sample),
                  );
                }}
              >
                使用 Traffic 补料示例
              </button>
            )}
            <form
              className="card composer"
              onSubmit={(e) => {
                e.preventDefault();
                void submit(create);
              }}
            >
              {draft.scenario === "traffic_date_conflict" && (
                <p className="notice">
                  Traffic
                  日期核对示例：请求正式复现前先确认数据身份。此处使用模拟建议与演示产物，不授予正式训练资格。
                </p>
              )}
              {field("title", "任务名称", false, true)}
              {field("experiment_request", "实验目标", true, true)}
              {field("paper_text", "论文文字 / 材料说明", true)}
              <label>
                或上传论文 PDF
                <input
                  type="file"
                  accept="application/pdf,.pdf"
                  onChange={(e) => setPdf(e.target.files?.[0] || null)}
                />
              </label>
              {field("datasets", "数据引用（每行一项）", true)}
              <details>
                <summary>辅助代码、评估方式与预算</summary>
                <label>
                  辅助代码
                  <input
                    type="file"
                    onChange={(e) => setCode(e.target.files?.[0] || null)}
                  />
                </label>
                {field("evaluation_request", "评估方式（可待补充）", true)}
                {field("budget", "运行时限（秒）")}
              </details>
              <p className="muted">
                缺失材料将在论文理解阶段提示补充。草稿自动保存在当前浏览器会话。
              </p>
              <button disabled={busy}>
                {busy ? "正在创建…" : "开始复现 →"}
              </button>
            </form>
          </>
        ) : !task ? (
          <p aria-live="polite">
            {error ? "暂时无法打开任务" : "正在加载任务…"}
          </p>
        ) : (
          <>
            <section className="intro">
              <p className="eyebrow">实验记录 · revision {task.revision}</p>
              <h1>{task.title}</h1>
              <p>
                <span className={"badge " + task.status}>
                  {labels[task.status]}
                </span>{" "}
                <span aria-live="polite">{connection}</span>
              </p>
              {!["succeeded", "failed", "cancelled"].includes(task.status) && (
                <button
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    void submit(async () => {
                      await api.cancel(task.task_id);
                      void list();
                    })
                  }
                >
                  取消任务
                </button>
              )}
            </section>
            <div className="nodes">
              {stages.map((s, i) => {
                const node = task.stages.find((n) => n.stage === s);
                return (
                  <details
                    className="card"
                    key={task.task_id + s + node?.status}
                    open={
                      node?.status === "running" ||
                      node?.status === "failed" ||
                      task.status === "succeeded" ||
                      (task.status === "needs_input" &&
                        (review?.current_stage ||
                          task.stages.find((n) => n.status === "running")
                            ?.stage ||
                          "intake") === s)
                    }
                  >
                    <summary>
                      <span className="number">0{i + 1}</span>
                      <strong>{names[s]}</strong>
                      <span className="badge">
                        {labels[node?.status || "pending"]}
                      </span>
                    </summary>
                    <p>{node?.summary || "尚无阶段摘要"}</p>
                    {s === "intake" && (
                      <p className="muted">
                        任务规格与论文页码证据以服务端授权产物为准。
                      </p>
                    )}
                    {s === "coding" && (
                      <p className="muted">
                        步骤：代码生成 → 冒烟检查 → 正式运行；修复次数尚未提供。
                      </p>
                    )}
                    {s === "evaluation" && (
                      <p className="muted">
                        {mockMode
                          ? "演示指标不代表真实实验结果。"
                          : "指标及来源以评估报告为准。"}
                      </p>
                    )}
                    {review?.task_status === "needs_input" &&
                      review.revision === task.revision &&
                      task.status === "needs_input" &&
                      review.gaps
                        .filter((g) => g.status === "open" && g.stage === s)
                        .map((g) => (
                          <GapPanel
                            key={user.user_id + task.task_id + g.gap_id}
                            gap={gapView(
                              g,
                              review.revision,
                              reviewData.evidence,
                            )}
                            draftKey={`gap-draft:${user.user_id}:${task.task_id}:${g.gap_id}`}
                            onResolve={resolveGap}
                            onRefresh={reviewData.refresh}
                            onDownload={(id) => file(id)}
                          />
                        ))}
                    {node?.artifact_refs.map((a) => (
                      <button
                        className="quiet"
                        key={a.artifact_id}
                        onClick={() => void submit(() => file(a.artifact_id))}
                      >
                        下载阶段产物
                      </button>
                    ))}
                  </details>
                );
              })}
            </div>
            {task.status === "needs_input" &&
              (mockMode ||
                reviewData.unsupported ||
                (review?.task_status === "needs_input" &&
                  review.gaps.length === 0)) && (
                <form
                  className="card"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const text = String(
                      new FormData(e.currentTarget).get("material"),
                    );
                    void submit(async () => {
                      const generation = epoch.current;
                      await api.supplement(task.task_id, task.revision, text);
                      const snapshot = await api.task(task.task_id);
                      if (generation === epoch.current) setTask(snapshot);
                    });
                  }}
                >
                  <h2>补充材料</h2>
                  {Object.entries(task.field_errors || {}).map(([k, v]) => (
                    <p key={k}>{v}</p>
                  ))}
                  <label>
                    论文文字与缺项说明
                    <textarea name="material" required />
                  </label>
                  <button disabled={busy}>提交并继续当前任务</button>
                </form>
              )}
            {reviewData.error && (
              <p role="alert">
                {reviewData.error}
                <button
                  className="quiet"
                  onClick={() => void reviewData.refresh().catch(() => {})}
                >
                  刷新待补事项
                </button>
              </p>
            )}
            {!mockMode &&
              task.status === "needs_input" &&
              (!review || review.revision !== task.revision) &&
              !reviewData.unsupported && <p role="status">正在同步待补事项…</p>}
            {review && (
              <ReviewSummary
                review={review}
                events={reviewData.events}
                onDownload={(id) => submit(() => file(id))}
              />
            )}
            <section className="card">
              <h2>结果与产物</h2>
              {!evaluation && (
                <p>
                  {task.status === "needs_input"
                    ? "等待补料，尚无评估指标。"
                    : task.status === "failed"
                      ? "执行失败，尚无可用评估指标。"
                      : "当前阶段尚未提供评估指标。"}
                </p>
              )}
              {task.status === "failed" && (
                <p role="alert">
                  失败阶段：
                  {
                    names[
                      task.stages.find((s) => s.status === "failed")?.stage ||
                        "coding"
                    ]
                  }
                  。已有文件保留如下。
                </p>
              )}
              {evaluation && (
                <>
                  <p>
                    评估器：{evaluation.evaluator_version} ·{" "}
                    {provenanceLabel(evaluation.provenance)}
                  </p>
                  {evaluation.metrics.length ? (
                    <div className="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>指标</th>
                            <th>值</th>
                            <th>单位</th>
                            <th>来源</th>
                          </tr>
                        </thead>
                        <tbody>
                          {evaluation.metrics.map((m, i) => (
                            <tr key={i}>
                              <td>{m.name}</td>
                              <td>{String(m.value)}</td>
                              <td>{m.unit || "—"}</td>
                              <td>{m.source || "未提供"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p>
                      指标缺失：
                      {evaluation.reason_codes?.join("、") || "后端未提供原因"}
                    </p>
                  )}
                </>
              )}
              {!task.artifact_refs.length && <p>尚无可下载产物。</p>}
              {task.artifact_refs.map((a) => (
                <div
                  className="artifact"
                  key={a.artifact_id}
                  data-artifact-id={a.artifact_id}
                >
                  <span>
                    {
                      names[
                        task.stages.find((s) =>
                          s.artifact_refs.some(
                            (ref) => ref.artifact_id === a.artifact_id,
                          ),
                        )?.stage || "evaluation"
                      ]
                    }{" "}
                    · {a.media_type} · {a.size_bytes} 字节
                  </span>
                  <button
                    className="quiet"
                    onClick={() => void submit(() => file(a.artifact_id))}
                  >
                    下载
                  </button>
                  {a.media_type.includes("markdown") && (
                    <button
                      className="quiet"
                      onClick={() =>
                        void submit(() => file(a.artifact_id, true))
                      }
                    >
                      查看报告
                    </button>
                  )}
                </div>
              ))}
              {report && (
                <article className="report">
                  <Markdown skipHtml>{report}</Markdown>
                </article>
              )}
            </section>
            <details className="card">
              <summary>事件与日志摘要（{events.length}）</summary>
              <ol>
                {events.slice(-50).map((e) => (
                  <li key={e.event_id} data-event-id={e.event_id}>
                    <time>{new Date(e.timestamp).toLocaleTimeString()}</time> ·{" "}
                    {names[e.stage]}：{e.message}
                  </li>
                ))}
              </ol>
              <p className="muted">
                仅展示最近 50 条；完整日志从授权产物下载。
              </p>
            </details>
          </>
        )}
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
