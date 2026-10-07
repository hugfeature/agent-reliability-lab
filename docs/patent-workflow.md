# 专利材料到工程交底草稿

本领域先实现材料证据、结构化候选和交底草稿的可验证流程，不依赖模型，也不执行互联网检索。输入必须是从零构造的模拟材料。公司尚未公开的构思不能靠改名进入本仓库。

## 流程与产物

| 阶段 | 做什么 | 产物 |
| --- | --- | --- |
| Material Intake | 验证材料字段、唯一编号、步骤输入输出 | material-index.json |
| Material Evidence | 核对引用和原文，保留证据缺口 | material-evidence.json |
| Candidate | 整理问题、基线、机制、差异、效果和替代方式 | candidate.json |
| Search Plan | 根据显式关键词建立待执行检索表 | search-plan.json |
| Disclosure | 按通用工程结构组织草稿，不补写未知事实 | disclosure.json |
| Disclosure Validator | 独立比较材料原文、状态与引用是否被改变 | disclosure-validation.json |
| Human Review | 输出可读草稿、问题和评审清单 | disclosure.md / review.json |

交底草稿包含：技术问题、现有做法与不足、技术方案与步骤、拟讨论的差异、效果与验证状态、替代实施方式、检索计划和待补材料。机制材料要有明确输入与输出；顺序采用输入材料列表的顺序，不推断未提供的控制流。

## 输入与状态

参考 [完整结构示例](../examples/patent/casefile/complete.json) 与 [效果未知示例](../examples/patent/casefile/gap.json)。完整结构不代表技术内容已经成立。

公共 envelope 的 domain 为 patent。`casefile` 内含 `title`、`sources`、`facts` 和 `keywords`。facts 最多100项，每项有 id/kind/status/text/evidence；机制还需 inputs/outputs。

| 材料 status | 要求与输出标签 |
| --- | --- |
| reported | 材料有此记载；有引用仍不等于独立验证 |
| hypothesis | 明确标为假设、待验证 |
| unknown | text 必须为 null，并给出 question；不编造内容 |

evidence 每项含 source_ref 与逐字 quote；不存在的来源或引文不一致均阻断。reported 无引用形成证据缺口；假设和未知形成待验证问题。缺少问题、基线、机制、差异或效果材料会列出待补项，Direct 仍可输出部分草稿，Strict 阻断。

## 运行

```bash
python -m arl run examples/patent/casefile/complete.json --out runs/patent-complete
python -m arl run examples/patent/casefile/gap.json --out runs/patent-unknown
python -m arl run examples/patent/casefile/complete.json --out runs/patent-strict --policy strict
```

前两条为 DEGRADED、退出码0；最后一条为 BLOCKED、退出码2。均保留供人工检查的草稿。旧版 `materials` 简要格式仍可运行，但不会生成完整交底草稿。

## 尚未执行的工作必须显式保留

未传入检索记录时，检索计划的 status 为 NOT_EXECUTED，结果列表为空，result_count 为 null。检索式只组合显式输入的关键词，没有文献数、相似专利或检索结论。需要后续真实检索与人工比较才能填写。

本版所有候选的 novelty/patentability 均为 NOT_ASSESSED。输入材料中的效果只按“材料记载”“假设”“未知”呈现，不自动推导量化收益。差异段是供讨论的技术重点，不是已确认的法律保护范围；输出是工程交底草稿，不是正式申请文件。

后续统一模型实验可让模型从获准使用的材料中提出结构化 facts，再走此领域契约；模型不会绕过引用核对、独立比较和人工评审。

## 已完成的外部检索示例

2026-10-05已针对模拟候选执行一轮[公开专利初步检索](../research/patent/2026-10-05/README.md)，保存5件选读文献及逐特征比较。此记录含真实公开文献元数据，不是模拟检索结果。现在可通过 `--search-record` 显式导入；自动联网检索尚未实现。详见[检索记录导入与深入评审](patent-research-import.md)。

外部检索观察、来源归一化和逐特征引文对照已接入项目工具入口；契约与示例见[检索适配](patent-search-adapters.md)。使用Word导出时保留草稿状态，技术事实与保护重点仍须通过原材料保全校验。
