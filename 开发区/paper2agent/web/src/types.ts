export type User = { user_id: string; account_id: string; email: string };
export type Status =
  | "queued"
  | "running"
  | "needs_input"
  | "succeeded"
  | "failed"
  | "cancelled";
export const stages = ["intake", "coding", "evaluation"] as const;
export type Stage = (typeof stages)[number];
export type Artifact = {
  artifact_id: string;
  uri: string;
  sha256: string;
  size_bytes: number;
  media_type: string;
};
export type Input = {
  title: string;
  paper_text?: string;
  paper_ref?: Artifact;
  experiment_request: string;
  datasets: { ref: string; version: string; schema: string }[];
  code_refs: Artifact[];
  evaluation_request: string;
  budget_profile: Record<string, unknown>;
};
export type Event = {
  event_id: string;
  task_id: string;
  stage: Stage;
  status: string;
  timestamp: string;
  message: string;
  revision: number;
  schema_version: string;
};
export type Task = {
  task_id: string;
  title: string;
  status: Status;
  revision: number;
  updated_at: string;
  stages: {
    stage: Stage;
    status: string;
    summary: string;
    artifact_refs: Artifact[];
  }[];
  artifact_refs: Artifact[];
  field_errors?: Record<string, string>;
};
export type Page = { items: Task[]; next_cursor: string | null };
