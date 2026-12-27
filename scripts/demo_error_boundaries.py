"""Compare synthetic public error codes and observe local rejections in Chromium."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.browser.process import bounded_process
from arl.contracts import require
from arl.input import load_json
from arl.runtime import ToolSession, run, write_json
from examples.errorcode_boundary.backend import rack
from scripts.index_errorcodes import build

SOURCE = ROOT / "examples/errorcode_boundary"
BROWSER = ("intercept", "wrong-message", "leak")
SERVICE = ("mapped", "unknown", "dropped", "missing-field")


def call_service(scenario):
    tray = SimpleNamespace(occupied=True, state="open")
    link = {"subject": "tray-1", "request_id": uuid4().hex}
    before = {"subject": link["subject"], "state": tray.state, "facts": {"occupied": tray.occupied}}
    try:
        rack.seal(tray)
    except rack.Reject as exc:
        internal, public = str(exc), rack.public_code(exc)
    else:
        internal, public = None, None
    reply = {**link, "internal_code": internal, "code": public, "rejected": internal is not None}
    # The UI can still look correct when the wire loses the error field.
    message = load_json(SOURCE / "frontend/rack.json").get(public)
    if scenario == "dropped":
        reply["code"] = None
    elif scenario == "missing-field":
        del reply["code"]
    return {**link, "action": "seal", "before": before, "reply": reply,
            "after": {**link, "state": tray.state, "settled": True},
            "ui": {**link, "message": message}}


def demo(out, scenario="mapped", policy="direct"):
    require(scenario in SERVICE + BROWSER, "unknown scenario")
    out.mkdir(parents=True, exist_ok=False)
    source = SOURCE
    if scenario == "unknown":
        source = out / "without-mapping"
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
        write_json(source / "backend/rack.codes.json", {})
    build(source, out / "index")
    task = load_json(out / "index/tasks/0001.json")
    first = run(task, out / "planning")
    require(first["gate"] == "DEGRADED" and all(
        f["code"] in {"REPLAY_NOT_RUN", "UNRESOLVED_TRANSLATION"} for f in first["findings"]),
        "unexpected planning result")
    entry, = load_json(out / "planning/check-plan.json")
    if scenario in BROWSER:
        rc = bounded_process(["node", str(ROOT / "arl/browser/errorcode_capture.cjs"),
                              str(out.resolve()), scenario], timeout=30)
        require(rc == 0, "browser capture failed, check Node, Playwright and Chromium")
        capture = load_json(out / "capture.json")
    else:
        capture = call_service(scenario)
        write_json(out / "capture.json", capture)
    task["observations"] = [{**capture, "case_id": entry["case_ids"][0], "basis": entry["bindings"][entry["case_ids"][0]]}]
    write_json(out / "observations.json", task["observations"])
    request = {"schema_version": "1", "name": "errorcodes.check", "call_id": "check",
               "arguments": {"task_json": json.dumps(task, ensure_ascii=False), "policy": policy}}
    with ToolSession(out / "session", allowed_tools=["errorcodes.check"]) as session:
        return session.invoke(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", choices=SERVICE + BROWSER, default="mapped")
    parser.add_argument("--policy", choices=["direct", "strict"], default="direct")
    try:
        outcome = demo(**vars(parser.parse_args()))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"boundary demo stopped: {exc}\n")
    result = outcome["result"] or {}
    print(json.dumps({"status": outcome["status"], "gate": result.get("gate"),
                      "checks": result.get("artifacts", {}).get("replay-checks")}))
    return 2 if outcome["status"] != "COMPLETED" or result.get("gate") == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
