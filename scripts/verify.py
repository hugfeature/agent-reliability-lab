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
              ("patent/materials", "direct", "DEGRADED")]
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
    print("Smoke matrix: 8/8 passed")


if __name__ == "__main__":
    main()
