"""Bounded sequential Harness with durable stage events and partial artifacts."""

import csv
import hashlib
import json
import re
import time
import uuid
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from .contracts import Finding, Gate, InputError, Policy, State, validate_envelope
from .domains import stages_for
from .report import review_markdown


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(task, output: Path, policy: Policy = Policy(), *, clock=time.monotonic,
        stages=None, base_dir=None):
    """Never overwrite a previous run. Time limits are checked between stages."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    state = State(task, policy, run_id=str(uuid.uuid4()))
    state.output_dir = output.resolve()
    state.base_dir = Path(base_dir or Path.cwd()).resolve()
    started = clock()
    metrics = {"steps": 0, "retries": 0, "llm_calls": 0, "tokens": 0}
    events = []
    gate = Gate.BLOCKED
    current = "Admission"

    def event(stage, decision, **details):
        row = {"sequence": len(events) + 1, "stage": stage,
               "decision": decision.value, "elapsed_seconds": round(clock() - started, 6),
               **details}
        events.append(row)
        with (output / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    def budget():
        if metrics["steps"] >= policy.max_steps or clock() - started >= policy.max_seconds:
            raise InputError("execution budget exhausted")

    try:
        validate_envelope(task)
        event("Admission", Gate.PASS)
        pipeline = stages if stages is not None else stages_for(task["domain"], task)
        for current, operation in pipeline:
            retries = 0
            while True:
                budget()
                metrics["steps"] += 1
                event(current, Gate.PASS, phase="started", attempt=retries + 1)
                checkpoint = (deepcopy(state.artifacts), deepcopy(state.findings), deepcopy(state.documents))
                try:
                    operation(state)
                    if clock() - started >= policy.max_seconds:
                        raise InputError("execution time budget exhausted")
                    event(current, Gate.PASS, phase="completed", attempt=retries + 1)
                    break
                except TimeoutError:
                    # Retry only explicit transient failures, never arbitrary exceptions.
                    # Restore in-memory mutations; external effects need an idempotent adapter.
                    state.artifacts, state.findings, state.documents = checkpoint
                    if retries >= policy.max_retries:
                        raise InputError("transient retry budget exhausted") from None
                    retries += 1
                    metrics["retries"] += 1
                    event(current, Gate.RETRYABLE, attempt=retries)
        blocking = [f for f in state.findings if f.blocking]
        gaps = [f for f in state.findings if not f.blocking]
        if blocking or (gaps and policy.name == "strict"):
            gate = Gate.BLOCKED
        elif gaps:
            gate = Gate.DEGRADED
        else:
            gate = Gate.NEEDS_REVIEW
        event("Quality", gate, codes=[f.code for f in state.findings])
    except InputError as error:
        state.findings.append(Finding("EXECUTION_BLOCKED", str(error), True))
        event(current, Gate.BLOCKED, error_type=type(error).__name__)
    except Exception as error:
        # Keep raw exception text out of public evidence; it can contain input secrets.
        state.findings.append(Finding("STAGE_ERROR", f"stage failed: {type(error).__name__}", True))
        event(current, Gate.BLOCKED, error_type=type(error).__name__)

    metrics["elapsed_seconds"] = round(clock() - started, 6)
    metrics["gate_rejections"] = sum(e["decision"] == Gate.BLOCKED.value for e in events)
    draft = "NEEDS_CLARIFICATION" if state.findings else "DRAFT"
    result = {"schema_version": "1", "run_id": state.run_id,
              "task_id": state.task.get("task_id") if isinstance(state.task, dict) else None,
              "domain": state.task.get("domain") if isinstance(state.task, dict) else None,
              "policy": asdict(policy), "gate": gate.value,
              "draft_status": "BLOCKED" if gate == Gate.BLOCKED else draft,
              "release_ready": False,
              "execution_mode": "proposal_validation" if "proposal-audit" in state.artifacts else "offline_synthetic",
              "findings": [asdict(f) for f in state.findings], "metrics": metrics}
    if result["domain"] == "ui" and state.task.get("backend") == "catalog":
        result["execution_mode"] = "public_browser" if result["task_id"] == "catalog-live" else "offline_public_replay"
    if result["domain"] == "optimistic_lock" and state.task.get("data_origin") == "local":
        result["execution_mode"] = "offline_local"
    for name, artifact in state.artifacts.items():
        write_json(output / f"{name}.json", artifact)
    for name, document in state.documents.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.md", name):
            raise InputError("invalid report filename")
        (output / name).write_text(document, encoding="utf-8")
    if "cases" in state.artifacts:
        with (output / "cases.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            fields = ["id", "requirement_id", "title", "priority", "preconditions",
                      "data", "steps", "expected", "source_refs", "status"]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for case in state.artifacts["cases"]:
                writer.writerow({k: json.dumps(case[k], ensure_ascii=False)
                                 if isinstance(case[k], (dict, list)) else case[k] for k in fields})
    write_json(output / "result.json", result)
    (output / "review.md").write_text(review_markdown(result, state.artifacts), encoding="utf-8")
    manifest = {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(output.rglob("*")) if p.is_file()}
    write_json(output / "manifest.json", {"algorithm": "sha256", "files": manifest})
    return result


# Tool calls share this Harness entry point; they do not start a second agent loop.
from .execution import ToolSession, inspect_session  # noqa: E402
