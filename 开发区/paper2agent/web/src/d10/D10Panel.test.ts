import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { D10Panel, type D10PanelProps, type D10Status } from "./D10Panel";

const base: D10PanelProps = { run_id: "run-1", status: "waiting_response", request_id: "req-1", revision: 1, round: 1, driver_source: "codex_dialogue_simulation", model_calls: 0, api_cost: 0, feedback: null };
const render = (props: D10PanelProps) => renderToStaticMarkup(createElement(D10Panel, props));
test("shows waiting, source and known zero usage without inventing feedback", () => {
  const html = render(base);
  expect(html).toContain("等待驱动响应"); expect(html).toContain("Codex 对话模拟");
  expect(html).toContain("模型 API 费用</dt><dd>0</dd>"); expect(html).toContain("尚无实际作业反馈");
});
test("unknown API usage is not reported as zero", () => {
  const html = render({ ...base, model_calls: null, api_cost: null });
  expect(html.match(/尚未提供/g)).toHaveLength(2);
});
test("failed job is recoverable and shows only supplied execution feedback", () => {
  const html = render({ ...base, status: "failed_awaiting_repair", feedback: { status: "failed", exit_code: 1, stdout: "", stderr: "NameError: missing_total", round: 1 } });
  expect(html).toContain("本次运行尚未结束"); expect(html).toContain("NameError: missing_total");
  expect(html).not.toContain("复验通过"); expect(html).not.toContain("修复成功");
});
test("shows synthetic fixture recheck only when supplied", () => {
  const html = render({ ...base, status: "completed", independent_fixture_check: { version: "1.2", kind: "synthetic", passed: true } });
  expect(html).toContain("合成夹具复验：通过");
  expect(html).not.toContain("论文复现成功");
});
test("all statuses and unrecognized runtime status render safely", () => {
  const values: [D10Status, string][] = [["waiting_response", "等待驱动响应"], ["running", "实际执行中"], ["failed_awaiting_repair", "作业失败，等待修复"], ["completed", "运行结束"], ["blocked", "运行受阻"], ["cancelled", "运行已取消"]];
  for (const [status, label] of values) expect(render({ ...base, status })).toContain(label);
  expect(render({ ...base, status: "unknown" as D10Status })).toContain("未知状态");
});
