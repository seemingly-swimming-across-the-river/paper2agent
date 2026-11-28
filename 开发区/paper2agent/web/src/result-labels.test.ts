import { expect, test } from "vitest";
import { provenanceLabel } from "./result-labels";
test("result provenance never infers formal reproduction from execution success or unknown metadata", () => {
  expect(provenanceLabel("demo")).toBe("演示评估");
  expect(provenanceLabel("diagnostic")).toContain("不作为正式复现结论");
  expect(provenanceLabel("formal_reproduction")).toContain("科学结论见报告");
  for (const value of [undefined, "succeeded", "unrecognized"])
    expect(provenanceLabel(value)).toBe("产物来源待确认");
});
