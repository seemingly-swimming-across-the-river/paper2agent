export function provenanceLabel(provenance?: string) {
  switch (provenance) {
    case "demo":
      return "演示评估";
    case "diagnostic":
      return "诊断评估（不作为正式复现结论）";
    case "formal_reproduction":
      return "正式复现评估（科学结论见报告）";
    default:
      return "产物来源待确认";
  }
}
