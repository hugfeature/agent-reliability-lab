"""Reconcile an independent rule inventory, generated cases and synthetic observations."""
from collections import Counter, defaultdict
from copy import deepcopy
import re

from ..contracts import Finding, require
from ..errorcode_sources import FORMAT, MAX_FACTS, basis, check_scope, closure, digest, ident, nonempty, table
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
    files = rule.get("sources")
    require(isinstance(files, dict), "source references required")
    names = {f"prds/{rule['prd']}.md"}
    for path, value in ((f"backend/{rule['service']}.py", rule.get("guards")),
                        (f"frontend/{rule['service']}.json", rule.get("ui_message"))):
        if value or path in files:
            names.add(path)
    if "browser_fixture" in rule:
        names.add(f"frontend/{ident(rule['browser_fixture'])}.html")
    policy = rule.get("code_policy", "direct")
    require(policy in ("direct", "translated"), "unsupported code policy")
    if policy == "translated":
        item = rule.get("translation")
        mapping_path = f"backend/{rule['service']}.codes.json"
        if item is not None or mapping_path in (rule.get("sources") or {}):
            names.add(mapping_path)
        require("translation" in rule and (item is None or isinstance(item, dict)
                and nonempty(item.get("source")) and ident(item.get("public"))),
                "invalid translation reference")
    else:
        require("translation" not in rule, "unexpected translation for direct rule")
    require(files.keys() == names and
            all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in files.values()),
            "missing or malformed source references")
    require(isinstance(rule.get("guards"), list), "guards required")
    for guard in rule["guards"]:
        require(isinstance(guard, dict) and guard.get("action") == rule["action"]
                and guard.get("fact") == rule["fact"] and ident(guard.get("code"))
                and type(guard.get("line")) is int and guard["line"] > 0, "invalid guard binding")
        prior = guard.get("prior")
        require(type(guard.get("raise_line")) is int and guard["raise_line"] >= guard["line"]
                and (prior is None or isinstance(prior, list) and len(prior) <= MAX_FACTS
                     and all(ident(fact) for fact in prior)), "invalid branch context")
    if rule.get("translation") is not None:
        require(len(rule["guards"]) == 1 and
                rule["translation"].get("internal") == rule["guards"][0]["code"],
                "translation belongs to a different guard")
    require("ui_message" in rule and (rule["ui_message"] is None or nonempty(rule["ui_message"])),
            "invalid frontend mapping")


def observation_ids(rows):
    ids = set()
    for row in rows:
        path = row.get("channel", "response")
        require(path in ("response", "api", "frontend"), "unsupported observation channel")
        key = ident(row.get("attempt_id" if path == "frontend" else "request_id"))
        require(key not in ids, "reused attempt or request evidence")
        ids.add(key)
    return ids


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
        if check_scope(case) != "ui":
            require("expected" in case and (case["expected"] is None or nonempty(case["expected"])),
                    "case expected must be text or null")
        if "expected_message" in case:
            require(case["expected_message"] is None or nonempty(case["expected_message"]),
                    "expected_message must be text or null")
        grouped[key].append(case)
    observation_ids(observations.values())
    entries = []
    for key, rule in rules.items():
        validate_rule(rule)
        order = closure(rule["fact"], facts)
        fingerprint = basis(rule, facts, grouped[key])
        checks = {c["id"]: check_scope(c) for c in grouped[key]}
        bindings = {cid: digest([fingerprint, cid]) if len(checks) > 1 else fingerprint for cid in checks}
        guard = rule["guards"][0] if len(rule["guards"]) == 1 else {}
        entries.append({"rule_id": key, "action": rule["action"], "case_ids": list(checks),
                        "basis": fingerprint, "bindings": bindings, "checks": checks,
                        "exclude_before": guard.get("prior"), "target_line": guard.get("raise_line"),
                        "preparation": [{**facts[k], "fact": k} for k in order]})
    state.artifacts["check-plan"] = deepcopy(entries)
    state.artifacts["check-input"] = deepcopy(task)


