"""D04 implements this port; demo workflow does not claim real execution."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class JobSpec:
    task_id: str
    revision: int
    trial_id: str
    phase: str
    command: tuple[str, ...]
    max_seconds: int

    @property
    def key(self) -> str:
        return f"{self.task_id}/{self.revision}/{self.trial_id}/{self.phase}"


class JobRunner(Protocol):
    def submit(self, spec: JobSpec) -> str: ...
    def lookup(self, key: str) -> str | None: ...
    def status(self, job_id: str) -> dict: ...
    def cancel(self, job_id: str) -> None: ...
    def collect(self, job_id: str) -> list[dict]: ...
