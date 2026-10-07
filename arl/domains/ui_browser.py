"""Deterministic execution of synthetic HTML cases in an isolated browser worker."""

import hashlib
import json
import os
import re
import shutil
import tempfile
from copy import deepcopy
from pathlib import Path

from ..browser.process import bounded_process
from ..contracts import Finding, InputError, require
from ..input import load_json, read_text
from ..report import plain

ACTIONS = {"fill", "click", "select", "check", "uncheck"}
ASSERTIONS = {"assert_text", "assert_value", "assert_visible", "assert_enabled"}


def validate_plan(state):
    task = state.task
    policy = task.get("execution_policy", "reliable")
    require(policy in {"fast", "reliable"}, "UI policy must be fast or reliable")
    fixture = task.get("fixture")
    require(isinstance(fixture, str) and fixture.endswith(".html"), "HTML fixture required")
    path = (state.base_dir / fixture).resolve()
    require(path.is_relative_to(state.base_dir), "fixture must stay inside the task directory")
    html = read_text(path, limit=1024 * 1024)
    sources = task.get("sources")
    require(isinstance(sources, dict) and bool(sources)
            and all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in sources.items()),
            "UI rule sources required")
    cases = task.get("ui_cases")
    require(isinstance(cases, list) and 1 <= len(cases) <= 20, "1..20 UI cases required")
    timeout = task.get("action_timeout_ms", 1500)
    require(type(timeout) is int and 100 <= timeout <= 5000, "action timeout must be 100..5000 ms")
    ids, count = [], 0
    for case in cases:
        require(isinstance(case, dict), "case must be an object")
        require(isinstance(case.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", case["id"]),
                "UI case id must be a safe unique identifier")
        ids.append(case["id"])
        require(isinstance(case.get("title"), str) and case["title"].strip(), "UI case title required")
        refs = case.get("source_refs")
        require(isinstance(refs, list) and bool(refs)
                and all(isinstance(ref, str) and ref in sources for ref in refs), "UI source reference invalid")
        steps = case.get("steps")
        require(isinstance(steps, list) and bool(steps), "UI steps required")
        assertion_count = 0
        for step in steps:
            require(isinstance(step, dict) and step.get("action") in ACTIONS | ASSERTIONS,
                    "unsupported UI action")
            action = step["action"]
            locator = step.get("locator")
            require(isinstance(locator, dict) and locator.get("by") in {"test_id", "role", "label", "css"}
                    and isinstance(locator.get("value"), str) and locator["value"].strip(),
                    "invalid UI locator")
            if locator["by"] == "role":
                require(isinstance(locator.get("name"), str) and locator["name"].strip(), "role name required")
            if policy == "reliable":
                require(locator["by"] != "css", "reliable requires test_id, role or label locators")
            if action in {"fill", "select"}:
                require(isinstance(step.get("value"), str), "fill/select value must be a string")
            if action in ASSERTIONS:
                assertion_count += 1
                expected = step.get("expected")
                if action in {"assert_visible", "assert_enabled"}:
                    require(type(expected) is bool, "boolean assertion expected required")
                else:
                    require(isinstance(expected, str), "text assertion expected required")
        require(assertion_count > 0, "each UI case must contain an explicit assertion")
        count += len(steps)
    require(len(ids) == len(set(ids)), "duplicate UI case ids")
    require(count <= 100, "UI action budget exceeded (maximum 100)")
    state.artifacts["ui-plan"] = {"execution_policy": policy, "fixture": fixture,
        "fixture_sha256": hashlib.sha256(html.encode()).hexdigest(), "planned_actions": count,
        "action_timeout_ms": timeout, "cases": deepcopy(cases)}


def execute(state):
    require(state.output_dir is not None, "UI output directory missing")
    evidence = state.output_dir / "ui"
    evidence.mkdir()
    html = read_text(state.base_dir / state.task["fixture"], limit=1024 * 1024)
    require(hashlib.sha256(html.encode()).hexdigest() == state.artifacts["ui-plan"]["fixture_sha256"],
            "fixture changed since planning")
    node = shutil.which("node")
    require(node is not None, "Node.js required for browser execution")
    worker = Path(__file__).resolve().parents[1] / "browser" / "worker.cjs"
    env = os.environ.copy()
    # Optional development environment; normal installs resolve repository node_modules.
    if env.get("CODEX_PRIMARY_RUNTIME_NODE_MODULES") and not env.get("NODE_PATH"):
        env["NODE_PATH"] = env["CODEX_PRIMARY_RUNTIME_NODE_MODULES"]
    with tempfile.TemporaryDirectory() as temporary:
        plan_path = Path(temporary) / "plan.json"
        plan_path.write_text(json.dumps({**state.artifacts["ui-plan"], "html": html}), encoding="utf-8")
        exit_code = bounded_process([node, str(worker), str(plan_path), str(evidence)],
                                    timeout=state.policy.max_seconds, env=env,
                                    owned_group=env.get("ARL_OWNED_PROCESS_GROUP") == "1")
    require((evidence / "results.json").exists(), "browser worker produced no results; install Playwright and Chromium")
    result = load_json(evidence / "results.json")
    state.artifacts["ui-execution"] = result
    require(exit_code == 0 and not result.get("error"), "browser worker failed; inspect ui/results.json")


def validate_results(state):
    result = state.artifacts["ui-execution"]
    planned = state.artifacts["ui-plan"]["cases"]
    results = result.get("cases", [])
    require([c["id"] for c in results] == [c["id"] for c in planned], "UI result coverage mismatch")
    summary = {"passed": 0, "failed": 0, "skipped": 0, "assertions": 0,
               "execution_policy": state.artifacts["ui-plan"]["execution_policy"]}
    lines = ["# UI 执行报告", "", f"策略：{summary['execution_policy']}", "",
             "运行对象为本地模拟 HTML，使用真实浏览器；以下结果仍需人工检查。", ""]
    for case, outcome in zip(planned, results):
        status = outcome.get("status")
        require(status in {"PASSED", "FAILED", "SKIPPED"}, "invalid UI status")
        summary[status.lower()] += 1
        events = outcome.get("steps", [])
        require(len(events) <= len(case["steps"]), "unexpected UI steps")
        for number, (event, instruction) in enumerate(zip(events, case["steps"]), 1):
            require(event.get("index") == number and event.get("action") == instruction["action"]
                    and event.get("locator") == instruction["locator"], "UI action differs from plan")
            if event.get("status") == "PASSED" and instruction["action"] in ASSERTIONS:
                observed, expected = event.get("observed"), instruction["expected"]
                require(type(observed) is type(expected) and observed == expected,
                        "UI assertion result differs from planned expectation")
        summary["assertions"] += sum(e.get("action") in ASSERTIONS for e in events)
        if status == "PASSED":
            require(len(events) == len(case["steps"]) and all(e["status"] == "PASSED" for e in events),
                    "UI success without full execution")
        if status != "SKIPPED":
            for name in ("final.png", "dom.html", "trace.zip", "actions.jsonl"):
                require((state.output_dir / "ui" / case["id"] / name).is_file(), "missing UI evidence")
        if status == "FAILED":
            state.findings.append(Finding("UI_CASE_FAILED", f"{case['id']}: execution/assertion failed", True))
        elif status == "SKIPPED":
            state.findings.append(Finding("UI_CASE_SKIPPED", f"{case['id']}: not executed", True))
        lines += [f"## {plain(case['id'])} {plain(case['title'])}", "", f"结果：{status}", ""]
        for event in events:
            lines.append(f"- Step {event['index']}: {plain(event['action'])} → {event['status']}；"
                         f"观察：{plain(event.get('observed'))}")
        if status != "SKIPPED":
            lines += ["", f"[最终截图](ui/{case['id']}/final.png) · "
                      f"[DOM](ui/{case['id']}/dom.html) · [Trace](ui/{case['id']}/trace.zip)", ""]
    state.artifacts["ui-summary"] = summary
    state.documents["ui-report.md"] = "\n".join(lines) + "\n"


def stages():
    return [("UI Plan", validate_plan), ("Browser Execute", execute), ("UI Evidence Review", validate_results)]
