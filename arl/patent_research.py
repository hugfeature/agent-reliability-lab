"""Offline import of public search records; never certifies a source or patentability."""

import hashlib
import re
from copy import deepcopy
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import Finding, Policy, require
from .domains import patent_casefile
from .input import MAX_INPUT_BYTES, load_json, parse_json
from .report import plain


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def iso_date(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "ISO date required")
    return date.fromisoformat(value)


def validate_record(record, task, digest):
    require(isinstance(record, dict), "search record must be an object")
    require(record.get("schema_version") == "1" and
            record.get("record_type") == "manual_public_patent_search", "unsupported search record")
    require(record.get("candidate_sha256") == digest, "search record belongs to another candidate version")
    require(record.get("candidate_origin") == "synthetic" and
            record.get("evidence_origin") == "public_patent_publications", "invalid evidence origin")
    require(record.get("status") == "EXECUTED_LIMITED", "only limited executed searches can be imported")
    require(record.get("release_ready") is False and record.get("patentability") == "NOT_ASSESSED"
            and record.get("novelty") == "NOT_DETERMINED", "unsupported approval or patentability conclusion")
    searched = iso_date(record.get("searched_on"))
    require(nonempty(record.get("search_method")), "search method required")
    queries = record.get("queries")
    require(isinstance(queries, list) and 1 <= len(queries) <= 100, "1..100 search queries required")
    for query in queries:
        require(isinstance(query, dict) and all(nonempty(query.get(k)) for k in
                ("engine", "query", "outcome")), "query provenance required")
        require(query.get("total_hits") is None or
                (type(query["total_hits"]) is int and query["total_hits"] >= 0), "invalid query count")
    limitations = record.get("limitations")
    require(isinstance(limitations, list) and limitations and all(nonempty(v) for v in limitations),
            "search limitations required")
    facts = {f["id"] for f in task["casefile"]["facts"]}
    results = record.get("results")
    require(isinstance(results, list) and 1 <= len(results) <= 100, "1..100 inspected publications required")
    require(type(record.get("selected_document_count")) is int and
            record["selected_document_count"] == len(results), "selected document count mismatch")
    identifiers, publications = set(), set()
    for row in results:
        require(isinstance(row, dict), "publication must be an object")
        for key in ("id", "publication_number", "title", "url", "evidence_locator", "summary",
                    "comparison_inference", "limits_and_differences"):
            require(nonempty(row.get(key)), f"publication {key} required")
        require(row["id"] not in identifiers and row["publication_number"] not in publications,
                "duplicate publication or id")
        identifiers.add(row["id"])
        publications.add(row["publication_number"])
        require(re.fullmatch(r"[A-Z]{2}\d+[A-Z]\d?", row["publication_number"]), "invalid publication number")
        require(row.get("jurisdiction") == row["publication_number"][:2], "jurisdiction mismatch")
        url = urlsplit(row["url"])
        require(url.scheme == "https" and url.netloc == "patents.google.com" and
                url.path in {f"/patent/{row['publication_number']}/en", f"/patent/{row['publication_number']}/zh"}
                and not url.query and not url.fragment, "publication URL does not match identifier")
        require(iso_date(row.get("publication_date")) <= iso_date(row.get("accessed_on")) <= searched,
                "publication/access/search date order invalid")
        require(row.get("legal_status") == "NOT_VERIFIED", "legal status must remain unverified")
        refs = row.get("fact_ids")
        require(isinstance(refs, list) and refs and all(isinstance(ref, str) and ref in facts for ref in refs)
                and len(set(refs)) == len(refs), "publication needs unique known fact references")
    questions = record.get("open_questions", [])
    require(isinstance(questions, list) and len(questions) <= 100, "invalid research questions")
    for question in questions:
        require(isinstance(question, dict) and nonempty(question.get("question")), "research question required")
        refs = question.get("fact_ids")
        require(isinstance(refs, list) and refs and all(isinstance(ref, str) and ref in facts for ref in refs)
                and len(set(refs)) == len(refs), "question references unknown fact")


def research_artifacts(record):
    rows = [{"document_id": r["id"], "publication_number": r["publication_number"],
             "fact_ids": deepcopy(r["fact_ids"]), "source_url": r["url"],
             "evidence_locator": r["evidence_locator"], "reported_disclosure": r["summary"],
             "comparison_inference": r["comparison_inference"],
             "limits_and_differences": r["limits_and_differences"],
             "status": "PENDING_HUMAN_VERIFICATION"} for r in record["results"]]
    return {"search-record": deepcopy(record),
            "search-import": {"candidate_sha256": record["candidate_sha256"],
                "status": "IMPORTED_LIMITED", "binding_verified": True,
                "source_content_verified": False, "network_calls": 0,
                "selected_document_count": len(rows), "approval_granted": False},
            "prior-art-comparison": {"rows": rows, "novelty": "NOT_ASSESSED",
                "patentability": "NOT_ASSESSED", "scope": "submitter-supplied feature comparisons, not claim equivalence"}}


