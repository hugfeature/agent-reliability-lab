# 策略边界

测试用例已有 Direct/Strict 两种策略；UI 另有 Fast/Reliable 两种领域执行策略。二者不按名称强行合并，也不复制 Runtime。

## 测试用例：Direct / Strict

通过 CLI `--policy direct` 或 `--policy strict` 选择，默认 Direct。

| 情形 | Direct | Strict |
| --- | --- | --- |
| 有明确规则、结构有效 | NEEDS_REVIEW / DRAFT | NEEDS_REVIEW / DRAFT |
| 预期未知或需求存在缺口 | DEGRADED / NEEDS_CLARIFICATION | BLOCKED |
| 需求缺少来源 | DEGRADED | BLOCKED |
| 原文块未映射（Agent 回填） | DEGRADED | BLOCKED |
| 引用不存在、引文伪造、结构错误 | BLOCKED | BLOCKED |
| 用例输出与 IR 不一致 | BLOCKED | BLOCKED |
| 自动发布 | 始终不允许 | 始终不允许 |

两者共用 Scope → Context Pack → Requirement IR → Coverage Plan → Cases → Validator → Reviewer；通过改变对 Finding 的处理决定 Gate。Strict 阻断时仍保留已生成的草稿证据，不能把这些产物当作已通过。

```bash
python -m arl run examples/testcases/gap.json --out runs/direct-example --policy direct
python -m arl run examples/testcases/gap.json --out runs/strict-example --policy strict
```

前者退出0并保留待澄清，后者退出2。Strict 当前只有已编码的结构、缺口和来源一致性校验，没有完整的冲突识别、来源可信度判断或业务语义覆盖证明。

## UI：Fast / Reliable

通过任务 JSON 的 `execution_policy` 选择，默认 Reliable。Fast 允许 CSS 定位并尽可能收集后续证据；Reliable 要求 test_id/role/label，首次失败后停止后续用例并标为 SKIPPED。两者对失败的最终 Gate 都是 BLOCKED。

UI 仍处在通用 Direct/Strict Gate 内。Fast 不等于忽略断言，Reliable 也不等于已实现恢复、续跑或自动修复；详见 [UI 流程](ui-workflow.md)。

## 专利材料：沿用通用缺口策略

Direct 可交付带明确待补项的工程交底草稿，Strict 阻断未解决材料与检索问题。当前不执行专利检索，所以新 casefile 流程保留 PRIOR_ART_SEARCH_PENDING，Strict 不会自动通过。没有独立编造一套“专利 Fast/Reliable”策略，也不从草稿状态推导可专利性。
