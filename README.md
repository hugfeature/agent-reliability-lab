# agent-reliability-lab

把泛化的工程方法落到一个可运行、可检查失败证据的最小实验仓库。第一版侧重需求到测试设计草稿；UI 与专利材料各提供一个模拟适配器，复用同一个 Harness。

**当前状态：离线模拟参考实现。** 无模型调用、无 API Key、无第三方 Python 依赖；不是完整的 PRD 智能解析器、浏览器智能体或专利撰写系统。示例与业务规则全部从零编造，仅展示方法，不包含公司文档、代码、流程、真实数据或专有规则。

## 立即运行

需要 Python 3.11 或更新版本。从仓库根目录执行：

```bash
python -m arl run examples/testcases/normal.json --out runs/normal
python -m arl run examples/testcases/cross-section.json --out runs/cross-section
python -m arl run examples/testcases/gap.json --out runs/gap-direct
python -m arl run examples/testcases/gap.json --out runs/gap-strict --policy strict
```

最后一条预期退出码为 `2`，其余为 `0`。缺口必须保留为未知，不能编造预期结果。每次使用新的输出目录，已存在的目录会被拒绝，避免覆盖证据。

```bash
python -m arl run examples/ui/pass.json --out runs/ui-pass
python -m arl run examples/ui/failure.json --out runs/ui-failure
python -m arl run examples/patent/materials.json --out runs/materials
python scripts/verify.py
```

`ui/failure` 预期退出码为 `2`。验证脚本会在临时目录运行全部示例，并检查 Gate 与退出码，不会留下冲突的运行目录。

## 已实现的最小闭环

测试设计链路：`Scope → Context Pack → Requirement IR → Coverage Plan → Cases → Validator → Reviewer → Artifacts`。

- Runtime：统一输入契约、阶段事件、步数/耗时/重试预算、失败产物、结果摘要与 SHA-256 清单。
- Policy：Direct/Strict 共用链路。Direct 保留可评审草稿和缺口；Strict 在结构校验之外将未解决缺口阻断。
- Domain：测试设计、模拟 UI 观察断言、模拟专利候选材料整理各自独立。
- Context：按显式需求范围提取结构化模拟输入及来源；同一规则可关联多个章节。此处不包含自动检索、长文切分或长期记忆。
- Reviewer：生成待人工核对的问题与清单。所有运行 `release_ready=false`。

## 输出与状态

测试设计输出 `scope.json`、`context-pack.json`、`requirements.json`、`coverage-plan.json`、`cases.json`、`cases.csv`、`validation.json`、`review.json`。所有领域都输出 `events.jsonl`、`result.json`、`manifest.json`。失败时只输出已经生成的产物。

CSV 一行一个用例，字段和值写在 `data`，操作写在 `steps`，列表和对象采用 JSON 单元格；没有用例间空行。未知预期在 JSON 中为 `null`，在 CSV 中为空值。

| Gate | 本版含义 |
| --- | --- |
| PASS | 某一阶段完成，不代表业务结果可信 |
| DEGRADED | 产物可检查，但存在待澄清问题 |
| RETRYABLE | 明确的暂时错误，可在预算内重试 |
| NEEDS_REVIEW | 结构校验通过，等待人工评审 |
| BLOCKED | 输入、预算、结构或断言阻断；Strict 的缺口也阻断 |

## 目录

| 路径 | 用途 |
| --- | --- |
| `arl/contracts.py` | 输入、策略、Gate 和阶段契约 |
| `arl/runtime.py` | 共享 Harness、事件、预算、产物导出 |
| `arl/domains/` | 独立领域适配器 |
| `examples/` | 从零构造的模拟输入 |
| `tests/` | 失败模式与契约回归 |
| `scripts/verify.py` | 一条命令跑回归与示例矩阵 |
| `docs/` | 运行边界、输入约定、数据边界和验证记录 |
| `.github/workflows/verify.yml` | Python 3.11/3.12 自动验证配置 |

阅读 [执行契约与边界](docs/execution-contract.md)、[模拟输入约定](docs/input-format.md)、[数据边界](docs/data-boundary.md) 和 [首版验证记录](docs/verification.md)。
