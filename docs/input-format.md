# 模拟输入约定

输入为 UTF-8 JSON，公共字段：

| 字段 | 约定 |
| --- | --- |
| `schema_version` | 字符串 `"1"` |
| `task_id` | 非空任务标识 |
| `domain` | `testcases` / `errorcodes` / `ui` / `patent` |
| `data_origin` | 必须为 `synthetic`，仅表示声明，不是自动脱敏保证 |

## 测试设计

以 [normal.json](../examples/testcases/normal.json) 为起点：

- `scope`：本次选择的需求 ID，不能不存在或重复。
- `sources`：`source_ref → 模拟规则原文` 映射；本版来源是输入内的稳定引用键，不读取真实文件或 URL。
- `requirements`：需求列表，每项有唯一 `id`、`title`、`source_refs`、`scenarios` 和可选 `gaps`。
- `scenarios`：每项有 `title`、`kind`（normal/exception/boundary）、`preconditions`（字符串列表）、`data`（字段到值映射）、`steps`（非空字符串列表）和 `expected`（非空字符串或 null）。

未知预期明确写 `null`；未解决业务问题在 `gaps` 写为问题。不要用编造的确定预期替代缺口。缺少来源会被记录，引用不存在的来源属于结构错误并阻断。只有 scope 选中的需求进入 Context Pack。

[cross-section.json](../examples/testcases/cross-section.json) 展示状态和权限规则的双来源；[gap.json](../examples/testcases/gap.json) 展示重复名称规则缺失。三种情形均为模拟，不代表任何真实项目的行为。

## 错误码检查

[输入契约与完整示例](errorcode-workflow.md)说明如何把模拟文档、代码和已生成用例编译成独立分片。每份分片有 `rules`、`facts`、`generated_cases`、`catalog_issues` 和 `observations`。回执可为空，未提供时保留未执行状态。

## UI 与专利材料

UI 的 `observations` 为 locator 到模拟观察值的映射；`checks` 每项包含 `id`、`locator`、`expected`。缺失观察不能被当作观察值为 null。通过与失败分别见 [pass.json](../examples/ui/pass.json)、[failure.json](../examples/ui/failure.json)。

专利的 `materials` 包含非空文本 `problem`、`baseline`、`mechanism`、`observed_effect`，见 [materials.json](../examples/patent/materials.json)。输出明确保持效果未经验证、可专利性未评估。

输入来源声明不能识别商业秘密、专有规则或个人数据。进入本仓库前必须人工检查，具体见 [数据边界](data-boundary.md)。

Markdown 输入使用 `prepare`，外部 Agent 响应使用 `ingest`；它们与本页的结构化 `run` 输入格式不同，见 [Agent 文件交接](agent-handoff.md)。
