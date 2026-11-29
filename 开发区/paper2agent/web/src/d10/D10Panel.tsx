import type { ReactNode } from "react";

export type D10Status = "waiting_response" | "running" | "failed_awaiting_repair" | "completed" | "blocked" | "cancelled";
export type D10Feedback = { status: string; exit_code: number | null; stdout: string; stderr: string; round: number };
export type D10PanelProps = {
  run_id: string; status: D10Status; request_id: string | null; revision: number; round: number;
  driver_source: string; model_calls: number | null; api_cost: number | null;
  feedback?: D10Feedback | null;
  independent_fixture_check?: { passed: boolean; version?: string; kind?: string; job_status?: string; exit_code?: number | null } | null;
  error_type?: string;
};
const states: Record<D10Status, { label: string; next: string }> = {
  waiting_response: { label: "等待驱动响应", next: "等待测试对话处理当前请求。" },
  running: { label: "实际执行中", next: "等待执行器返回作业结果。" },
  failed_awaiting_repair: { label: "作业失败，等待修复", next: "等待测试对话依据执行反馈提出修复；本次运行尚未结束。" },
  completed: { label: "运行结束", next: "执行与复验结论以实际反馈为准。" },
  blocked: { label: "运行受阻", next: "等待处理阻塞；原因以实际反馈为准。" },
  cancelled: { label: "运行已取消", next: "本次运行已停止。" },
};
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}
/** Shows only server-provided facts; missing values remain unknown. */
export function D10Panel(props: D10PanelProps) {
  const current = states[props.status] || { label: "未知状态", next: "请检查服务端记录。" };
  const feedback = props.feedback;
  return (
    <section className="card" aria-label="对话驱动运行状态">
      <h2>对话驱动运行状态</h2>
      <p role="status"><strong>{current.label}</strong> · {current.next}</p>
      <dl className="review-facts">
        <Fact label="运行 ID">{props.run_id}</Fact>
        <Fact label="请求 ID">{props.request_id ?? "尚未提供"}</Fact>
        <Fact label="规格版本">revision {props.revision}</Fact>
        <Fact label="对话轮次">{props.round}</Fact>
        <Fact label="驱动来源">{props.driver_source === "codex_dialogue_simulation" ? "Codex 对话模拟" : props.driver_source}</Fact>
        <Fact label="模型 API 调用次数">{props.model_calls == null ? "尚未提供" : props.model_calls}</Fact>
        <Fact label="模型 API 费用">{props.api_cost == null ? "尚未提供" : props.api_cost}</Fact>
      </dl>
      {feedback ? <article aria-label="实际作业反馈">
        <h3>实际作业反馈 · 第 {feedback.round} 轮</h3>
        <p>执行器状态：{feedback.status} · 退出码：{feedback.exit_code == null ? "尚未提供" : feedback.exit_code}</p>
        <details><summary>标准输出</summary><pre>{feedback.stdout || "（空）"}</pre></details>
        <details><summary>错误输出</summary><pre>{feedback.stderr || "（空）"}</pre></details>
      </article> : <p>尚无实际作业反馈。</p>}
      {props.error_type && <p>服务端记录的阻塞类型：{props.error_type}</p>}
      {props.independent_fixture_check && <p>合成夹具复验：{props.independent_fixture_check.passed === true ? "通过" : props.independent_fixture_check.passed === false ? "未通过" : "结果尚未提供"}。该结果不代表论文或生产评估。</p>}
    </section>
  );
}
