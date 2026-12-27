"""Reproducible synthetic load probe. Counts document selection, not model or ERP speed."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arl.contracts import require
from arl.input import load_json
from arl.runtime import write_json
from scripts.index_errorcodes import build
from scripts.run_errorcodes import execute


def benchmark(work, count):
    require(2 <= count <= 5000, "choose 2..5000 small synthetic documents")
    src = work / "sources"
    shutil.copytree(ROOT / "examples/errorcodes", src, ignore=shutil.ignore_patterns("__pycache__"))
    catalog = load_json(src / "catalog.json")
    cases = load_json(src / "cases.json")
    template = (src / "prds/ink.md").read_text(encoding="utf-8")
    for i in range(2, count):
        key = f"INK-{i:05d}"
        (src / f"prds/study{i}.md").write_text(template.replace("INK-01", key), encoding="utf-8")
        catalog["documents"].append({"id": f"study{i}", "module": "studio", "service": "press"})
        cases.append({"id": f"CASE-{i}", "requirement_id": key, "expected": "INK_08"})
    write_json(src / "catalog.json", catalog)
    write_json(src / "cases.json", cases)
    rows = []
    for name, previous in (("cold", None), ("unchanged", "cold"), ("upstream", "unchanged")):
        if name == "upstream":
            facts = load_json(src / "facts.json")
            facts["loan_linked"]["source"] += "，关联记录须为有效版本"
            write_json(src / "facts.json", facts)
        start = monotonic()
        impact = build(src, work / name, previous=work / previous if previous else None,
                       delta=bool(previous))
        result = execute(work / name, work / (name + "-checks"))
        rows.append({"phase": name, "selected": result["rules_selected"],
                     "excluded": result["unchanged_excluded"], "gate": result["gate"],
                     "parsed": impact["parsed"], "parse_hits": impact["parse_hits"],
                     "batches": len(impact["batches"]), "index_seconds": impact["elapsed_seconds"],
                     "total_seconds": round(monotonic() - start, 6)})
        if name == "cold":
            require(result["replay"] == {"NOT_RUN": count}, "not all cases accounted for")
        elif name == "unchanged":
            require(result["gate"] == "NO_CHANGES", "unexpected change")
        else:
            require(impact["selected"] == ["SKY-01"] and impact["parsed"] == 1
                    and result["replay"] == {"NOT_RUN": 1}, "incorrect transitive selection")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=2000)
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(benchmark(Path(temp), parser.parse_args().documents), indent=2))
