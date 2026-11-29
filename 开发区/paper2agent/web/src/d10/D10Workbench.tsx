import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api";
import { D10Panel } from "./D10Panel";
import { createD10Run, creationKey, getOrCreateCreationKey, recordCreatedRun, storageKey, watchD10Run, type D10Run } from "./client";

/** This component must be keyed by the authenticated user id. */
export function D10Workbench({ userId }: { userId: string }) {
  const [runId, setRunId] = useState(() => sessionStorage.getItem(storageKey(userId)) || "");
  const [run, setRun] = useState<D10Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(() => !!sessionStorage.getItem(creationKey(userId)));
  const mounted = useRef(false);
  const creating = useRef<AbortController | null>(null);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; creating.current?.abort(); }; }, []);
  useEffect(() => {
    setRun(null);
    if (!runId) return;
    return watchD10Run(runId, {
      snapshot: (value) => { setRun(value); setError(""); },
      inaccessible: () => { sessionStorage.removeItem(storageKey(userId)); setRunId(""); setRun(null); setError("该运行不存在或当前账号无权访问。"); },
      transient: () => setError("连接中断，正在重试获取运行状态。"),
      expired: () => { setRun(null); setError("会话已过期，请重新登录。"); },
    });
  }, [runId, userId]);
  const create = async () => {
    if (creating.current || runId) return;
    const controller = new AbortController();
    creating.current = controller;
    setBusy(true); setError("");
    let keySaved = false;
    try {
      const key = getOrCreateCreationKey(sessionStorage, userId);
      keySaved = true;
      setPending(true);
      const value = await createD10Run(key, controller.signal);
      if (!mounted.current || controller.signal.aborted) return;
      if (typeof value.run_id !== "string" || !value.run_id) throw new Error("invalid run ID");
      recordCreatedRun(sessionStorage, userId, value.run_id);
      setPending(false);
      setRunId(value.run_id); setRun(value);
    } catch (error) {
      if (!mounted.current || controller.signal.aborted) return;
      setError(!keySaved ? "无法保存请求编号，未发送创建请求；请检查浏览器会话存储。" : error instanceof ApiError && error.status === 401 ? "会话已过期，请重新登录；重新登录后可沿用原请求重试。" : "创建结果尚未确认。请检查连接；重试将沿用同一请求编号，避免重复创建。");
    } finally {
      if (creating.current === controller) creating.current = null;
      if (mounted.current) setBusy(false);
    }
  };
  return <section aria-label="D10 对话驱动原型">
    <div className="card">
      <h2>D10 对话驱动原型</h2>
      <p>固定合成 CPU 小任务；由 Codex 对话参与，原型不调用付费模型。执行结果和合成用例检查不代表论文复现。</p>
      <button disabled={busy || !!runId} onClick={() => void create()}>{busy ? "正在创建…" : pending ? "重试创建原运行" : "创建对话驱动运行"}</button>
      {pending && !busy && !runId && <p>上次创建结果尚未确认；重试会复用原请求编号。</p>}
      {run && ["completed", "blocked", "cancelled"].includes(run.status) && <button className="quiet" onClick={() => { sessionStorage.removeItem(storageKey(userId)); setRunId(""); setRun(null); }}>准备创建另一运行</button>}
      {error && <p role="alert">{error}</p>}
      {runId && !run && !error && <p role="status">正在同步运行状态…</p>}
    </div>
    {run && run.run_id === runId && <D10Panel {...run} />}
  </section>;
}
