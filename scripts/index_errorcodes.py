"""Prepare small offline error-check tasks from an independently synthetic catalog."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.contracts import require
from arl.errorcode_sources import MAX_TOTAL, read_catalog, task_for
from arl.input import MAX_INPUT_BYTES, load_json, parse_json, read_text
from arl.runtime import write_json


def build(source, out, *, previous=None, delta=False, batch_size=50, **filters):
    start = monotonic()
    require(1 <= batch_size <= 200, "batch size must be 1..200")
    require(not delta or previous is not None, "delta requires a previous index")
    require(set(filters) <= {"prd", "module", "service"}, "invalid scope")
    old = None
    if previous:
        text = read_text(previous / "index.json", MAX_TOTAL * 4)
        require(hashlib.sha256(text.encode()).hexdigest() == load_json(previous / "impact.json")["index_sha256"],
                "previous index integrity mismatch")
        old = parse_json(text)
    index, impact, rules, facts, cases = read_catalog(source, old)
    filters = {k: v for k, v in filters.items() if v is not None}
    scope = sorted(k for k, r in rules.items() if all(r[f] == v for f, v in filters.items()))
    index["scope_keys"] = scope
    prior_scope = set(old.get("scope_keys", ())) if old else set()
    impact["new_in_scope"] = sorted(set(scope) - prior_scope)
    changed = set(impact["changed"] + impact["added"] + impact["new_in_scope"])
    selected = [k for k in scope if not delta or k in changed]
    impact.update({"scope": filters, "in_scope": len(scope), "delta": delta,
                   "selected": selected, "unchanged_excluded": len(scope) - len(selected),
                   "batches": [], "release_ready": False})
    issues = impact["catalog_issues"]
    issues.extend(f"REMOVED_RULE {key}" for key in impact["removed"])
    if not scope:
        issues.append("EMPTY_SCOPE")
    out.mkdir(parents=True, exist_ok=False)
    (out / "tasks").mkdir()
    for start_at in range(0, len(selected), batch_size):
        keys = selected[start_at:start_at + batch_size]
        name = f"{len(impact['batches']) + 1:04d}"
        task = task_for(rules, facts, cases, keys, issues, "error-" + name)
        raw = json.dumps(task, ensure_ascii=False, indent=2) + "\n"
        require(len(raw.encode()) <= MAX_INPUT_BYTES, "task too large, reduce --batch-size")
        (out / "tasks" / f"{name}.json").write_bytes(raw.encode())
        impact["batches"].append({"file": f"tasks/{name}.json", "rules": keys,
                                  "sha256": hashlib.sha256(raw.encode()).hexdigest()})
    write_json(out / "index.json", index)
    text = read_text(out / "index.json", MAX_TOTAL * 4)
    impact["index_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    impact["elapsed_seconds"] = round(monotonic() - start, 6)
    write_json(out / "impact.json", impact)
    return impact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--delta", action="store_true")
    parser.add_argument("--batch-size", type=int, default=50)
    for key in ("prd", "module", "service"):
        parser.add_argument("--" + key)
    try:
        report = build(**vars(parser.parse_args()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"index rejected: {exc}\n")
    print(json.dumps({k: report[k] for k in ("documents", "parse_hits", "parsed", "in_scope",
        "unchanged_excluded", "catalog_issues", "elapsed_seconds")} | {"batches": len(report["batches"])}))
    return 2 if report["catalog_issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
