import type { Artifact, Stage, Status } from "../types";
export type Purpose = "demo" | "diagnostic" | "formal_reproduction";
export type Gap = {
  gap_id: string;
  revision: number;
  stage: Stage;
  question: string;
  evidence_refs: Artifact[];
  impact: string;
  options: string[];
  status: "open" | "resolved";
  source: "deterministic_check" | "mock_driver";
};
export type DecisionInput = {
  revision: number;
  gap_id: string;
  choice: "use_alternative" | "replace_data";
  artifact_refs: Artifact[];
  note: string;
};
export type DecisionReceipt = {
  schema_version: "1.1.0";
  task_id: string;
  decision_id: string;
  revision: number;
  status: Status;
  resume_from: Stage;
};
export type ReviewState = {
  schema_version: "1.1.0";
  task_id: string;
  revision: number;
  task_status: Status;
  current_stage: Stage;
  purpose: Purpose;
  artifact_provenance: "demo";
  scientific_conclusion: "unavailable";
  formal_training_allowed: false;
  locked_revision: number | null;
  resume_from: Stage;
  spec_versions: { revision: number; spec_ref: Artifact; valid: boolean }[];
  gaps: Gap[];
  decisions: {
    decision_id: string;
    gap_id: string;
    from_revision: number;
    to_revision: number;
    choice: string;
    actor_user_id: string;
    source: "authenticated_user";
    timestamp: string;
    artifact_refs: Artifact[];
    note: string;
    validation_scope: string;
  }[];
  failures: {
    failure_id: string;
    first_failed_step: string;
    category:
      | "input"
      | "environment"
      | "tool"
      | "driver_model"
      | "implementation"
      | "evaluation"
      | "undetermined";
    code: string;
    evidence_refs: Artifact[];
    action: string;
    recheck: string;
    cost: number;
    cost_unit: "USD";
    timestamp: string;
    summary: string;
  }[];
  invalidated_artifact_refs: Artifact[];
};
export type ReviewEvent = {
  schema_version: "1.1.0";
  event_id: number;
  task_id: string;
  revision: number;
  kind: "gap_opened" | "decision_accepted" | "spec_locked" | "failure_recorded";
  timestamp: string;
  summary: string;
};