def static_checks(state):
    results = []
    scopes = {e["rule_id"]: set(e["checks"].values()) for e in state.artifacts["check-plan"]}
    for rule in state.task["rules"]:
        key, guards = rule["id"], rule["guards"]
        issues, errors = [], []
        api, ui = scopes[key] != {"ui"}, scopes[key] != {"api"}
        if api and rule["code"] is None:
            issues.append("UNKNOWN_CODE")
        if ui and rule["message"] is None:
            issues.append("UNKNOWN_MESSAGE")
        if api and len(guards) != 1:
            issues.append("AMBIGUOUS_GUARD" if guards else "NO_SUPPORTED_GUARD")
        elif api and rule.get("code_policy") == "translated":
            if rule["translation"] is None:
                issues.append("UNRESOLVED_TRANSLATION")
            elif rule["code"] and rule["translation"]["public"] != rule["code"]:
                errors.append("TRANSLATION_DIFF")
        elif api and rule["code"] and guards[0]["code"] != rule["code"]:
            errors.append("BACKEND_CODE_DIFF")
        if ui and rule["code"]:
            if rule["ui_message"] is None:
                issues.append("NO_UI_MAPPING")
            elif rule["message"] and rule["ui_message"] != rule["message"]:
                errors.append("UI_MESSAGE_DIFF")
        if api and len(guards) == 1 and guards[0].get("prior") is None:
            issues.append("UNKNOWN_GUARD_ORDER")
        for code in issues + errors:
            state.findings.append(Finding(code, key, code in errors))
        results.append({"rule_id": key, "checks": sorted(scopes[key]), "expected": [rule["code"], rule["message"]],
                        "backend": guards, "frontend": rule["ui_message"],
                        "code_policy": rule.get("code_policy", "direct"),
                        "translation": rule.get("translation"),
                        "source": f"prds/{rule['prd']}.md#{rule['line']}",
                        "status": "MISMATCH" if errors else "UNKNOWN" if issues else "MATCH",
                        "reasons": issues + errors})
    state.artifacts["static-checks"] = results


def branch_evidence(rule, obs):
    """Separate a source-bound throw site from isolation inferred in the toy dialect."""
    guards = rule["guards"]
    if len(guards) != 1:
        return "UNKNOWN", "AMBIGUOUS_BRANCH"
    target = guards[0]
    prior = target.get("prior")
    facts = obs["before"]["facts"]
    site = obs.get("raise_site")
    if "raise_site" in obs:
        if (not isinstance(site, dict) or type(site.get("line")) is not int or site["line"] < 1
                or any(site.get(k) != obs[k] for k in ("request_id", "subject", "action"))
                or site.get("source_sha") != rule["sources"][f"backend/{rule['service']}.py"]):
            return "UNKNOWN", "UNBOUND_THROW_SITE"
        if site["line"] != target["raise_line"]:
            return "OTHER", "OTHER_THROW_SITE"
        if prior and any(facts.get(k) is True for k in prior):
            return "CONFLICT", "CONTRADICTORY_BRANCH_EVIDENCE"
        return "OBSERVED", None
    if prior is None:
        return "UNKNOWN", "UNSUPPORTED_CONTROL_FLOW"
    if any(facts.get(k) is True for k in prior):
        return "PREEMPTED", "PRIOR_GUARD_ACTIVE"
    if any(facts.get(k) is not False for k in prior):
        return "UNKNOWN", "PRIOR_GUARD_UNCHECKED"
    return "ISOLATED", None


