"""Reproducible smoke matrix; all runs live in an isolated temporary directory."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                   cwd=ROOT, check=True)
    matrix = [("testcases/normal", "direct", "NEEDS_REVIEW"),
              ("testcases/cross-section", "direct", "NEEDS_REVIEW"),
              ("testcases/gap", "direct", "DEGRADED"),
              ("testcases/normal", "strict", "NEEDS_REVIEW"),
              ("testcases/gap", "strict", "BLOCKED"),
              ("ui/pass", "direct", "NEEDS_REVIEW"),
              ("ui/failure", "direct", "BLOCKED"),
              ("patent/materials", "direct", "DEGRADED"),
              ("patent/casefile/complete", "direct", "DEGRADED"),
              ("patent/casefile/gap", "direct", "DEGRADED"),
              ("patent/casefile/complete", "strict", "BLOCKED")]
    with tempfile.TemporaryDirectory() as temp:
        for index, (fixture, policy, gate) in enumerate(matrix):
            out = Path(temp) / str(index)
            result = subprocess.run([sys.executable, "-m", "arl", "run",
                f"examples/{fixture}.json", "--out", str(out), "--policy", policy],
                cwd=ROOT, capture_output=True, text=True)
            expected_exit = 2 if gate == "BLOCKED" else 0
            if result.returncode != expected_exit:
                raise RuntimeError(f"{fixture}: unexpected exit {result.returncode}")
            evidence = json.loads((out / "result.json").read_text())
            if evidence["gate"] != gate or evidence["release_ready"]:
                raise RuntimeError(f"{fixture}: incorrect gate")
            print(f"PASS {fixture} / {policy} -> {gate}")
        request = Path(temp) / "request"
        subprocess.run([sys.executable, "-m", "arl", "prepare", "examples/markdown/requirements.md",
            "--task-id", "markdown-demo", "--synthetic", "--out", str(request)], cwd=ROOT, check=True)
        for policy, gate in (("direct", "DEGRADED"), ("strict", "BLOCKED")):
            out = Path(temp) / f"import-{policy}"
            process = subprocess.run([sys.executable, "-m", "arl", "ingest", str(request),
                "examples/markdown/response.json", "--out", str(out), "--policy", policy],
                cwd=ROOT, capture_output=True, text=True)
            expected_exit = 2 if gate == "BLOCKED" else 0
            if process.returncode != expected_exit:
                raise RuntimeError(f"Markdown {policy}: unexpected exit {process.returncode}")
            result = json.loads((out / "result.json").read_text())
            cases = json.loads((out / "cases.json").read_text())
            if result["gate"] != gate or len(cases) != 11 or not (out / "review.md").exists():
                raise RuntimeError(f"Markdown {policy}: incorrect output")
            print(f"PASS Markdown handoff / {policy} -> {gate}, 11 cases")
    print("Offline smoke matrix: 13/13 passed (browser: run scripts/verify_ui.py separately)")


if __name__ == "__main__":
    main()
