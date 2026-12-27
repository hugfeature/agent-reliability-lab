"""Exercise a fixed local service and a linked loan, then verify with errorcodes.check."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.input import load_json
from arl.runtime import ToolSession, run, write_json
from examples.errorcodes.backend import dome
from scripts.index_errorcodes import build

SOURCE = ROOT / "examples/errorcodes"


@dataclass
class Chart:
    id: str
    state: str = "open"
    lens_out: bool = False


@dataclass
class Loan:
    chart_id: str
    issued: int = 1
    returned: int = 0


def exercise(entry, scenario):
    # This allowlist and these imports are fixed. Never execute source snapshot text.
    chart, loan = None, None
    for step in entry["preparation"]:
        if step["prepare"] == "open_chart":
            chart = Chart(uuid4().hex)
        elif step["prepare"] == "issue_lens" and chart:
            loan = Loan(chart.id)
            if scenario == "returned":
                loan.returned = 1
        elif step["prepare"] == "read_balance" and chart and loan:
            chart.lens_out = loan.issued - loan.returned > 0
        else:
            raise ValueError("unsupported preparation or order")
    facts = {"chart_open": chart.state == "open", "loan_linked": loan.chart_id == chart.id,
             "lens_out": chart.lens_out}
    before = {"subject": chart.id, "state": chart.state, "facts": facts,
              "loan": vars(loan)}
    if not all(facts.values()):
        # Do not dispatch an action whose required precondition is false.
        return None, before
    link = {"subject": chart.id, "request_id": uuid4().hex}
    try:
        dome.retire(chart)
    except dome.Reject as exc:
        code = str(exc)
    else:
        code = None
    if scenario == "wrong-code":
        code = "OTHER_99"
    if scenario == "changed-state":
        chart.state = "retired"
    ui = load_json(SOURCE / "frontend/dome.json")
    obs = {**link, "case_id": entry["case_ids"][0], "basis": entry["bindings"][entry["case_ids"][0]],
           "action": "retire", "before": before,
           "reply": {**link, "code": code, "rejected": code is not None},
           "ui": {**link, "message": ui.get(code)},
           "after": {**link, "state": chart.state, "settled": True}}
    return obs, before


def demo(out, scenario="match", policy="direct"):
    out.mkdir(parents=True, exist_ok=False)
    build(SOURCE, out / "index", prd="sky")
    task = load_json(out / "index/tasks/0001.json")
    first = run(task, out / "planning")
    if first["gate"] == "BLOCKED" or any(f["code"] != "REPLAY_NOT_RUN" for f in first["findings"]):
        raise ValueError("unexpected planning findings")
    entry, = load_json(out / "planning/check-plan.json")
    obs, before = exercise(entry, scenario)
    write_json(out / "preparation.json", {"before": before, "dispatched": obs is not None})
    task["observations"] = [obs] if obs else []
    write_json(out / "observations.json", task["observations"])
    request = {"schema_version": "1", "name": "errorcodes.check", "call_id": "check",
               "arguments": {"task_json": json.dumps(task, ensure_ascii=False), "policy": policy}}
    with ToolSession(out / "session", allowed_tools=["errorcodes.check"]) as session:
        return session.invoke(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", default="match",
                        choices=["match", "returned", "wrong-code", "changed-state"])
    parser.add_argument("--policy", default="direct", choices=["direct", "strict"])
    try:
        outcome = demo(**vars(parser.parse_args()))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"demo rejected: {exc}\n")
    result = outcome["result"] or {}
    print(json.dumps({"status": outcome["status"], "gate": result.get("gate"),
                      "summary": result.get("artifacts", {}).get("reconciliation")}))
    return 2 if outcome["status"] != "COMPLETED" or result.get("gate") == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
