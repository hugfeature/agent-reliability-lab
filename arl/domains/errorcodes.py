"""Reconcile an independent rule inventory, generated cases and synthetic observations."""
from collections import Counter, defaultdict
from copy import deepcopy
import re

from ..contracts import Finding, require
from ..errorcode_sources import FORMAT, basis, closure, ident, nonempty, table
from ..report import plain


def unique(rows, field):
    require(isinstance(rows, list), "expected a list of records")
    result = {}
    for row in rows:
        require(isinstance(row, dict), "expected an object")
        key = ident(row.get(field))
        require(key not in result, f"duplicate {field}: {key}")
        result[key] = row
    return result


def validate_rule(rule):
    for key in ("action", "fact", "module", "service", "prd"):
        ident(rule.get(key))
    require(type(rule.get("line")) is int and rule["line"] > 0 and nonempty(rule.get("quote")),
            "missing PRD line or quote")
    rows = table("| rule | action | fact | code | message |\n" + rule["quote"])
    require(len(rows) == 1 and all(k in rule and rule[k] == v for k, v in rows[0].items()
                                   if k != "line"), "PRD fields differ from quoted row")
    names = {f"prds/{rule['prd']}.md", f"backend/{rule['service']}.py",
             f"frontend/{rule['service']}.json"}
    files = rule.get("sources")
    require(isinstance(files, dict) and files.keys() == names and
            all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in files.values()),
            "missing or malformed source references")
    require(isinstance(rule.get("guards"), list), "guards required")
    for guard in rule["guards"]:
        require(isinstance(guard, dict) and guard.get("action") == rule["action"]
                and guard.get("fact") == rule["fact"] and ident(guard.get("code"))
                and type(guard.get("line")) is int and guard["line"] > 0, "invalid guard binding")
    require("ui_message" in rule and (rule["ui_message"] is None or nonempty(rule["ui_message"])),
            "invalid frontend mapping")


def plan(state):
    task = state.task
    rules = unique(task.get("rules"), "id")
    require(1 <= len(rules) <= 200, "expected 1..200 rules")
    cases = unique(task.get("generated_cases"), "id")
    observations = unique(task.get("observations"), "case_id")
    require(observations.keys() <= cases.keys(), "observation outside case inventory")
    facts = task.get("facts")
    require(isinstance(facts, dict), "fact catalog required")
    issues = task.get("catalog_issues")
    require(isinstance(issues, list) and all(nonempty(i) for i in issues), "inventory status required")
    for issue in issues:
        state.findings.append(Finding("CATALOG_GAP", issue))
    grouped = defaultdict(list)
    for case in cases.values():
        key = ident(case.get("requirement_id"))
        require(key in rules, "case outside rule inventory")
        require("expected" in case and (case["expected"] is None or nonempty(case["expected"])),
                "case expected must be text or null")
        grouped[key].append(case)
    request_ids = set()
    for obs in observations.values():
        request_id = ident(obs.get("request_id"))
        require(request_id not in request_ids, "reused request evidence")
        request_ids.add(request_id)
    entries = []
    for key, rule in rules.items():
        validate_rule(rule)
        order = closure(rule["fact"], facts)
        entries.append({"rule_id": key, "action": rule["action"], "case_ids": [c["id"] for c in grouped[key]],
                        "basis": basis(rule, facts, grouped[key]),
                        "preparation": [{**facts[k], "fact": k} for k in order]})
    state.artifacts["check-plan"] = deepcopy(entries)
    state.artifacts["check-input"] = deepcopy(task)


def static_checks(state):
    results = []
    for rule in state.task["rules"]:
        key, guards = rule["id"], rule["guards"]
        issues, errors = [], []
        if rule["code"] is None:
            issues.append("UNKNOWN_CODE")
        if rule["message"] is None:
            issues.append("UNKNOWN_MESSAGE")
        if len(guards) != 1:
            issues.append("AMBIGUOUS_GUARD" if guards else "NO_SUPPORTED_GUARD")
        elif rule["code"] and guards[0]["code"] != rule["code"]:
            errors.append("BACKEND_CODE_DIFF")
        if rule["code"]:
            if rule["ui_message"] is None:
                issues.append("NO_UI_MAPPING")
            elif rule["message"] and rule["ui_message"] != rule["message"]:
                errors.append("UI_MESSAGE_DIFF")
        for code in issues + errors:
            state.findings.append(Finding(code, key, code in errors))
        results.append({"rule_id": key, "expected": [rule["code"], rule["message"]],
                        "backend": guards, "frontend": rule["ui_message"],
                        "source": f"prds/{rule['prd']}.md#{rule['line']}",
                        "status": "MISMATCH" if errors else "UNKNOWN" if issues else "MATCH",
                        "reasons": issues + errors})
    state.artifacts["static-checks"] = results


