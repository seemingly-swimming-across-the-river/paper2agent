export function evidenceSummary(value: unknown): string | undefined {
  if (!value || typeof value !== "object") return;
  const data = value as Record<string, unknown>,
    lines: string[] = [];
  if (typeof data.paper_description === "string")
    lines.push(`论文描述：${data.paper_description}`);
  if (
    typeof data.observed_first_timestamp === "string" &&
    typeof data.observed_last_timestamp === "string"
  )
    lines.push(
      `当前数据日期：${data.observed_first_timestamp} 至 ${data.observed_last_timestamp}`,
    );
  if (data.identity_equivalence === "not established")
    lines.push("数据等价性尚未确认。");
  if (data.model_response === "simulated")
    lines.push("建议来源：模拟驱动响应。");
  return lines.length ? lines.join("\n") : undefined;
}
