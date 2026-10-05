"""Readable review artifact; source text is escaped, never rendered as HTML."""

import html
import json
import re


def plain(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    value = html.escape(value).replace("\r", " ").replace("\n", " ")
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~\-])", r"\\\1", value)


def review_markdown(result, artifacts):
    lines = ["# 人工评审草稿", "", f"任务：{plain(result['task_id'])}", "",
             f"Gate：{result['gate']}；草稿状态：{result['draft_status']}。", "",
             "该结果未获人工批准，不能据此自动发布。", "", "## 待处理问题", ""]
    findings = result["findings"]
    lines.extend([f"- {plain(f['code'])}：{plain(f['message'])}" for f in findings]
                 or ["结构校验未发现问题；业务规则与覆盖完整性仍需人工核对。"])
    if "source-coverage" in artifacts:
        coverage = artifacts["source-coverage"]
        mapped = sum(row["status"] == "REFERENCED" for row in coverage)
        lines += ["", f"原文块引用：{mapped}/{len(coverage)}（引用数量不代表语义覆盖率）。"]
    for case in artifacts.get("cases", []):
        lines += ["", f"## {plain(case['id'])} {plain(case['title'])}", "",
                  f"等级：{plain(case['priority'])}；状态：{plain(case['status'])}", "",
                  f"需求：{plain(case['requirement_id'])}", "",
                  f"前置：{plain(case['preconditions'])}", "",
                  f"数据：{plain(case['data'])}", "", "步骤：", ""]
        lines.extend(f"{i}. {plain(step)}" for i, step in enumerate(case["steps"], 1))
        expected = case["expected"] if case["expected"] is not None else "待澄清（原文未给出确定结果）"
        lines += ["", f"预期：{plain(expected)}", "", f"来源：{plain(case['source_refs'])}"]
    return "\n".join(lines) + "\n"
