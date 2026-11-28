from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CodingResult:
    workspace: Path
    patch: Path
    audit: Path
    real_model_call: bool


class CodingAgent(Protocol):
    def modify(self, workspace: Path, *, dry_run: bool = True) -> CodingResult: ...
