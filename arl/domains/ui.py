"""Simulated observation/assertion adapter, not a browser automation engine."""

from ..contracts import Finding, require


def observe(state):
    checks = state.task.get("checks")
    require(isinstance(checks, list) and bool(checks), "checks are required")
    observations = state.task.get("observations")
    require(isinstance(observations, dict), "observations must be an object")
    ids = []
    for check in checks:
        require(isinstance(check, dict) and isinstance(check.get("id"), str), "check id required")
        require(isinstance(check.get("locator"), str), "locator required")
        require("expected" in check, "expected required")
        ids.append(check["id"])
    require(len(ids) == len(set(ids)), "duplicate check ids")
    state.artifacts["observations"] = observations


def validate(state):
    assertions = []
    for check in state.task["checks"]:
        locator = check["locator"]
        present = locator in state.artifacts["observations"]
        observed = state.artifacts["observations"].get(locator)
        passed = present and observed == check["expected"]
        assertions.append({**check, "observed": observed, "present": present, "passed": passed,
                           "evidence_ref": f"observations.json#{locator}"})
        if not passed:
            state.findings.append(Finding("UI_ASSERTION_FAILED", f"{check['id']}: assertion failed", True))
    state.artifacts["assertions"] = assertions
    state.artifacts["review"] = {"status": "PENDING_HUMAN_REVIEW", "auto_approved": False}


def stages(task=None):
    backend = (task or {}).get("backend", "simulated")
    if backend == "acceptance":
        from .ui_acceptance import stages as acceptance_stages
        return acceptance_stages()
    require(backend in {"simulated", "browser"}, "unsupported UI backend")
    if backend == "browser":
        from .ui_browser import stages as browser_stages
        return browser_stages()
    return [("Observation", observe), ("Assertions", validate)]
