"""Requirement IR → coverage → reviewable cases, with explicit source references.

The offline adapter consumes structured synthetic requirements. It does not pretend
to understand free-text PRDs or use an LLM.
"""

from copy import deepcopy

from ..contracts import Finding, require


def scope(state):
    task = state.task
    sources = task.get("sources")
    requirements = task.get("requirements")
    selected = task.get("scope")
    require(isinstance(sources, dict) and bool(sources), "sources must be a nonempty object")
    require(all(isinstance(k, str) and isinstance(v, str) and v.strip()
                for k, v in sources.items()), "source text must be nonempty")
    require(isinstance(requirements, list) and bool(requirements), "requirements are required")
    require(all(isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"].strip()
                for r in requirements), "requirement ids are required")
    ids = [r["id"] for r in requirements]
    require(len(ids) == len(set(ids)), "duplicate requirement ids")
    require(isinstance(selected, list) and bool(selected)
            and all(isinstance(i, str) for i in selected), "scope must select requirement ids")
    require(len(selected) == len(set(selected)), "duplicate scope ids")
    require(set(selected) <= set(ids), "unknown scope id")
    state.artifacts["scope"] = {"requirement_ids": selected}


def context(state):
    chosen = set(state.task["scope"])
    requirements = [deepcopy(r) for r in state.task["requirements"] if r["id"] in chosen]
    refs = set()
    for requirement in requirements:
        links = requirement.get("source_refs")
        require(isinstance(links, list) and all(isinstance(x, str) for x in links),
                "source_refs must be a list of strings")
        require(all(link in state.task["sources"] for link in links), "dangling source reference")
        refs.update(links)
        if not links:
            state.findings.append(Finding("MISSING_EVIDENCE", f"{requirement['id']}: no source"))
    state.artifacts["context-pack"] = {
        "sources": {ref: state.task["sources"][ref] for ref in sorted(refs)},
        "requirements": requirements}


def ir(state):
    requirements = state.artifacts["context-pack"]["requirements"]
    for requirement in requirements:
        require(isinstance(requirement.get("title"), str) and requirement["title"].strip(),
                "requirement title is required")
        scenarios = requirement.get("scenarios")
        require(isinstance(scenarios, list), "scenarios must be a list")
        if not scenarios:
            state.findings.append(Finding("MISSING_SCENARIO", f"{requirement['id']}: no scenarios"))
        gaps = requirement.get("gaps", [])
        require(isinstance(gaps, list) and all(isinstance(g, str) and g.strip() for g in gaps),
                "gaps must be explicit questions")
        for gap in gaps:
            state.findings.append(Finding("REQUIREMENT_GAP", f"{requirement['id']}: {gap}"))
        for scenario in scenarios:
            require(isinstance(scenario, dict), "scenario must be an object")
            require(scenario.get("kind") in {"normal", "exception", "boundary"},
                    "scenario kind must be normal, exception or boundary")
            require(isinstance(scenario.get("title"), str) and scenario["title"].strip(),
                    "scenario title is required")
            require(isinstance(scenario.get("data"), dict), "data must map fields to values")
            require(isinstance(scenario.get("preconditions"), list)
                    and all(isinstance(x, str) for x in scenario["preconditions"]),
                    "preconditions must be a list of strings")
            steps = scenario.get("steps")
            require(isinstance(steps, list) and bool(steps)
                    and all(isinstance(x, str) and x.strip() for x in steps), "steps are required")
            expected = scenario.get("expected")
            require("expected" in scenario and
                    (expected is None or isinstance(expected, str) and expected.strip()),
                    "expected must be text or null for an unknown result")
            if expected is None:
                state.findings.append(Finding("UNKNOWN_EXPECTED", f"{requirement['id']}: {scenario['title']}"))
    state.artifacts["requirements"] = deepcopy(requirements)


def coverage(state):
    state.artifacts["coverage-plan"] = [
        {"requirement_id": r["id"], "scenario_index": i, "kind": s["kind"],
         "source_refs": r["source_refs"]}
        for r in state.artifacts["requirements"] for i, s in enumerate(r["scenarios"])]


def cases(state):
    rows = []
    requirements = {r["id"]: r for r in state.artifacts["requirements"]}
    for index, item in enumerate(state.artifacts["coverage-plan"], 1):
        requirement = requirements[item["requirement_id"]]
        scenario = requirement["scenarios"][item["scenario_index"]]
        rows.append(deepcopy({"id": f"TC-{index:03d}", "requirement_id": requirement["id"],
                     "title": scenario["title"], "priority": "P1",
                     "preconditions": scenario["preconditions"], "data": scenario["data"],
                     "steps": scenario["steps"], "expected": scenario["expected"],
                     "source_refs": item["source_refs"],
                     "status": "NEEDS_CLARIFICATION" if scenario["expected"] is None
                     or requirement.get("gaps") or not item["source_refs"] else "DRAFT"}))
    state.artifacts["cases"] = rows


def validator(state):
    """Independent structural check of emitted cases against IR and coverage plan."""
    rows = state.artifacts["cases"]
    plan = state.artifacts["coverage-plan"]
    requirements = {r["id"]: r for r in state.artifacts["requirements"]}
    issues = []
    if len(rows) != len(plan):
        issues.append("coverage count mismatch")
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        issues.append("duplicate case ids")
    for index, row in enumerate(rows):
        if index >= len(plan):
            break
        entry = plan[index]
        requirement = requirements[entry["requirement_id"]]
        scenario = requirement["scenarios"][entry["scenario_index"]]
        if row["requirement_id"] != entry["requirement_id"]:
            issues.append(f"{row['id']}: wrong requirement")
        for key in ("title", "preconditions", "data", "steps", "expected"):
            if row[key] != scenario[key]:
                issues.append(f"{row['id']}: {key} differs from requirement IR")
        if row["source_refs"] != entry["source_refs"]:
            issues.append(f"{row['id']}: evidence differs from coverage plan")
        if row["expected"] is None and row["status"] != "NEEDS_CLARIFICATION":
            issues.append(f"{row['id']}: unknown result marked as definite")
    for issue in issues:
        state.findings.append(Finding("INVALID_CASE", issue, True))
    state.artifacts["validation"] = {"passed": not issues, "issues": issues,
        "planned_scenarios": len(plan), "emitted_cases": len(rows),
        "coverage_basis": "explicit input scenarios only; not semantic completeness"}


def reviewer(state):
    state.artifacts["review"] = {"status": "PENDING_HUMAN_REVIEW",
        "questions": [f.message for f in state.findings],
        "checklist": ["规则和来源是否一致？", "异常与边界是否遗漏？", "步骤、字段和值是否可执行？"],
        "auto_approved": False}


def stages():
    return [("Scope", scope), ("Context Pack", context), ("Requirement IR", ir),
            ("Coverage Plan", coverage), ("Cases", cases), ("Validator", validator),
            ("Reviewer", reviewer)]