def run_with_search(task_path, record_path, output, policy=Policy(), *, evidence_path=None):
    # Hash and parse exactly the same bytes. candidate_path inside the record is never opened.
    with Path(task_path).open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    require(len(raw) <= MAX_INPUT_BYTES, "input exceeds byte budget")
    task = parse_json(raw.decode("utf-8-sig"))
    digest = hashlib.sha256(raw).hexdigest()
    expected = {}

    def admission(state):
        require(state.task.get("domain") == "patent" and isinstance(state.task.get("casefile"), dict),
                "search import requires a patent casefile")

    def import_search(state):
        record = load_json(record_path)
        validate_record(record, state.task, digest)
        expected.update(research_artifacts(record))
        if evidence_path is not None:
            from .patent_evidence import verify_bundle
            expected.update(verify_bundle(evidence_path, record))
            audit = expected['source-evidence']
            for ident in audit['missing_document_ids']:
                state.findings.append(Finding('SOURCE_SNAPSHOT_GAP', f'{ident}: 缺少正文快照。'))
            for document in audit['documents']:
                if document['uncited_fact_ids']:
                    state.findings.append(Finding('FEATURE_CITATION_GAP',
                        f"{document['document_id']}: 特征没有定位引文：{document['uncited_fact_ids']}"))
            state.findings.append(Finding('SOURCE_AUTHENTICITY_PENDING',
                '已核对引文与本地快照一致；快照来源真实性、上下文完整性和语义支持仍待人工核验。'))
        state.artifacts.update(deepcopy(expected))
        state.artifacts["search-plan"] = {"status": "EXECUTED_LIMITED",
            "queries": [q["query"] for q in record["queries"]],
            "results": deepcopy(record["results"]), "result_count": len(record["results"]),
            "count_scope": "selected_publications_only", "source_content_verified": False}
        expected["search-plan"] = deepcopy(state.artifacts["search-plan"])
        state.findings.append(Finding("PRIOR_ART_REVIEW_PENDING",
            "已导入有限检索记录；来源正文、特征对照、检索完整性与法律判断仍待人工核验。"))
        mapped = {ref for row in record["results"] for ref in row["fact_ids"]}
        for fact in state.task["casefile"]["facts"]:
            if fact["kind"] in {"mechanism", "difference"} and fact["id"] not in mapped:
                state.findings.append(Finding("FEATURE_COMPARISON_GAP", f"{fact['id']}: 尚无文献特征对照。"))
        for question in record.get("open_questions", []):
            state.findings.append(Finding("RESEARCH_QUESTION", question["question"]))

    def validate(state):
        patent_casefile.validator(state)
        intact = all(state.artifacts.get(k) == v for k, v in expected.items())
        require(intact, "imported research evidence or comparison changed after admission")
        state.artifacts["research-validation"] = {"passed": True, "scope": "binding/structure/preservation only",
                                                   "source_content_verified": False}

    def review(state):
        patent_casefile.reviewer(state)
        rows = state.artifacts["prior-art-comparison"]["rows"]
        lines = ["# 公开文献特征对照（待人工核验）", "",
                 "以下为导入记录中的披露概述和分析，程序只核对结构、候选版本及标识，不证明网页内容真实或结论成立。", ""]
        for row in rows:
            lines += [f"## {plain(row['document_id'])} · {plain(row['publication_number'])}", "",
                      f"候选特征：{plain(row['fact_ids'])}", "",
                      f"来源：{plain(row['source_url'])}", "",
                      f"定位：{plain(row['evidence_locator'])}", "",
                      f"文献披露（导入记载）：{plain(row['reported_disclosure'])}", "",
                      f"关系判断（待核验）：{plain(row['comparison_inference'])}", "",
                      f"差异与缺口：{plain(row['limits_and_differences'])}", ""]
        if "source-evidence" in state.artifacts:
            lines += ["## 本地引文核对", "", "引文匹配不等于来源真实，也不等于支持特征或法律结论。", ""]
            for document in state.artifacts['source-evidence']['documents']:
                lines += [f"### {plain(document['document_id'])} · {plain(document['scope'])}", ""]
                for citation in document['citations']:
                    lines += [f"行 {citation['line_start']}–{citation['line_end']} / 特征 {plain(citation['fact_ids'])}",
                              "", plain(citation['quote']), ""]
        state.documents["prior-art-comparison.md"] = "\n".join(lines)
        actions = [{"id": f"R{i + 1}", "code": f.code, "question": f.message,
                    "status": "OPEN", "resolution_evidence": None} for i, f in enumerate(state.findings)]
        state.artifacts["research-review"] = {"status": "PENDING_HUMAN_REVIEW", "actions": actions,
                                              "release_ready": False}
        state.documents["research-review.md"] = "# 专利深入核对清单\n\n" + "\n".join(
            f"- [ ] {a['id']} · {plain(a['code'])}：{plain(a['question'])}" for a in actions) + "\n"

    pipeline = [("Research Admission", admission)]
    for name, operation in patent_casefile.stages():
        operation = {"Search Plan": import_search, "Disclosure Validator": validate,
                     "Human Review": review}.get(name, operation)
        pipeline.append((name, operation))
    from .runtime import run
    return run(task, output, policy, stages=pipeline, base_dir=Path(task_path).parent)
