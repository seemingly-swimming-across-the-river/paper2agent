import json
import copy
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
    # Verify the complete 1.1 contract after removing only explicitly added
    # 1.2 endpoints and schemas; the published historical snapshot stays intact.
    legacy_view = copy.deepcopy(app.openapi())
    legacy_view["info"]["version"] = "1.1.0"
    for path in ("/api/v1/d10/runs", "/api/v1/d10/runs/{run_id}"):
        del legacy_view["paths"][path]
    for schema in ("D10Create", "D10Feedback", "D10FixtureCheck", "D10State"):
        del legacy_view["components"]["schemas"][schema]
    assert json.loads((ROOT / "openapi-v1.1.0.json").read_text()) == legacy_view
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


def test_review_contracts():
    from backend.contracts.review import ReviewState, DecisionReceipt, ReviewEvents

    fixtures = json.loads((ROOT / "traffic-review-fixtures-v1.1.0.json").read_text())
    schemas = json.loads((ROOT / "schemas-v1.1.0.json").read_text())
    for item in fixtures["purposes"].values():
        ReviewState.model_validate(item["waiting"])
        jsonschema.validate(item["waiting"], schemas["ReviewState"])
    ReviewState.model_validate(fixtures["resumed"])
    DecisionReceipt.model_validate(fixtures["decision_receipt"])
    ReviewEvents.model_validate(fixtures["events"])
    assert fixtures["resumed"]["purpose"] == "diagnostic"
    assert fixtures["resumed"]["artifact_provenance"] == "demo"
    assert not fixtures["resumed"]["formal_training_allowed"]


def test_v12_openapi_snapshot(tmp_path):
    app = create_app(Settings(database=str(tmp_path / "db.sqlite"), dispatch=False))
    assert json.loads((ROOT / "openapi-v1.2.0.json").read_text()) == app.openapi()
