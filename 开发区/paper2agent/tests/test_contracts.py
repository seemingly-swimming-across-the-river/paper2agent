import json
from pathlib import Path
import jsonschema
from backend.api.app import create_app
from backend.config import Settings
from backend.contracts.models import (
    TaskView,
    TaskList,
    StageEvent,
    Identity,
    ExperimentSpec,
    RunManifest,
    EvaluationResult,
    ExperimentReport,
)

ROOT = Path(__file__).resolve().parents[1] / "contracts"


def test_frozen_contracts(tmp_path):
    app = create_app(Settings(database=str(tmp_path / "db.sqlite"), dispatch=False))
    assert json.loads((ROOT / "openapi-v1.0.0.json").read_text()) == app.openapi()
    fixture = json.loads((ROOT / "fixtures-v1.0.0.json").read_text())
    schemas = json.loads((ROOT / "schemas-v1.0.0.json").read_text())
    for name in ("running", "needs_input", "success", "failure"):
        TaskView.model_validate(fixture[name])
        jsonschema.validate(fixture[name], schemas["TaskView"])
    assert (
        len(fixture["lists"]["A"]["items"]) == 2
        and len(fixture["lists"]["B"]["items"]) == 1
    )
    for value in fixture["lists"].values():
        TaskList.model_validate(value)
    for value in fixture["identities"].values():
        Identity.model_validate(value)
    for value in fixture["reconnect_after_4"]:
        StageEvent.model_validate(value)
    for value in fixture["artifact_bodies"].values():
        if not isinstance(value, dict):
            continue
        cls = (
            ExperimentSpec
            if "input_revision" in value
            else RunManifest
            if "spec_ref" in value
            else EvaluationResult
            if "checks" in value
            else ExperimentReport
        )
        cls.model_validate(value)
        jsonschema.validate(value, schemas[cls.__name__])
