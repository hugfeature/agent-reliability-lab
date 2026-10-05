# 执行契约与边界

## 单一 Runtime，策略控制深度

`run(task, output, policy)` 执行领域阶段，统一记录 Admission、阶段 Progress 和最终 Quality 决策。领域函数只读任务、生成结构化产物、添加 Finding，不决定是否可发布。测试设计的七个阶段被 Direct/Strict 共用，不维护两份生成器。

本版 Strict 是最小策略：结构错误和断言失败始终阻断，缺口/缺来源仅在 Strict 下阻断。并未实现完整的冲突消解、来源可信度、业务语义覆盖或完整 Strict 规则集合。不能将 Strict 通过当作业务正确或可以上线。

## 预算与失败

```bash
python -m arl run examples/testcases/normal.json --out runs/bounded --max-steps 2
```

此命令预期阻断，并保留 Scope 与 Context Pack。每次阶段尝试消耗一步，重试也消耗；只有 `TimeoutError` 被视为暂时错误，最多重试 `max_retries` 次。普通异常立即停止。重试前回滚本次阶段对内存产物和 Finding 的修改。

通用阶段耗时预算是阶段之间及阶段返回后检查的合作式预算，不能强制终止任意卡住的 Python 函数。0.3 浏览器适配器额外用可终止子进程实现硬超时；该限制不自动扩展到其他适配器。这里没有自动 Resume 或进程崩溃恢复承诺。

阶段事件追加写入磁盘；结构化产物在正常完成或被 Harness 捕获的失败后写出。进程被杀死时，不保证内存产物保存，事件记录也不是恢复检查点。输出写入失败通过 CLI 退出码 `2` 报告。

本版不调用外部模型；浏览器只操作本地模拟 HTML 并写出证据。内存回滚不能撤销外部副作用。浏览器执行不做自动重试；新适配器有副作用时应先实现范围授权、幂等操作、独立工具超时与副作用证据，再允许重试。未知异常只记录类型，不公开原始异常文本。

## 验证与人工评审

Validator 独立比对输出与 Requirement IR/Coverage Plan，检查数量、唯一编号、字段一致、来源一致、未知标记。该校验能捕捉用例丢失和结果被改写，不能判断输入规则是否真实，也不能证明输入列举的场景已覆盖全部业务。

本版 Reviewer 是人工评审入口，不是另一个模型自动签字。最终所有产物都是 `DRAFT`、`NEEDS_CLARIFICATION` 或 `BLOCKED`，始终 `release_ready=false`。正常退出码 `0` 表示产物流程完成，可以包括 DEGRADED；不能据此自动发布。

## 领域边界

- 测试设计：直接消费显式结构化模拟需求，或通过 Markdown 文件交接导入外部 Agent 的结构化草稿。来源引文核验后复用相同链路；本地没有模型理解或自动补全场景。
- UI：保留旧模拟观察格式，另支持本地模拟 HTML 的真实浏览器执行、截图、DOM 和操作记录。Fast/Reliable 共用执行器，详见 [UI 流程](ui-workflow.md)。
- 专利：结构化模拟材料经过证据核对、候选整理、检索计划、交底草稿、独立保真校验和人工评审；未做实际检索与创造性判断，详见 [专利流程](patent-workflow.md)。

未来适配器沿用 `State → artifacts/findings` 契约；不得由适配器绕过预算或将未知转为确定结果。新能力只有在真实失败驱动下才扩充，当前不另建 Context Runtime。

0.2 的文件交接增加一个 `Proposal Import` 阶段，同样消耗步数预算；正常导入共八个领域阶段。Markdown `prepare` 由独立的字节/字符预算约束。外部 Agent 会话不受本地 Harness 的执行预算控制，也未统计其 token 用量。详见 [文件交接](agent-handoff.md)。
