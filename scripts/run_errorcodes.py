"""Run indexed batches in the shared offline Harness, optionally reusing intact shards."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arl.contracts import Policy, require
from arl.domains.errorcodes import observation_ids, unique
from arl.input import load_json, parse_json, read_text
from arl.runtime import run, write_json
from arl.errorcode_sources import FORMAT, MAX_TOTAL, digest


def reuse(directory, task, policy):
    """Only reuse complete, matching offline decisions. Always retain their original gate."""
    if not directory:
        return None
    try:
        hashes = load_json(directory / "manifest.json")["files"]
        for name in ("result.json", "check-input.json", "reconciliation.json", "check-plan.json",
                     "static-checks.json", "replay-checks.json", "errorcodes.md"):
            path = directory / name
            if (not path.is_file() or path.is_symlink() or path.stat().st_size > 16 * 1024 * 1024
                    or hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]):
                return None
        result = load_json(directory / "result.json")
        if (load_json(directory / "reconciliation.json")["format"] != FORMAT
                or result["policy"] != asdict(policy) or result["gate"] not in {"NEEDS_REVIEW", "DEGRADED", "BLOCKED"}
                or digest(load_json(directory / "check-input.json")) != digest(task)):
            return None
        return result
    except (OSError, KeyError, ValueError, TypeError):
        return None


def execute(index, out, *, policy="direct", observations=None, resume_from=None):
    policy = Policy(policy)
    impact = load_json(index / "impact.json")
    snapshot = read_text(index / "index.json", MAX_TOTAL * 4)
    require(hashlib.sha256(snapshot.encode()).hexdigest() == impact["index_sha256"],
            "index checksum mismatch")
    inventory = parse_json(snapshot)
    require(inventory["format"] == FORMAT, "rebuild index after version change")
    scope = sorted(k for k, labels in inventory["coverage"].items()
                   if all(labels[f] == v for f, v in impact["scope"].items()))
    require(scope == inventory["scope_keys"], "scope differs from source inventory")
    changed = set(impact["changed"] + impact["added"] + impact["new_in_scope"])
    require(impact["selected"] == [k for k in scope if not impact["delta"] or k in changed]
            and len(scope) == impact["in_scope"], "incomplete selection")
    evidence = unique(load_json(observations) if observations else [], "case_id")
    planned = [key for batch in impact["batches"] for key in batch["rules"]]
    require(planned == impact["selected"] and len(planned) == len(set(planned)),
            "batch inventory differs from selection")
    require(len(planned) + impact["unchanged_excluded"] == impact["in_scope"],
            "selection count mismatch")
    out.mkdir(parents=True, exist_ok=False)
    results, totals, seen, requests = [], Counter(), set(), set()
    static, missing = Counter(), []
    channels = {"backend": Counter(), "ui": Counter(), "branch": Counter()}
    for i, batch in enumerate(impact["batches"], 1):
        name = f"{i:04d}"
        require(batch["file"] == f"tasks/{name}.json", "unexpected task path")
        path = (index / batch["file"]).resolve(strict=True)
        require(path.is_relative_to(index.resolve()), "external task path")
        text = read_text(path)
        require(hashlib.sha256(text.encode()).hexdigest() == batch["sha256"], "task checksum mismatch")
        task = parse_json(text)
        require(task["domain"] == "errorcodes" and task["data_origin"] == "synthetic"
                and [r["id"] for r in task["rules"]] == batch["rules"]
                and task["catalog_issues"] == impact["catalog_issues"], "batch contents disagree")
        ids = unique(task["generated_cases"], "id").keys()
        require(seen.isdisjoint(ids), "case reused across batches")
        seen.update(ids)
        task["observations"] = [evidence[k] for k in ids if k in evidence]
        calls = observation_ids(task["observations"])
        require(requests.isdisjoint(calls), "observation reused across batches")
        requests.update(calls)
        prior = resume_from / name if resume_from else None
        result = reuse(prior, task, policy)
        reused = result is not None
        directory = prior if reused else out / name
        if not reused:
            result = run(task, directory, policy)
        summary_file = directory / "reconciliation.json"
        if summary_file.exists():
            summary = load_json(summary_file)
            totals.update(summary["replay"])
            for key in channels:
                channels[key].update(summary[key])
            static.update(summary["static"])
            missing.extend(summary["missing_cases_for"])
        results.append({"batch": name, "gate": result["gate"], "reused": reused,
                        "evidence": str(directory), "run_id": result["run_id"]})
    require(evidence.keys() <= seen, "observations outside selected cases")
    gates = Counter(row["gate"] for row in results)
    if (impact["catalog_issues"] or gates["BLOCKED"] or sum(totals.values()) != len(seen)
            or sum(static.values()) != len(planned)):
        gate = "BLOCKED"
    elif not results:
        gate = "NO_CHANGES"
    else:
        gate = "DEGRADED" if gates["DEGRADED"] else "NEEDS_REVIEW"
    report = {"gate": gate, "release_ready": False, "in_scope": impact["in_scope"],
              "rules_selected": len(planned), "unchanged_excluded": impact["unchanged_excluded"],
              "catalog_issues": impact["catalog_issues"], "cases": len(seen), "replay": dict(totals),
              **channels, "static": dict(static), "missing_cases_for": missing,
              "batch_gates": dict(gates), "batches": results}
    write_json(out / "batch-summary.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--observations", type=Path)
    parser.add_argument("--resume-from", type=Path)
    parser.add_argument("--policy", choices=["direct", "strict"], default="direct")
    try:
        report = execute(**vars(parser.parse_args()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"batch rejected: {exc}\n")
    print(json.dumps({k: v for k, v in report.items() if k != "batches"}))
    return 2 if report["gate"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
