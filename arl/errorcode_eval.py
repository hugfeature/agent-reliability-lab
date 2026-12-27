"""Independent scorer. No imports of the rule compiler, runner, or decision code."""
from collections import Counter

from .contracts import require

COLUMNS = ["case_id", "rule_id", "check", "case_expected", "status", "backend", "ui", "branch",
           "reasons", "throw_line", "split"]
POSITIVE = {"ISOLATED", "OBSERVED"}
VERDICTS = {"MATCH", "MISMATCH", "UNVERIFIED", "NOT_RUN", "NOT_READY"}


def by_id(rows, field):
    require(isinstance(rows, list), "expected record list")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get(field), str)
                and row[field].strip(), "record with missing identifier")
        require(row[field] not in result, "duplicate evaluation identifier")
        result[row[field]] = row
    return result


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def measures(expected, actual, exact):
    keys = set(expected)
    faults = {k for k in keys if expected[k]["status"] == "MISMATCH"}
    detected = {k for k in keys & actual.keys() if actual[k]["status"] == "MISMATCH"}
    overclaim = sorted(k for k in keys & actual.keys()
                       if any(actual[k][field] == "MATCH" and expected[k][field] != "MATCH"
                              for field in ("status", "backend", "ui"))
                       or (actual[k]["branch"] in POSITIVE and expected[k]["branch"] not in POSITIVE))
    return {"cases": len(keys), "exact": ratio(len(keys & exact), len(keys)),
            "fault_precision": ratio(len(faults & detected), len(detected)),
            "fault_recall": ratio(len(faults & detected), len(faults)),
            "fault_miss_rate": ratio(len(faults - detected), len(faults)),
            "false_alarms": sorted(detected - faults), "missed_faults": sorted(faults - detected),
            "overclaims": overclaim,
            "statuses": dict(Counter(actual[k]["status"] if k in actual else "MISSING" for k in keys))}


def score(gold, predictions):
    for doc in (gold, predictions):
        require(isinstance(doc, dict) and doc.get("data_origin") == "synthetic"
                and doc.get("version") == "ec-gold-1", "unsupported evaluation format")
    require(gold.get("gate") in ("NEEDS_REVIEW", "DEGRADED", "BLOCKED"), "missing expected gate")
    require(gold.get("columns") == COLUMNS and isinstance(gold.get("cases"), list)
            and gold["cases"] and isinstance(gold.get("rules"), dict) and gold["rules"],
            "missing gold inventory")
    require(all(isinstance(row, list) and len(row) == len(COLUMNS) for row in gold["cases"]),
            "invalid gold row")
    expected = by_id([dict(zip(COLUMNS, row)) for row in gold["cases"]], "case_id")
    static = by_id(predictions.get("rules"), "rule_id")
    actual = by_id(predictions.get("cases"), "case_id")
    for row in [*expected.values(), *actual.values()]:
        require(set(COLUMNS[:-1]) <= row.keys() and row["status"] in VERDICTS
                and row["case_expected"] in ("MATCH", "UNKNOWN", "MISMATCH")
                and row["check"] in ("api", "ui", "both")
                and isinstance(row["reasons"], list) and all(isinstance(r, str) for r in row["reasons"])
                and isinstance(row["branch"], str) and isinstance(row["rule_id"], str)
                and (row["throw_line"] is None or type(row["throw_line"]) is int and row["throw_line"] > 0),
                "incomplete evaluation row")
    require(all(e["rule_id"] in gold["rules"] and isinstance(e["split"], str)
                and e["split"] for e in expected.values()), "unbound gold case")
    differences = {}
    for key in sorted(actual.keys() & expected.keys()):
        diff = {f: {"expected": expected[key][f], "actual": actual[key][f]}
                for f in COLUMNS[1:-1] if actual[key][f] != expected[key][f]}
        if diff:
            differences[key] = diff
    rules = gold["rules"]
    bad_rules = sorted(k for k in rules.keys() | static.keys()
                       if k not in rules or k not in static or rules[k] != static[k].get("status"))
    exact = (actual.keys() & expected.keys()) - differences.keys()
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    gate_ok = predictions.get("gate") == gold["gate"] and predictions.get("release_ready") is False
    clean = gate_ok and not (bad_rules or differences or missing or extra)
    return {"passed": clean, "gate_ok": gate_ok, "release_ready": False, "synthetic": True,
            "rule_coverage": ratio(len(rules.keys() & static.keys()), len(rules)),
            "rule_differences": bad_rules, "missing": missing, "extra": extra,
            "differences": differences, "overall": measures(expected, actual, exact),
            "splits": {s: measures({k: r for k, r in expected.items() if r["split"] == s},
                                   actual, exact) for s in sorted({r["split"] for r in expected.values()})}}
