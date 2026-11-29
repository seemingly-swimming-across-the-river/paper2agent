from typing import Literal
from pydantic import Field
from backend.contracts.models import Model, ArtifactRef, Stage, TaskStatus

Purpose = Literal["demo", "diagnostic", "formal_reproduction"]
Category = Literal[
    "input",
    "environment",
    "tool",
    "driver_model",
    "implementation",
    "evaluation",
    "undetermined",
]


class Gap(Model):
    gap_id: str
    revision: int
    stage: Stage = Stage.intake
    question: str
    evidence_refs: list[ArtifactRef]
    impact: str
    options: list[str]
    status: Literal["open", "resolved"] = "open"
    source: Literal["deterministic_check", "mock_driver"] = "mock_driver"


class DecisionInput(Model):
    revision: int = Field(ge=1)
    gap_id: str
    choice: Literal["use_alternative", "replace_data"]
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    note: str = Field(default="", max_length=2000)


class Decision(Model):
    decision_id: str
    gap_id: str
    from_revision: int
    to_revision: int
    choice: str
    actor_user_id: str
    source: Literal["authenticated_user"] = "authenticated_user"
    timestamp: str
    artifact_refs: list[ArtifactRef]
    note: str
    validation_scope: str


class FailureRecord(Model):
    failure_id: str
    first_failed_step: str
    category: Category
    code: str
    evidence_refs: list[ArtifactRef] = Field(default_factory=list)
    action: str
    recheck: str
    cost: float = 0
    cost_unit: Literal["USD"] = "USD"
    timestamp: str
    summary: str


class SpecVersion(Model):
    revision: int
    spec_ref: ArtifactRef
    valid: bool = True


class ReviewState(Model):
    schema_version: Literal["1.1.0"] = "1.1.0"
    task_id: str
    revision: int
    task_status: TaskStatus
    current_stage: Stage = Stage.intake
    purpose: Purpose = "demo"
    artifact_provenance: Literal["demo"] = "demo"
    scientific_conclusion: Literal["unavailable"] = "unavailable"
    formal_training_allowed: Literal[False] = False
    locked_revision: int | None = None
    resume_from: Stage = Stage.intake
    spec_versions: list[SpecVersion] = Field(default_factory=list)
    gaps: list[Gap] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    failures: list[FailureRecord] = Field(default_factory=list)
    invalidated_artifact_refs: list[ArtifactRef] = Field(default_factory=list)


class DecisionReceipt(Model):
    schema_version: Literal["1.1.0"] = "1.1.0"
    task_id: str
    decision_id: str
    revision: int
    status: TaskStatus
    resume_from: Stage


class ReviewEvent(Model):
    schema_version: Literal["1.1.0"] = "1.1.0"
    event_id: int
    task_id: str
    revision: int
    kind: Literal["gap_opened", "decision_accepted", "spec_locked", "failure_recorded"]
    timestamp: str
    summary: str


class ReviewEvents(Model):
    items: list[ReviewEvent]
    next_cursor: int
