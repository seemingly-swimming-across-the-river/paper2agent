import json
import os
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("P2A_OPENHANDS_TEST") != "1", reason="optional OpenHands dependency"
)


def test_sdk_construction_without_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    monkeypatch.setenv("OPENHANDS_SUPPRESS_BANNER", "1")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    from backend.coding.openhands_adapter import OpenHandsCodingAgent

    result = OpenHandsCodingAgent().modify(tmp_path / "isolated")
    record = json.loads(result.audit.read_text())
    assert record["status"] == "sdk_constructed_no_provider_call"
    assert record["model_calls"] == 0
    assert result.patch.read_text() == ""
    with pytest.raises(FileExistsError):
        OpenHandsCodingAgent().modify(tmp_path / "isolated")


def test_single_file_tool_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from backend.coding.openhands_adapter import EditExecutor, EditAction

    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("outside")
    target = root / "example.py"
    target.symlink_to(outside)
    with pytest.raises(ValueError):
        EditExecutor(root)(EditAction(operation="replace", content="bad"))
    assert outside.read_text() == "outside"
    target.unlink()
    target.write_text("old")
    result = EditExecutor(root)(EditAction(operation="replace", content="new"))
    assert result.result == "new" and target.read_text() == "new"