def api_check(rule, obs):
    reply = obs.get("reply")
    if not isinstance(reply, dict) or type(reply.get("rejected")) is not bool:
        return "UNVERIFIED", "UNKNOWN", ["MISSING_REPLY"]
    if not bound(reply, obs, "request_id"):
        return "UNVERIFIED", "UNKNOWN", ["CROSS_RECORD"]
    if not reply["rejected"]:
        return "MISMATCH", "NOT_REJECTED", ["ACTION_ACCEPTED"]
    branch, problem = branch_evidence(rule, obs)
    if problem:
        return "UNVERIFIED", branch, [problem]
    errors, gaps = [], []
    if rule.get("code_policy") == "translated":
        if rule["translation"] is None:
            gaps.append("UNRESOLVED_TRANSLATION")
        elif not nonempty(reply.get("internal_code")):
            gaps.append("MISSING_INTERNAL_CODE")
        elif reply["internal_code"] != rule["guards"][0]["code"]:
            errors.append("INTERNAL_CODE_DIFF")
    if rule["code"] is None or "code" not in reply:
        gaps.append("UNKNOWN_CODE")
    elif reply["code"] is None or reply["code"] == "":
        errors.append("CODE_DROPPED")
    elif reply["code"] != rule["code"]:
        errors.append("OBSERVED_CODE_DIFF")
    return ("MISMATCH" if errors else "UNVERIFIED" if gaps else "MATCH"), branch, errors + gaps


def bound(record, obs, key):
    return (isinstance(record, dict) and record.get("subject") == obs["subject"]
            and record.get(key) == obs[key])


def ui_check(rule, obs, local):
    ui = obs.get("ui")
    if not isinstance(ui, dict):
        return "UNVERIFIED", ["MISSING_UI"]
    if not bound(ui, obs, "attempt_id" if local else "request_id"):
        return "UNVERIFIED", ["CROSS_RECORD"]
    if rule["message"] is None or "message" not in ui:
        return "UNVERIFIED", ["UNKNOWN_MESSAGE"]
    if ui["message"] != rule["message"]:
        return "MISMATCH", ["OBSERVED_MESSAGE_DIFF"]
    if local and ui.get("intercepted") is not True:
        return "UNVERIFIED", ["LOCAL_REJECTION_UNPROVEN"]
    return "MATCH", []


