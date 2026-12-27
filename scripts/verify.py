"""Reproducible smoke matrix; all runs live in an isolated temporary directory."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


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
        for policy, gate in (("direct", "DEGRADED"), ("strict", "BLOCKED")):
            out = Path(temp) / f"patent-search-{policy}"
            process = subprocess.run([sys.executable, "-m", "arl", "run",
                "examples/patent/casefile/complete.json", "--search-record",
                "research/patent/2026-10-05/search-record.json", "--out", str(out),
                "--policy", policy], cwd=ROOT, capture_output=True, text=True)
            if process.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"Patent search {policy}: unexpected exit")
            result = json.loads((out / "result.json").read_text())
            audit = json.loads((out / "search-import.json").read_text())
            if result["gate"] != gate or audit["source_content_verified"] or result["release_ready"]:
                raise RuntimeError(f"Patent search {policy}: incorrect verification claim")
            print(f"PASS patent search import / {policy} -> {gate}")
        for policy, gate in (("direct", "DEGRADED"), ("strict", "BLOCKED")):
            out = Path(temp) / f"patent-evidence-{policy}"
            process = subprocess.run([sys.executable, "-m", "arl", "run",
                "examples/patent/casefile/complete.json", "--search-record",
                "research/patent/2026-10-05/search-record.json", "--source-evidence",
                "research/patent/2026-10-05/evidence/bundle.json", "--out", str(out),
                "--policy", policy], cwd=ROOT, capture_output=True, text=True)
            if process.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"Patent evidence {policy}: unexpected exit")
            result = json.loads((out / "result.json").read_text())
            evidence = json.loads((out / "source-evidence.json").read_text())
            if result["gate"] != gate or evidence["source_authenticity_verified"]:
                raise RuntimeError(f"Patent evidence {policy}: incorrect verification claim")
            print(f"PASS patent source evidence / {policy} -> {gate}")
        for policy, gate in (("direct", "DEGRADED"), ("strict", "BLOCKED")):
            out = Path(temp) / f"managed-patent-{policy}"
            process = subprocess.run([sys.executable, "scripts/demo_patent_search.py", "--out", str(out),
                "--policy", policy], cwd=ROOT, capture_output=True, text=True, timeout=40)
            if process.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"Managed patent {policy}: unexpected exit {process.stderr}")
            result = json.loads((out / "search-import/result.json").read_text())
            from arl.execution import inspect_session
            inspected = inspect_session(out)
            if result['status'] != 'COMPLETED' or result['result']['gate'] != gate or inspected['state'] != 'CLOSED':
                raise RuntimeError('managed patent lifecycle mismatch')
            if not (out / 'search-import/patent-review.docx').exists() or not (out / 'manifest.json').exists():
                raise RuntimeError('managed patent evidence missing')
            print(f"PASS managed patent / {policy} -> COMPLETED / {gate}")
        managed = [('testcases', 'normal', 'direct', 'NEEDS_REVIEW'),
                   ('testcases', 'normal', 'strict', 'NEEDS_REVIEW'),
                   ('testcases', 'gap', 'direct', 'DEGRADED'),
                   ('testcases', 'gap', 'strict', 'BLOCKED'),
                   ('observations', 'pass', None, 'NEEDS_REVIEW'),
                   ('observations', 'failure', None, 'BLOCKED')]
        for index, (domain, fixture, policy, gate) in enumerate(managed):
            out = Path(temp)/f'managed-domain-{index}'
            command = [sys.executable, 'scripts/demo_domain_tools.py', domain, '--fixture', fixture, '--out', str(out)]
            if policy:
                command.extend(['--policy', policy])
            process = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=40)
            ident = 'testcases' if domain == 'testcases' else 'ui-check'
            result = json.loads((out/ident/'result.json').read_text())
            if process.returncode != (2 if gate == 'BLOCKED' else 0) or result['status'] != 'COMPLETED' or result['result']['gate'] != gate:
                raise RuntimeError('managed domain matrix mismatch')
            if inspect_session(out)['state'] != 'CLOSED':
                raise RuntimeError('managed domain did not close')
            print(f'PASS managed {domain} / {fixture} / {policy} -> COMPLETED / {gate}')
        scenarios = [("match", "direct", "NEEDS_REVIEW"), ("wrong-code", "direct", "BLOCKED"),
                     ("returned", "direct", "DEGRADED"), ("returned", "strict", "BLOCKED")]
        for scenario, policy, gate in scenarios:
            out = Path(temp) / f"errors-{scenario}-{policy}"
            proc = subprocess.run([sys.executable, "scripts/demo_errorcodes.py", "--out", str(out),
                                   "--scenario", scenario, "--policy", policy], cwd=ROOT,
                                  capture_output=True, text=True, timeout=40)
            if proc.returncode != (2 if gate == "BLOCKED" else 0):
                raise RuntimeError(f"errorcode CLI failed: {proc.stderr}")
            result = json.loads(proc.stdout)
            if result["status"] != "COMPLETED" or result["gate"] != gate or result["summary"]["live_execution_verified"]:
                raise RuntimeError(f"errorcode gate or verification claim: {scenario}")
            print(f"PASS managed errorcodes / {scenario} / {policy} -> COMPLETED / {gate}")
        evaluation = Path(temp) / "errorcode-evaluation"
        rescored = Path(temp) / "errorcode-rescore"
        records = evaluation / "predictions.json"
        for dest, args in ((evaluation, []), (rescored, ["--predictions", str(records)])):
            proc = subprocess.run([sys.executable, "scripts/evaluate_errorcodes.py", "--out", str(dest), *args],
                                  cwd=ROOT, capture_output=True, text=True, timeout=40)
            if proc.returncode:
                raise RuntimeError(f"errorcode evaluation failed: {proc.stderr or proc.stdout}")
        report = json.loads((evaluation / "score.json").read_text())
        if (not report["passed"] or report["release_ready"] or report["overall"]["overclaims"]
                or report["overall"]["cases"] != 21 or report["overall"]["fault_recall"]["denominator"] != 5
                or (evaluation / "score.json").read_bytes() != (rescored / "score.json").read_bytes()):
            raise RuntimeError("independent errorcode evaluation or replay mismatch")
        print("PASS independent errorcodes / 21 decisions / 5 injected faults / identical offline rescore")
    print("Offline smoke matrix: 17/17 passed (managed tools: 12/12; browser: run scripts/verify_ui.py separately)")


if __name__ == "__main__":
    main()
