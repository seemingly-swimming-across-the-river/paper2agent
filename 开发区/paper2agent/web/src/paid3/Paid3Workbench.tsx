import { useEffect, useState } from "react";
import { request } from "../api";

type Stage = { stage: "intake" | "coding" | "evaluation"; status: string };
type Run = { run_id: string; status: string; driver_source: "deepseek_paid_api"; model_calls: number; attempted_model_calls: number; actual_cost_yuan: null; stages: Stage[] };
type Current = { available: boolean; state: Run | null };
const labels = { intake: "论文理解", coding: "代码与执行", evaluation: "评估与报告" };
const states: Record<string, string> = { pending: "待执行", running: "执行中", succeeded: "完成", failed: "失败", blocked: "受阻", queued: "已排队", completed: "完成" };

/** This separately identifies the locally authorized paid test from the mock demo. */
export function Paid3Workbench() {
  const [current, setCurrent] = useState<Current | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const value = await request<Current>("/paid3/current");
        if (!active) return;
        setCurrent(value); setError("");
        if (value.state && ["queued", "running"].includes(value.state.status)) timer = setTimeout(poll, 1200);
      } catch {
        if (active) setCurrent(null); // A disabled grant is intentionally not displayed.
      }
    };
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [busy]);
  const start = async () => {
    if (busy || !current?.available || current.state) return;
    setBusy(true); setError("");
    try {
      const state = await request<Run>("/paid3/current", { method: "POST", body: "{}" });
      setCurrent({ available: false, state });
    } catch {
      setError("启动结果未确认，请核对运行与账本；不要更换授权或重复启动。");
      setCurrent({ available: false, state: null });
    } finally { setBusy(false); }
  };
  if (!current) return null;
  return <section className="card" aria-label="DeepSeek 三节点合成测试">
    <h2>DeepSeek 三节点合成测试</h2>
    <p>本次只使用固定合成材料，模型 API 调用会产生费用；结果不代表论文复现。该授权仅允许一个运行。</p>
    {current.available && <button disabled={busy} onClick={() => void start()}>{busy ? "正在启动…" : "启动一次付费合成测试"}</button>}
    {!current.available && !current.state && <p>授权已使用或状态不明确，请人工核对账本。</p>}
    {error && <p role="alert">{error}</p>}
    {current.state && <>
      <p>运行 {current.state.run_id}：{states[current.state.status] || "状态未知"}；来源：DeepSeek 付费 API。</p>
      <p>成功调用 {current.state.model_calls} 次；已尝试 {current.state.attempted_model_calls} 次。实际费用待服务商账单核实。</p>
      <ol>{current.state.stages.map(stage => <li key={stage.stage}>{labels[stage.stage]}：{states[stage.status] || "状态未知"}</li>)}</ol>
    </>}
  </section>;
}