def observe(rule, entry, obs, cid):
    """Evaluate only predeclared checks. Missing evidence cannot change their scope."""
    check = entry["checks"][cid]
    wants_api, wants_ui = check != "ui", check != "api"

    def result(status, reasons, backend="UNVERIFIED", ui="UNVERIFIED", branch="UNKNOWN"):
        return {"status": status, "reasons": reasons, "check": check, "branch": branch,
                "backend": backend, "ui": ui if wants_ui else "NOT_REQUESTED"}

    if obs is None:
        return result("NOT_RUN", ["NO_OBSERVATION"], "NOT_RUN", "NOT_RUN", "NOT_RUN")
    if obs.get("basis") != entry["bindings"][cid]:
        return result("UNVERIFIED", ["STALE_OR_UNBOUND"])
    if obs.get("action") != rule["action"] or not nonempty(obs.get("subject")):
        return result("UNVERIFIED", ["WRONG_TARGET"])
    local = obs.get("channel") == "frontend"
    before, after = obs.get("before"), obs.get("after")
    key = "attempt_id" if local else "request_id"
    if not isinstance(before, dict) or not isinstance(after, dict):
        return result("UNVERIFIED", ["MISSING_EVIDENCE"])
    if before.get("subject") != obs["subject"] or not bound(after, obs, key):
        return result("UNVERIFIED", ["CROSS_RECORD"])
    facts = before.get("facts")
    if not isinstance(facts, dict) or any(facts.get(step["fact"]) is not True
                                          for step in entry["preparation"]):
        return result("NOT_READY", ["PREREQUISITE_NOT_CONFIRMED"])
    if (not nonempty(before.get("state")) or not nonempty(after.get("state"))
            or after.get("settled") is not True):
        return result("UNVERIFIED", ["INCOMPLETE_OR_PENDING"])
    changed = before["state"] != after["state"]
    errors = ["REJECTED_STATE_CHANGED"] if changed else []
    reasons = []
    if local:
        transport = obs.get("dispatch")
        if not bound(transport, obs, key):
            return result("MISMATCH" if errors else "UNVERIFIED", errors + ["CROSS_RECORD"])
        if ("reply" in obs or "raise_site" in obs or "request_id" in obs
                or any("request_id" in r for r in (transport, after))
                or isinstance(obs.get("ui"), dict) and "request_id" in obs["ui"]
                or transport.get("action") != rule["action"]):
            return result("MISMATCH", errors + ["CONFLICTING_DISPATCH"])
        requests = transport.get("requests")
        if not isinstance(requests, list) or transport.get("complete") is not True:
            return result("MISMATCH" if errors else "UNVERIFIED", errors + ["INCOMPLETE_DISPATCH_TRACE"])
        if requests:
            errors.append("REQUEST_DESPITE_INTERCEPT")
            backend, branch = "UNVERIFIED", "UNKNOWN"
        else:
            backend, branch = "NOT_RUN", "NOT_RUN"
            if wants_api:
                reasons.append("FRONTEND_ONLY")
    else:
        if "dispatch" in obs or (isinstance(obs.get("ui"), dict) and obs["ui"].get("intercepted") is True):
            return result("MISMATCH", errors + ["CONFLICTING_DISPATCH"])
        if wants_api:
            backend, branch, reasons = api_check(rule, obs)
            if changed:
                backend = "MISMATCH"
        else:
            backend, branch = "NOT_REQUESTED", "NOT_REQUESTED"

    display = "NOT_REQUESTED"
    if wants_ui:
        if branch in ("PREEMPTED", "OTHER", "CONFLICT"):
            # A different rejection owns this message, even if the text happens to match.
            display = "UNVERIFIED"
        else:
            display, ui_reasons = ui_check(rule, obs, local)
            reasons.extend(ui_reasons)
    if errors or "MISMATCH" in (backend, display):
        status = "MISMATCH"
    elif (wants_api and backend != "MATCH") or (wants_ui and display != "MATCH"):
        status = "UNVERIFIED"
    else:
        status = "MATCH"
    return result(status, errors + reasons, backend, display, branch)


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
            case = cases[cid]
            scope = check_scope(case)
            pairs = [] if scope == "ui" else [(case["expected"], rule["code"])]
            if scope != "api" and ("expected_message" in case or scope == "ui"):
                pairs.append((case.get("expected_message"), rule["message"]))
            aligned = "MATCH"
            if any(None in pair for pair in pairs):
                aligned = "UNKNOWN"
            if any(left != right for left, right in pairs if None not in (left, right)):
                aligned = "MISMATCH"
            if aligned != "MATCH":
                state.findings.append(Finding("CASE_EXPECTED_" + aligned, cid, aligned == "MISMATCH"))
            observed = observe(rule, entry, observations.get(cid), cid)
            status, reasons = observed["status"], observed["reasons"]
            if status != "MATCH":
                state.findings.append(Finding("REPLAY_" + status, f"{cid} {', '.join(reasons)}",
                                              status == "MISMATCH"))
            rows.append({"rule_id": key, "case_id": cid, "case_expected": aligned,
                         **observed})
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
               "branch": dict(Counter(r["branch"] for r in replayed)),
               "backend": dict(Counter(r["backend"] for r in replayed)),
               "ui": dict(Counter(r["ui"] for r in replayed)),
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
    lines += ["", "| 用例 | 规则 | 范围 | 用例预期 | 目标分支 | 提示 | 后端 | 观察对账 | 详情 |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in replayed:
        lines.append(f"| {plain(row['case_id'])} | {plain(row['rule_id'])} | {row['check']} | {row['case_expected']} | {row['branch']} | "
                     f"{row['ui']} | {row['backend']} | {row['status']} | {plain(', '.join(row['reasons']))} |")
    lines += ["", "下列规则缺少用例。", ""] if no_case else []
    lines.extend(f"- {plain(key)}" for key in no_case)
    lines += ["", "## 复核清单", ""]
    lines += [f"- {plain(f.code)} {plain(f.message)}" for f in state.findings] or [
        "- 复查原文语义、实际可达性、规则遗漏及现场证据来源。"]
    state.documents["errorcodes.md"] = "\n".join(lines) + "\n"


def stages():
    return [("Error plan", plan), ("Static checks", static_checks),
            ("Observation replay", replay), ("Reconciliation", reconcile)]
