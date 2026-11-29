import type { Gap, ReviewState } from "./review-types";
import type { GapView } from "./GapPanel";
const options: Record<string, GapView["options"][number]> = {
  replace_data: {
    id: "replace_data",
    label: "补传可核验材料",
    description: "上传一份演示 CSV，供服务端校验。",
    impact:
      "本次仅校验演示样例内容，不确认完整版 Traffic 的身份或正式训练资格。CSV 需 date 首列、至少一个数值列、至少两行严格递增的 2015–2016 日期，数值均有限。",
    requiresMaterial: true,
    requiresAcknowledgement: false,
  },
  use_alternative: {
    id: "use_alternative",
    label: "将当前数据用于替代实验",
    description: "确认只用于替代或诊断用途，不认定与论文数据等价。",
    impact:
      "任务用途将变为诊断；后续产物仍是演示，不能作为原论文的正式复现结论，也不获得正式训练资格。",
    requiresMaterial: false,
    requiresAcknowledgement: true,
  },
};
export function gapView(
  gap: Gap,
  revision: number,
  summaries: Record<string, string> = {},
): GapView {
  return {
    id: gap.gap_id,
    revision,
    stage: gap.stage,
    question: gap.question,
    impact: gap.impact,
    evidence: gap.evidence_refs.map((artifact, i) => ({
      label: `依据文件 ${i + 1}`,
      detail: summaries[artifact.artifact_id] || "可下载原始证据核验。",
      artifact,
    })),
    options: gap.options.flatMap((id) => (options[id] ? [options[id]] : [])),
  };
}
export function purposeLabel(review: ReviewState) {
  return review.purpose === "formal_reproduction"
    ? "请求正式复现（尚未准入）"
    : review.purpose === "diagnostic"
      ? "诊断 / 替代实验"
      : "演示实验";
}
