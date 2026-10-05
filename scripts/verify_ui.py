"""Real browser smoke tests. Missing dependencies fail; no simulated fallback."""

import json
import argparse
from contextlib import nullcontext
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="preserve browser evidence in a new directory")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
    scenarios = [("pass", "NEEDS_REVIEW", {"passed": 2, "failed": 0, "skipped": 0}),
                 ("bug-fast", "BLOCKED", {"passed": 1, "failed": 1, "skipped": 0}),
                 ("bug-reliable", "BLOCKED", {"passed": 0, "failed": 1, "skipped": 1})]
    context = nullcontext(args.out) if args.out else tempfile.TemporaryDirectory()
    with context as temp:
        for fixture, gate, expected in scenarios:
            output = Path(temp) / fixture
            process = subprocess.run([sys.executable, "-m", "arl", "run",
                f"examples/ui/browser/{fixture}.json", "--out", str(output)], cwd=ROOT,
                text=True, capture_output=True, timeout=45)
            result = json.loads((output / "result.json").read_text())
            summary_path = output / "ui-summary.json"
            if not summary_path.exists():
                raise RuntimeError(f"Browser did not complete: {result['findings']}")
            summary = json.loads(summary_path.read_text())
            if result["gate"] != gate or any(summary[k] != v for k, v in expected.items()):
                raise RuntimeError(f"{fixture}: unexpected result {result} / {summary}")
            if process.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"{fixture}: unexpected exit code")
            manifest = json.loads((output / "manifest.json").read_text())["files"]
            if not any(name.endswith("trace.zip") for name in manifest):
                raise RuntimeError("Browser evidence missing from manifest")
            print(f"PASS browser {fixture}: {summary}")
    print("Real browser matrix: 3/3 passed")


if __name__ == "__main__":
    main()
