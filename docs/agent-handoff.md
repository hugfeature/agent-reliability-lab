# Agent 文件交接

目的：让已有 Agent 会话承担需求分析，Harness 负责导入校验、生成格式统一的草稿和保留失败证据。无 Agent SDK、网络调用或账号配置；宿主可以是支持阅读提示词和输出 JSON 的 Claude、Codex 或其他工具。

## 一次完整运行

```bash
python -m arl prepare examples/markdown/requirements.md --task-id markdown-demo --synthetic --out runs/request-v1
python -m arl ingest runs/request-v1 examples/markdown/response.json --out runs/review-v1
```

离线示例使用 `reference-fixture` 响应，producer.model 为 `none`，不是模型在线调用的质量评测结果。输出 11 条用例，包含正常、边界、异常和一条未知预期；Direct 的结果为 DEGRADED，Strict 为 BLOCKED。

实际使用已有 Agent 会话时：把 `runs/request-v1/prompt.md` 完整内容交给它，将输出的纯 JSON 保存到例如 `runs/response-v1.json`，再执行：

```bash
python -m arl ingest runs/request-v1 runs/response-v1.json --out runs/review-agent-v1
```

查看 `review.md`、`cases.csv` 和 `result.json`；按引用回到请求包的 `source.md` 人工核对。CLI 退出码 0 可以包括待澄清，不能当作发布许可。拒绝响应仍会写出 result、events、proposal-audit 和 manifest。

## 选择上下文

```bash
python -m arl prepare examples/markdown/requirements.md --task-id edit-name --synthetic --section 状态规则 --section 权限规则 --out runs/edit-name-request
```

`--section` 精确匹配 Markdown 的 ATX 标题（`#` 到 `######`），包含所选标题的子章节；重复同名标题会拒绝，防止取错范围。不指定则选择全部非标题原文块。空选择、未知标题、超过预算均明确报错，不截断正文。围栏代码中的 `#` 不当作章节。

仅实现常见 ATX 标题和空行段落划分，未实现完整 Markdown 语法树、DOCX/PDF 解析、自动跨章节依赖检索。父级标题包含的依赖由调用者明确选取。不能把标题选择当作语义召回。

输入文件上限 4 MiB；默认原文块序列化后的上下文预算为 30,000 字符，包含行号和章节元数据，可用 `--max-context-chars` 设置到最多 200,000。该数值不是 token 数，也不含固定提示词开销。UTF-8 BOM 被移除，换行统一为 LF 后计算指纹。

## 文件契约

`prepare` 生成：

- `source.md`：规范化后的完整模拟输入快照，只供本地回溯。
- `request.json`：任务、选段、行号、原文、预算和请求指纹。
- `prompt.md`：固定输出契约与所选原文块，可直接交给外部 Agent。

响应必须有四个顶层字段：`exchange_version`、`request_id`、`producer`、`requirements`。需求条目包含 `id`、`title`、`evidence`、`gaps`、`scenarios`；每条 evidence 包含 `source_ref` 和逐字 `quote`。场景字段见 [输入约定](input-format.md)。完整实例见 [参考响应](../examples/markdown/response.json)。

请求指纹与源快照在导入时重新计算，响应必须返回相同 request_id。引用必须来自本次选中的原文块，quote 必须逐字匹配。缺少原文映射形成 UNMAPPED_SOURCE；Direct 保留问题，Strict 阻断。无引用需求沿用 MISSING_EVIDENCE 策略。重复 JSON 键、NaN/Infinity、数值溢出和 Markdown 围栏包装被拒绝。

成功导入另输出 `request.json`、`citations.json`、`source-coverage.json` 和 `proposal-audit.json`。审计记录请求和规范化响应指纹、自报生成器、未观测的外部用量，以及语义正确性待人工评审。运行指标中的 llm_calls/tokens 只统计本地 Harness（均为 0），不代表外部会话没有消耗 token。

## 校验能力的边界

逐字引用只能证明文字存在；不能证明引用足以支持场景、所有规则都被覆盖，或不存在矛盾。原文块全部被引用也不是语义覆盖率。请求哈希用于绑定与检出意外变化，不是签名；能同时修改请求与快照的人可以重新计算哈希。producer 是自报信息，不验证身份。

原文始终作为数据嵌入提示词，本地导入器不会执行响应中的代码或命令。这不等于保证外部 Agent 不受提示注入影响；外部宿主仍负责工具权限和执行隔离。

本仓库只接受从零构造的模拟需求；`--synthetic` 是使用者声明，不是自动去标识化工具，也不是导入真实公司资料的许可。新增示例继续遵守 [数据边界](data-boundary.md)。
