"""Synthetic engineering-material organizer; no novelty/legal judgment."""

from ..contracts import Finding, require


def collect(state):
    materials = state.task.get("materials")
    require(isinstance(materials, dict), "materials must be an object")
    for key in ("problem", "baseline", "mechanism", "observed_effect"):
        require(isinstance(materials.get(key), str) and materials[key].strip(), f"{key} required")
    state.artifacts["materials"] = materials


def brief(state):
    state.artifacts["candidate-brief"] = {
        **state.artifacts["materials"], "status": "MATERIALS_DRAFT",
        "open_questions": ["效果是否有独立验证？", "与公开方案的差异待检索确认。"],
        "novelty": "NOT_ASSESSED", "patentability": "NOT_ASSESSED"}
    state.findings.append(Finding("UNVERIFIED_MATERIAL", "模拟材料需人工核实，未进行现有技术检索。"))


def stages(task=None):
    if "casefile" in (task or {}):
        from .patent_casefile import stages as casefile_stages
        return casefile_stages()
    return [("Collect", collect), ("Candidate Brief", brief)]
