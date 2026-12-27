"""Capture fixed synthetic controls or score saved decisions without running the checker."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.contracts import require
from arl.errorcode_eval import score
from arl.input import load_json

SOURCE = ROOT / "examples/errorcode_eval"


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def capture(control, case, entry, rule):
    """Execute only two fixed fixtures. Keep the actual raise line outside the checker by default."""
    from examples.errorcode_eval.backend import gallery, press
    registry = {"gallery": (gallery, gallery.stow, ("restricted", "frozen", "on_loan")),
                "press": (press, press.print_card, ("wet", "incomplete"))}
    module, action, fields = registry[rule["service"]]
    fault = control.get("fault")
    require(set(control["active"]) <= set(fields), "unknown fixture predicate")
    if fault == "no-run":
        return None, None
    cid = case["id"]
    fields = {k: k in control["active"] for k in fields}
    obj = SimpleNamespace(state="open", **fields)
    subject = "object-" + cid
    before = {"subject": subject, "state": obj.state, "facts": fields}
    fields.pop(control.get("omit_fact"), None)
    obs = {"subject": subject, "case_id": cid, "action": action.__name__,
           "basis": entry["bindings"][cid], "before": before}
    labels = load_json(SOURCE / f"frontend/{rule['service']}.json")
    line = None
    if control.get("local"):
        link = {"subject": subject, "attempt_id": "click-" + cid}
        obs.update(link, channel="frontend")
        obs["ui"] = {**link, "intercepted": True, "message": "展箱暂不可收起"}
        obs["dispatch"] = {**link, "action": action.__name__, "complete": True,
                           "requests": [{"method": "POST"}] if fault == "unexpected-post" else []}
    else:
        link = {"subject": subject, "request_id": "call-" + cid}
        obs.update(link)
        try:
            action(obj)
        except module.Reject as error:
            tb = error.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            require(tb.tb_frame.f_code is action.__code__, "foreign throw site")
            line, code = tb.tb_lineno, str(error)
        else:
            code = None
        if control.get("trace"):
            obs["raise_site"] = {**link, "action": action.__name__, "line": line,
                                 "source_sha": rule["sources"][f"backend/{rule['service']}.py"]}
        if fault == "wrong-code":
            code = "UNRELATED"
        if fault == "drop-code":
            code = None
        if fault != "no-reply":
            obs["reply"] = {**link, "rejected": line is not None, "code": code}
        if case["check"] != "api" and fault != "no-ui":
            message = "错误提示" if fault == "bad-message" else labels.get(code)
            obs["ui"] = {**link, "message": message}
        if fault == "drift":
            obj.state = "unexpected-change"
    obs["after"] = {**link, "state": obj.state, "settled": True}
    return obs, line


def predict(out):
    from arl.runtime import run
    from scripts.index_errorcodes import build
    controls = load_json(SOURCE / "controls.json")
    report = build(SOURCE, out / "index")
    require(len(report["batches"]) == 1 and not report["catalog_issues"], "incomplete evaluation index")
    task = load_json(out / "index/tasks/0001.json")
    run(task, out / "planning")
    plan = {item["rule_id"]: item for item in load_json(out / "planning/check-plan.json")}
    rules = {row["id"]: row for row in task["rules"]}
    lines = {}
    for case in task["generated_cases"]:
        cid, key = case["id"], case["requirement_id"]
        obs, lines[cid] = capture(controls[cid], case, plan[key], rules[key])
        if obs:
            task["observations"].append(obs)
    require(lines.keys() == controls.keys(), "control inventory mismatch")
    save(out / "throw-lines.json", lines)
    save(out / "observations.json", task["observations"])
    result = run(task, out / "checks")
    rows = load_json(out / "checks/replay-checks.json")
    return {"version": "ec-gold-1", "data_origin": "synthetic",
            "gate": result["gate"], "release_ready": result["release_ready"],
            "rules": load_json(out / "checks/static-checks.json"),
            "cases": [{**row, "throw_line": lines[row["case_id"]]} for row in rows]}


def evaluate(out, gold=SOURCE / "gold.json", predictions=None):
    out.mkdir(parents=True, exist_ok=False)
    if predictions is None:
        predictions = out / "predictions.json"
        save(predictions, predict(out))
    # The checker never receives the answer file. Re-scoring needs no execution imports.
    report = score(load_json(gold), load_json(predictions))
    report.update({"gold_sha256": hashlib.sha256(gold.read_bytes()).hexdigest(),
                   "predictions_sha256": hashlib.sha256(predictions.read_bytes()).hexdigest()})
    save(out / "score.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=SOURCE / "gold.json")
    parser.add_argument("--predictions", type=Path, help="score existing decisions without executing sources")
    try:
        result = evaluate(**vars(parser.parse_args()))
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(2, f"evaluation rejected: {error}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
