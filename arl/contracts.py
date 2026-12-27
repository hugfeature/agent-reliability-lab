"""Shared contracts; domain adapters never decide release readiness."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class Gate(str, Enum):
    PASS = "PASS"
    DEGRADED = "DEGRADED"
    RETRYABLE = "RETRYABLE"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    BLOCKED = "BLOCKED"


class InputError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    name: str = "direct"
    max_steps: int = 12
    max_seconds: float = 30.0
    max_retries: int = 1
    version: str = "0.1"

    def __post_init__(self):
        import math
        if self.name not in {"direct", "strict"}:
            raise ValueError("policy must be direct or strict")
        if self.max_steps < 1 or self.max_retries < 0:
            raise ValueError("invalid step/retry budget")
        if not math.isfinite(self.max_seconds) or self.max_seconds <= 0:
            raise ValueError("time budget must be finite and positive")


@dataclass
class Finding:
    code: str
    message: str
    blocking: bool = False


@dataclass
class State:
    task: dict[str, Any]
    policy: Policy
    artifacts: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    documents: dict[str, str] = field(default_factory=dict)
    output_dir: Path | None = None
    base_dir: Path = field(default_factory=Path.cwd)
    run_id: str = ""


Stage = tuple[str, Callable[[State], None]]


def require(condition: bool, message: str):
    if not condition:
        raise InputError(message)


def validate_envelope(task: Any):
    require(isinstance(task, dict), "task must be an object")
    require(task.get("schema_version") == "1", "schema_version must be 1")
    require(isinstance(task.get("task_id"), str) and bool(task["task_id"].strip()),
            "task_id is required")
    if task.get("domain") == "optimistic_lock":
        require(task.get("data_origin") in ("local", "synthetic"), "lock audit needs an explicit origin")
        return
    if task.get("domain") == "ui" and task.get("backend") == "catalog":
        require(task.get("data_origin") == "public_demo" and
                task["task_id"] in ("catalog-live", "catalog-replay"), "invalid catalogue envelope")
        return
    require(task.get("data_origin") == "synthetic", "this demo accepts synthetic data only")
    require(task.get("domain") in {"testcases", "ui", "patent", "errorcodes"}, "unsupported domain")
