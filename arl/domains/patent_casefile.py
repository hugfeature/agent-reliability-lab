"""Traceable synthetic engineering materials → candidate → disclosure draft."""

from copy import deepcopy

from ..contracts import Finding, require
from ..report import plain

KINDS = {"problem", "baseline", "mechanism", "difference", "effect", "alternative"}
LABELS = {"problem": "技术问题", "baseline": "现有做法与不足", "mechanism": "技术方案与实施步骤",
          "difference": "拟讨论的差异与保护重点", "effect": "效果与验证状态", "alternative": "替代实施方式"}


def intake(state):
    casefile = state.task.get("casefile")
    require(isinstance(casefile, dict), "patent casefile required")
    require(isinstance(casefile.get("title"), str) and casefile["title"].strip(), "candidate title required")
    sources = casefile.get("sources")
    require(isinstance(sources, dict) and bool(sources)
            and all(isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
                    for k, v in sources.items()), "material sources required")
    facts = casefile.get("facts")
    require(isinstance(facts, list) and 1 <= len(facts) <= 100, "1..100 material facts required")
    ids = []
    for fact in facts:
        require(isinstance(fact, dict), "fact must be an object")
        require(isinstance(fact.get("id"), str) and fact["id"].strip(), "fact id required")
        ids.append(fact["id"])
        require(fact.get("kind") in KINDS, "unsupported material kind")
        require(fact.get("status") in {"reported", "hypothesis", "unknown"}, "invalid material status")
        if fact["status"] == "unknown":
            require(fact.get("text") is None and isinstance(fact.get("question"), str)
                    and fact["question"].strip(), "unknown material needs null text and an explicit question")
        else:
            require(isinstance(fact.get("text"), str) and fact["text"].strip(), "material text required")
        require(isinstance(fact.get("evidence"), list), "evidence list required")
        if fact["kind"] == "mechanism" and fact["status"] != "unknown":
            for key in ("inputs", "outputs"):
                require(isinstance(fact.get(key), list) and bool(fact[key])
                        and all(isinstance(v, str) and v.strip() for v in fact[key]),
                        "mechanism requires explicit inputs and outputs")
    require(len(ids) == len(set(ids)), "duplicate fact ids")
    keywords = casefile.get("keywords", [])
    require(isinstance(keywords, list) and len(keywords) <= 12
            and all(isinstance(k, str) and k.strip() for k in keywords), "invalid search keywords")
    state.artifacts["material-index"] = deepcopy(casefile)


def evidence(state):
    casefile = state.artifacts["material-index"]
    citations, used = [], set()
    for fact in casefile["facts"]:
        for citation in fact["evidence"]:
            require(isinstance(citation, dict) and set(citation) == {"source_ref", "quote"}, "invalid material citation")
            ref, quote = citation["source_ref"], citation["quote"]
            require(isinstance(ref, str) and ref in casefile["sources"], "unknown material source")
            require(isinstance(quote, str) and quote.strip() and quote in casefile["sources"][ref],
                    "material quotation differs from source")
            used.add(ref)
            citations.append({"fact_id": fact["id"], **citation})
        if fact["status"] == "reported" and not fact["evidence"]:
            state.findings.append(Finding("MATERIAL_EVIDENCE_GAP", f"{fact['id']}: reported material lacks evidence"))
        if fact["status"] == "hypothesis":
            state.findings.append(Finding("MATERIAL_HYPOTHESIS", f"{fact['id']}: hypothesis is not a verified fact"))
        if fact["status"] == "unknown":
            state.findings.append(Finding("MATERIAL_UNKNOWN", f"{fact['id']}: {fact['question']}"))
    state.artifacts["material-evidence"] = {"citations": citations,
        "unreferenced_sources": sorted(set(casefile["sources"]) - used),
        "meaning_verified": False}


def candidate(state):
    casefile = state.artifacts["material-index"]
    groups = {kind: [deepcopy(f) for f in casefile["facts"] if f["kind"] == kind] for kind in LABELS}
    for kind in ("problem", "baseline", "mechanism", "difference", "effect"):
        if not groups[kind]:
            state.findings.append(Finding("REQUIRED_MATERIAL_GAP", f"缺少{LABELS[kind]}材料。"))
    state.artifacts["candidate"] = {"title": casefile["title"], "groups": groups,
        "status": "DRAFT_FOR_REVIEW", "novelty": "NOT_ASSESSED", "patentability": "NOT_ASSESSED",
        "technical_effect_independently_verified": False}


