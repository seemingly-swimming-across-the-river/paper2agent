from enum import StrEnum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskStatus(StrEnum):
    queued = "queued"
    running = "running"
    needs_input = "needs_input"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class StageStatus(StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    skipped = "skipped"


class Stage(StrEnum):
    intake = "intake"
    coding = "coding"
    evaluation = "evaluation"


class Envelope(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    task_id: str
    revision: int = Field(ge=1)


class ArtifactRef(Model):
    artifact_id: str
    uri: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(ge=0)
    media_type: str


class Dataset(Model):
    ref: str
    version: str
    schema_: dict[str, Any] = Field(default_factory=dict, alias="schema")


class Budget(Model):
    max_seconds: int = Field(default=300, ge=1, le=3600)
    max_attempts: int = Field(default=1, ge=1, le=3)


class TaskInput(Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    title: str = Field(min_length=1, max_length=200)
    paper_ref: ArtifactRef | None = None
    paper_text: str | None = Field(default=None, max_length=100000)
    experiment_request: str = Field(min_length=1, max_length=10000)
    code_refs: list[ArtifactRef] = Field(default_factory=list)
    datasets: list[Dataset] = Field(default_factory=list)
    evaluation_request: str | None = None
    budget_profile: Budget = Field(default_factory=Budget)
    review_scenario: Literal["none", "traffic_date_conflict"] = "none"
    requested_purpose: Literal["demo", "diagnostic", "formal_reproduction"] = "demo"
    fault_scenario: Literal["none", "tool_timeout", "environment_missing"] = "none"
    demo_scenario: Literal["success", "coding_failure", "budget_exhausted"] = "success"


class InputPatch(Model):
    revision: int = Field(ge=1)
    paper_text: str | None = Field(default=None, min_length=1, max_length=100000)
    evaluation_request: str | None = None


class ExperimentSpec(Envelope):
    input_revision: int
    methods: list[str]
    baselines: list[str]
    claims: list[dict[str, Any]]
    data: list[Dataset]
    parameters: dict[str, Any]
    metrics: list[dict[str, Any]]
    entrypoints: dict[str, str]
    acceptance: list[str]
    unresolved: list[str]
    budget: Budget
    provenance: Literal["demo"] = "demo"


class RunManifest(Envelope):
    trial_id: str
    spec_ref: ArtifactRef
    code_ref: ArtifactRef
    configuration: dict[str, Any]
    dependency_lock: str
    commands: list[str]
    seeds: list[int]
    data_versions: list[str]
    attempts: int
    exit_status: int
    elapsed_seconds: float
    resources: dict[str, Any]
    artifact_refs: list[ArtifactRef]
    provenance: Literal["demo"] = "demo"


class EvaluationResult(Envelope):
    trial_id: str
    manifest_ref: ArtifactRef
    evaluator_version: str
    checks: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    benchmark_scores: list[dict[str, Any]] = Field(default_factory=list)
    reason_codes: list[str]
    provenance: Literal["demo"] = "demo"


class ExperimentReport(Envelope):
    evaluation_ref: ArtifactRef
    markdown_ref: ArtifactRef
    evidence_index: list[dict[str, Any]]
    downloads: list[ArtifactRef]
    provenance: Literal["demo"] = "demo"


class StageEvent(Envelope):
    event_id: int
    stage: Stage
    status: StageStatus
    timestamp: str
    attempt_id: str | None = None
    message: str
    error_code: str | None = None
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)


class StageView(Model):
    stage: Stage
    status: StageStatus = StageStatus.pending
    summary: str = ""
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)


class TaskView(Envelope):
    title: str
    status: TaskStatus
    stages: list[StageView]
    field_errors: dict[str, str] = Field(default_factory=dict)
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)


class Created(Model):
    task_id: str
    revision: int
    status: TaskStatus


class TaskItem(Model):
    task_id: str
    title: str
    status: TaskStatus
    updated_at: str


class TaskList(Model):
    items: list[TaskItem]
    next_cursor: str | None


class Credentials(Model):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize(cls, value):
        value = value.strip().lower()
        if value.count("@") != 1 or not all(value.split("@")):
            raise ValueError("Invalid email")
        return value


class Identity(Model):
    user_id: str
    account_id: str
    email: str


class Error(Model):
    code: str
    message: str
    field_errors: dict[str, str] = Field(default_factory=dict)
    request_id: str
