import { test, expect } from "vitest";
import { gapView, purposeLabel } from "./adapter";
import type { ReviewState } from "./review-types";
import fixture from "../../examples/traffic-review-v1.1.0.json";

test("D01 v1.1 fixture maps questions, authorized evidence and explicit alternative impact", () => {
  const state = fixture.purposes.formal_reproduction.waiting as ReviewState;
  const view = gapView(state.gaps[0], state.revision);
  expect(view.evidence[0].artifact).toEqual(state.gaps[0].evidence_refs[0]);
  expect(view.question).toEqual(state.gaps[0].question);
  expect(view.options.map((o) => o.id)).toEqual([
    "replace_data",
    "use_alternative",
  ]);
  expect(view.options[1].requiresAcknowledgement).toBe(true);
  expect(view.options[1].impact).toContain("不能作为原论文的正式复现结论");
  expect(purposeLabel(state)).toContain("尚未准入");
  expect(state.artifact_provenance).toBe("demo");
});
test("resolved diagnostic purpose never promotes demo provenance or scientific conclusion", () => {
  const state = fixture.resumed as ReviewState;
  expect(purposeLabel(state)).toBe("诊断 / 替代实验");
  expect(state.artifact_provenance).toBe("demo");
  expect(state.scientific_conclusion).toBe("unavailable");
  expect(state.formal_training_allowed).toBe(false);
  expect(state.decisions[0].to_revision).toBe(2);
});

import { evidenceSummary } from "./evidence";
test("evidence preview uses only relevant audit facts and does not dump unrelated fields", () => {
  const summary = evidenceSummary({
    paper_description: "2015–2016",
    observed_first_timestamp: "2016-07-01",
    observed_last_timestamp: "2018-07-02",
    identity_equivalence: "not established",
    model_response: "simulated",
    unrelated: "not-for-display",
  });
  expect(summary).toContain("数据等价性尚未确认");
  expect(summary).toContain("模拟驱动");
  expect(summary).not.toContain("not-for-display");
  expect(evidenceSummary({ unrelated: "anything" })).toBeUndefined();
});