def search_plan(state):
    terms = state.artifacts["material-index"].get("keywords", [])
    queries = [" ".join(terms[i:i + 2]) for i in range(0, len(terms), 2)]
    state.artifacts["search-plan"] = {"status": "NOT_EXECUTED", "queries": queries,
        "comparison_dimensions": ["技术问题", "结构与步骤", "输入输出约束", "技术效果"],
        "results": [], "result_count": None,
        "record_fields": ["检索渠道", "检索日期", "检索式", "文献标识或链接", "相似点", "差异点", "待核实项"]}
    state.findings.append(Finding("PRIOR_ART_SEARCH_PENDING", "尚未开展公开技术与专利检索；不能据此判断新颖性或创造性。"))


def disclosure(state):
    candidate_data = state.artifacts["candidate"]
    state.artifacts["disclosure"] = {"title": candidate_data["title"],
        "status": "ENGINEERING_DISCLOSURE_DRAFT", "source_fact_ids": [], "sections": [],
        "novelty": "NOT_ASSESSED", "patentability": "NOT_ASSESSED"}
    for kind, title in LABELS.items():
        facts = deepcopy(candidate_data["groups"][kind])
        state.artifacts["disclosure"]["sections"].append({"kind": kind, "title": title, "facts": facts})
        state.artifacts["disclosure"]["source_fact_ids"].extend(f["id"] for f in facts)


def validator(state):
    document = state.artifacts["disclosure"]
    originals = {f["id"]: f for f in state.artifacts["material-index"]["facts"]}
    generated = [f for s in document["sections"] for f in s["facts"]]
    issues = []
    if sorted(f["id"] for f in generated) != sorted(originals):
        issues.append("disclosure material coverage mismatch")
    if any(f != originals.get(f["id"]) for f in generated):
        issues.append("disclosure changed a material fact or its evidence/status")
    if document["novelty"] != "NOT_ASSESSED" or document["patentability"] != "NOT_ASSESSED":
        issues.append("unsupported patentability conclusion")
    for issue in issues:
        state.findings.append(Finding("INVALID_DISCLOSURE", issue, True))
    state.artifacts["disclosure-validation"] = {"passed": not issues, "issues": issues,
        "material_count": len(originals), "disclosure_fact_count": len(generated),
        "scope": "fact/evidence preservation only; no technical or legal judgment"}


def reviewer(state):
    document = state.artifacts["disclosure"]
    lines = [f"# {plain(document['title'])}", "", "工程交底草稿 · 仅含模拟材料", "",
        "材料记载、假设和未知分别标注；尚未完成独立技术验证。检索状态见下文。", ""]
    status_labels = {"reported": "材料记载，未独立验证", "hypothesis": "假设，待验证", "unknown": "未知，待澄清"}
    for section in document["sections"]:
        lines += [f"## {section['title']}", ""]
        if not section["facts"]:
            lines += ["待补充材料。", ""]
        for fact in section["facts"]:
            lines += [f"### {plain(fact['id'])} · {status_labels[fact['status']]}", "",
                      plain(fact["question"] if fact["status"] == "unknown" else fact["text"]), ""]
            if fact["kind"] == "mechanism" and fact["status"] != "unknown":
                lines += [f"输入：{plain(fact['inputs'])}", "", f"输出：{plain(fact['outputs'])}", ""]
            for citation in fact["evidence"]:
                lines += [f"来源 {plain(citation['source_ref'])}：{plain(citation['quote'])}", ""]
    imported = state.artifacts["search-plan"]["status"] == "EXECUTED_LIMITED"
    lines += ["## 公开检索（已导入有限记录，待核验）" if imported else "## 检索计划（未执行）", ""]
    if imported:
        lines += ["已导入的公开文献与模拟材料分开保存。详见 prior-art-comparison.md；来源正文与分析尚未独立核验。", ""]
    lines += [f"- {plain(q)}" for q in state.artifacts["search-plan"]["queries"]] or ["待补充检索关键词。"]
    lines += ["", "## 人工评审与待补材料", ""]
    lines += [f"- {plain(f.message)}" for f in state.findings]
    lines += ["", "新颖性、创造性、保护范围与可专利性均未作结论。本文件不是可直接提交的正式申请文件。", ""]
    state.documents["disclosure.md"] = "\n".join(lines)
    state.artifacts["review"] = {"status": "PENDING_HUMAN_REVIEW", "auto_approved": False,
        "questions": [f.message for f in state.findings],
        "checklist": ["材料是否可追溯且有权使用？", "输入、步骤和输出是否足以复现？",
                      "差异是否只是设想，效果是否有独立数据？", "公开检索记录是否齐全？"]}


def stages():
    return [("Material Intake", intake), ("Material Evidence", evidence), ("Candidate", candidate),
            ("Search Plan", search_plan), ("Disclosure", disclosure),
            ("Disclosure Validator", validator), ("Human Review", reviewer)]