def observe(rule, entry, obs):
    """An observation is only a replay. Check identity and premises before comparing."""
    if obs is None:
        return "NOT_RUN", ["NO_OBSERVATION"]
    if obs.get("basis") != entry["basis"]:
        return "UNVERIFIED", ["STALE_OR_UNBOUND"]
    if obs.get("action") != rule["action"] or not nonempty(obs.get("subject")):
        return "UNVERIFIED", ["WRONG_TARGET"]
    before, after, reply, ui = (obs.get(k) for k in ("before", "after", "reply", "ui"))
    if not all(isinstance(x, dict) for x in (before, after, reply, ui)):
        return "UNVERIFIED", ["MISSING_EVIDENCE"]
    if (any(x.get("subject") != obs["subject"] for x in (before, after, reply, ui))
            or any(x.get("request_id") != obs["request_id"] for x in (reply, ui, after))):
        return "UNVERIFIED", ["CROSS_RECORD"]
    facts = before.get("facts")
    if not isinstance(facts, dict) or any(facts.get(step["fact"]) is not True
                                          for step in entry["preparation"]):
        return "NOT_READY", ["PREREQUISITE_NOT_CONFIRMED"]
    if (not nonempty(before.get("state")) or not nonempty(after.get("state"))
            or type(reply.get("rejected")) is not bool or after.get("settled") is not True):
        return "UNVERIFIED", ["INCOMPLETE_OR_PENDING"]
    errors, gaps = [], []
    if before["state"] != after["state"]:
        errors.append("REJECTED_STATE_CHANGED")
    if not reply["rejected"]:
        errors.append("ACTION_ACCEPTED")
    for field, actual in (("code", reply), ("message", ui)):
        if rule[field] is None or field not in actual:
            gaps.append("UNKNOWN_" + field.upper())
        elif actual[field] != rule[field]:
            errors.append("OBSERVED_" + field.upper() + "_DIFF")
    return ("MISMATCH" if errors else "UNVERIFIED" if gaps else "MATCH"), errors + gaps


def replay(state):
    rules = unique(state.task["rules"], "id")
    cases = unique(state.task["generated_cases"], "id")
    observations = unique(state.task["observations"], "case_id")
    rows = []
    for entry in state.artifacts["check-plan"]:
        key = entry["rule_id"]
        rule = rules[key]
        if not entry["case_ids"]:
            state.findings.append(Finding("NO_GENERATED_CASE", key))
        for cid in entry["case_ids"]:
            expected = cases[cid]["expected"]
            aligned = "UNKNOWN" if expected is None or rule["code"] is None else (
                "MATCH" if rule["code"] == expected else "MISMATCH")
            if aligned != "MATCH":
                state.findings.append(Finding("CASE_EXPECTED_" + aligned, cid, aligned == "MISMATCH"))
            status, reasons = observe(rule, entry, observations.get(cid))
            if status != "MATCH":
                state.findings.append(Finding("REPLAY_" + status, f"{cid} {', '.join(reasons)}",
                                              status == "MISMATCH"))
            rows.append({"rule_id": key, "case_id": cid, "case_expected": aligned,
                         "status": status, "reasons": reasons})
    state.artifacts["replay-checks"] = rows


def reconcile(state):
    task = state.task
    static = state.artifacts["static-checks"]
    replayed = state.artifacts["replay-checks"]
    plan_rows = state.artifacts["check-plan"]
    planned = {r["id"] for r in task["rules"]}
    expected = Counter((c["requirement_id"], c["id"]) for c in task["generated_cases"])
    require(Counter(row["rule_id"] for row in static) == Counter(planned)
            and Counter(row["rule_id"] for row in plan_rows) == Counter(planned)
            and Counter((r["rule_id"], c) for r in plan_rows for c in r["case_ids"]) == expected
            and Counter((r["rule_id"], r["case_id"]) for r in replayed) == expected,
            "rule/case reconciliation failed")
    no_case = sorted(planned - {key for key, _ in expected})
    summary = {"format": FORMAT, "rules": len(planned), "missing_cases_for": no_case, "cases": len(expected),
               "static": dict(Counter(r["status"] for r in static)),
               "replay": dict(Counter(r["status"] for r in replayed)),
               "case_expectations": dict(Counter(r["case_expected"] for r in replayed)),
               "catalog_issues": task["catalog_issues"], "live_execution_verified": False,
               "basis": "selected explicit synthetic rules and generated cases only"}
    state.artifacts["reconciliation"] = summary
    lines = ["# 错误码检查记录", "", "仅对账模拟输入，未验证真实接口或用户界面。", "",
             f"选中 {len(planned)} 条规则，关联 {len(expected)} 条用例，缺用例 {len(no_case)} 条。",
             "", "| 规则 | 原文行 | 静态核对 | 详情 |", "| --- | --- | --- | --- |"]
    for row in static:
        lines.append(f"| {plain(row['rule_id'])} | {plain(row['source'])} | {row['status']} | "
                     f"{plain(', '.join(row['reasons']))} |")
    lines += ["", "| 用例 | 规则 | 用例预期 | 观察对账 | 详情 |", "| --- | --- | --- | --- | --- |"]
    for row in replayed:
        lines.append(f"| {plain(row['case_id'])} | {plain(row['rule_id'])} | {row['case_expected']} | "
                     f"{row['status']} | {plain(', '.join(row['reasons']))} |")
    lines += ["", "下列规则缺少用例。", ""] if no_case else []
    lines.extend(f"- {plain(key)}" for key in no_case)
    lines += ["", "## 复核清单", ""]
    lines += [f"- {plain(f.code)} {plain(f.message)}" for f in state.findings] or [
        "- 复查原文语义、实际可达性、规则遗漏及现场证据来源。"]
    state.documents["errorcodes.md"] = "\n".join(lines) + "\n"


def stages():
    return [("Error plan", plan), ("Static checks", static_checks),
            ("Observation replay", replay), ("Reconciliation", reconcile)]
