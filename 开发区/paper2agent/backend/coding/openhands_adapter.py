"""Small, opt-in real SDK example with only a single-file tool, no shell tool.

This is not a general sandbox/runner. The tool exposes no caller-controlled paths.
The real execution command must run in a newly-created workspace.
"""

import difflib
import json
import os
from pathlib import Path
from typing import Literal
from pydantic import Field, SecretStr
from openhands.sdk import (
    LLM,
    Action,
    Agent,
    AgentContext,
    Observation,
    TextContent,
    ToolDefinition,
)
from openhands.sdk.conversation.impl.local_conversation import LocalConversation
from openhands.sdk.tool import Tool, ToolExecutor, register_tool
from backend.coding.port import CodingResult


class EditAction(Action):
    operation: Literal["read", "replace"]
    content: str = Field(default="", max_length=4096)


class EditObservation(Observation):
    result: str

    @property
    def to_llm_content(self):
        return [TextContent(text=self.result)]


class EditExecutor(ToolExecutor[EditAction, EditObservation]):
    def __init__(self, root):
        self.root = Path(root).resolve()

    def __call__(self, action, conversation=None):
        target = self.root / "example.py"
        if target.is_symlink() or target.resolve().parent != self.root:
            raise ValueError("Unsafe target")
        if action.operation == "replace":
            target.write_text(action.content)
        return EditObservation(result=target.read_text())


class ExampleEditTool(ToolDefinition[EditAction, EditObservation]):
    @classmethod
    def create(cls, conv_state):
        return [
            cls(
                description="Read or replace only example.py in the isolated example workspace.",
                action_type=EditAction,
                observation_type=EditObservation,
                executor=EditExecutor(conv_state.workspace.working_dir),
            )
        ]


register_tool("p2a_example_edit", ExampleEditTool)


class OpenHandsCodingAgent:
    def modify(self, workspace: Path, *, dry_run=True):
        # Exclusive directory creation prevents an accidental repeated paid call.
        workspace = workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=False)
        initial = "def add(a, b):\n    return a - b\n"
        target = workspace / "example.py"
        target.write_text(initial)
        audit = workspace / "audit.json"
        patch = workspace / "change.patch"
        record = {
            "sdk_version": "1.64.1",
            "mode": "dry_run" if dry_run else "real",
            "model_calls": 0,
            "status": "prepared",
            "workspace": str(workspace),
        }
        audit.write_text(json.dumps(record, indent=2))
        key = os.getenv("LLM_API_KEY")
        model = os.getenv("LLM_MODEL")
        if not dry_run and (not key or not model):
            record["status"] = "blocked_missing_credentials_or_model"
            audit.write_text(json.dumps(record, indent=2))
            raise RuntimeError("Set LLM_API_KEY and LLM_MODEL; no request sent")
        llm = LLM(
            model=model or "openai/gpt-4o-mini",
            api_key=SecretStr(key or "dry-run-no-key"),
            base_url=os.getenv("LLM_BASE_URL"),
            num_retries=0,
        )
        agent = Agent(
            llm=llm,
            agent_context=AgentContext(
                load_user_skills=False, load_public_skills=False
            ),
            tools=[Tool(name="p2a_example_edit")],
        )
        events = []
        conversation = LocalConversation(
            profile_store_dir=workspace / "profiles",
            agent=agent,
            workspace=str(workspace),
            persistence_dir=str(workspace / "conversation"),
            max_iteration_per_run=5,
            max_budget_per_run=0.1,
            callbacks=[lambda event: events.append(type(event).__name__)],
            visualizer=None,
        )
        try:
            if not dry_run:
                record["model_calls"] = "attempted_unknown_count"
                record["status"] = "running"
                audit.write_text(json.dumps(record, indent=2))
                conversation.send_message(
                    "Use the example edit tool to fix add(a,b) so it returns their sum. Change only example.py. Do not use any other tools."
                )
                conversation.run()
                record["status"] = "completed"
                record["cost"] = llm.metrics.accumulated_cost
            else:
                record["status"] = "sdk_constructed_no_provider_call"
        except BaseException as exc:
            record["status"] = "failed_or_interrupted"
            record["error_type"] = type(exc).__name__
            raise
        finally:
            patch.write_text(
                "".join(
                    difflib.unified_diff(
                        initial.splitlines(True),
                        target.read_text().splitlines(True),
                        fromfile="a/example.py",
                        tofile="b/example.py",
                    )
                )
            )
            record["events"] = events
            audit.write_text(json.dumps(record, indent=2))
            conversation.close()
        return CodingResult(workspace, patch, audit, not dry_run)
