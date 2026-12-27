# agent-reliability-lab

把泛化的工程方法落到一个可运行、可检查失败证据的实验仓库。测试设计、错误码检查、乐观锁检查、UI 执行和专利交底材料流程复用同一个 Harness，分别保留独立的领域契约。

**乐观锁检查**　编辑通过版本校验，为什么仍会覆盖导入结果？[运行与复现](docs/optimistic-lock.md) · [Skill](skills/optimistic-lock-audit/SKILL.md) · [私有接入与验收](docs/lock-integration.md) · [配置模板](examples/locks/integration.example.json)

```bash
python scripts/evaluate_locks.py --out runs/lock-eval
```

打开 `runs/lock-eval/locks.md`。四个展品卡组合中三个复现覆盖，一个拒绝过期写入。另有四个组合保留未运行。评测脚本返回 0，故障样例的领域 Gate 为 BLOCKED。仅在本地内存库验证合成 SQL。

**错误码检查**　[首版快速交付 · 电脑端 Agent 直接执行](docs/errorcode-agent-handoff.md) · [完整专项](docs/errorcode-full-handoff.md) · [独立评估与复算](docs/errorcode-workflow.md#独立评估与复算) · [项目实施手册](docs/errorcode-implementation.md) · [运行与故障复现](docs/errorcode-workflow.md) · [Skill](skills/errorcode-check/SKILL.md) · [私有接入占位清单](examples/errorcodes/integration.example.json)。

**AITest 独立验收实验**　探索记录声称十页全部测完，独立复算只确认进入三页，其中一页完成业务比对。用同一 Harness 复现虚报、重复访问和证据缺失。[电脑端 Agent 接入任务](docs/aitest-agent-handoff.md) · [项目实施手册](docs/aitest-acceptance.md) · [私有接入工作表](docs/aitest-site-template.md) · [公开网页只读验证](docs/aitest-catalog.md)

```bash
python -m arl run examples/ui/acceptance/partial.json --out runs/partial
```

第二个[器材借用实验](examples/ui/lending/partial.json)用两页四个动作，复现页面访问 100% 但只核验一半动作的情况。

打开 `runs/partial/acceptance.md` 查看缺少证据的七页。默认使用合成事件。安装下方的 Playwright 与 Chromium 后，可用 `examples/ui/acceptance/browser.json` 实跑虚构应用。复算命令 `python -m arl audit-ui --help`。

**0.3 新增：UI 浏览器执行与专利交底草稿。** UI 在本地模拟页面上执行真实浏览器操作，支持 Fast/Reliable；专利从有引用的结构化材料生成候选、检索计划和交底草稿。先完善领域流程，统一模型调用留待后续实验。

**0.2 新增：Markdown → Agent 文件交接 → 引用校验 → 可评审用例。** 可以把打包后的请求交给已有 Claude/Codex 会话，回填 JSON 后由同一个 Harness 校验。仓库不启动或连接外部 Agent，示例附有固定参考响应，可直接离线复现。

**当前状态：模拟数据上的领域流程实现。** 无模型调用、无 API Key、无第三方 Python 依赖；真实浏览器执行需额外安装 Node.js 和 Playwright。模型自主规划、真实网站与自动专利检索尚未接入；已完成一轮独立的公开专利人工检索记录。示例与业务规则全部从零编造，不包含公司文档、代码、流程、真实数据或专有规则。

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

## 错误码检查

**已有业务试用时**，将下面这句话交给能访问授权私有工程的电脑端 Agent。

> 读取 hugfeature/agent-reliability-lab 主分支的 `docs/errorcode-agent-handoff.md`，按快速交付要求在当前私有工程处理已试用的错误码 Skill。直接修复、复测、整理交付物并报告证据，交付后停止，不启动完整专项。

需要扩展到跨单据、模块或服务时，另行安排[完整实施与评估](docs/errorcode-full-handoff.md)。

**公开仓库离线验证**　在仓库根目录运行 `python scripts/evaluate_errorcodes.py --out runs/ec-eval`。检查 `score.json` 和 `checks/errorcodes.md`。21 个合成场景中，B03 与 B04 的码和提示相同，只有 B04 命中目标分支。B05 只核对 API，B09 缺少要求的页面证据。评分通过表示识别了预设差异，含故障的检查仍须阻断。

[异常转换和页面拦截实验](docs/errorcode-workflow.md)可复现合法换码、缺失映射、响应丢码、前端提前拒绝及页面提示正确却仍发出请求的情况。页面与后端分别计数。

```bash
python scripts/demo_errorcodes.py --out runs/sky-match
python scripts/benchmark_errorcodes.py --documents 2100
python scripts/demo_errorcodes.py --scenario wrong-code --out runs/sky-wrong
```

最后一条故意引入返回码错误，预期退出 2。打开 `runs/sky-wrong/session/check/errorcodes.md` 查看静态一致但观察不一致的样本。规模实验只验证合成短文档的筛选和对账，未访问真实系统。

## UI：执行用例并保存证据

Node.js 20+；首次准备依赖时需要网络。浏览器用例执行本身使用本地 HTML，浏览器上下文设置为离线：

```bash
npm ci --ignore-scripts
npx playwright install chromium --only-shell
python -m arl run examples/ui/browser/pass.json --out runs/browser-pass
python -m arl run examples/ui/browser/bug-fast.json --out runs/browser-bug
python scripts/verify_ui.py
```

`bug-fast` 的页面故意把上限 5 改成 6，预期发现错误并退出 `2`；独立浏览器验证脚本会把这种预期失败计为验证通过。产物包含 `ui-report.md`、截图、DOM、操作 JSONL 和 Playwright trace。Fast 会继续采集其他用例，Reliable 遇到失败停止并明确标记后续未执行。详情见 [UI 领域流程](docs/ui-workflow.md)。

## 专利：从材料到交底草稿

```bash
python -m arl run examples/patent/casefile/complete.json --out runs/patent-draft
python -m arl run examples/patent/casefile/gap.json --out runs/patent-gap
```

生成 `disclosure.md`、材料索引、引文、候选和检索计划。默认不执行检索；可显式导入已完成的检索记录：

```bash
python -m arl run examples/patent/casefile/complete.json \
  --search-record research/patent/2026-10-05/search-record.json \
  --out runs/patent-researched
```

可再传 `--source-evidence research/patent/2026-10-05/evidence/bundle.json` 核对短摘录引文。新增特征对照、来源校验记录与深入核对清单；[导入契约和限制](docs/patent-research-import.md)。

资料未独立验证、未检索时维持待评审状态；不会自动宣称效果或可专利性。可直接查看 [已生成的模拟交底草稿](examples/patent/casefile/expected-disclosure.md)，详情见 [专利材料流程](docs/patent-workflow.md)。另见 [公开专利初步检索与对照](research/patent/2026-10-05/README.md)，明确区分真实公开文献与模拟候选。

## 从 Markdown 开始

```bash
python -m arl prepare examples/markdown/requirements.md --task-id markdown-demo --synthetic --out runs/markdown-request
python -m arl ingest runs/markdown-request examples/markdown/response.json --out runs/markdown-result
```

这两条命令使用仓库内固定参考响应，预期生成 11 条用例，Gate 为 `DEGRADED`，因为重复名称规则明确未定义。打开 `runs/markdown-result/review.md` 可直接评审，另有 `cases.csv` 和 JSON 证据；也可直接查看已生成的 [评审草稿示例](examples/markdown/expected-review.md)。

接入自己的 Agent 会话时，把 `runs/markdown-request/prompt.md` 的完整内容交给 Agent，将它返回的纯 JSON 保存为 `response.json`，第二条命令改用该响应文件并指定新的输出目录。无需填写 API Key。章节范围用可重复的 `--section` 明确选择；上下文超预算会报错，不会静默截断。详见 [Agent 文件交接](docs/agent-handoff.md)。

## 已实现的最小闭环

| 领域 | 两种策略 | 当前控制内容 |
| --- | --- | --- |
| 测试用例 | Direct / Strict | Direct 保留缺口输出草稿；Strict 将未解决缺口阻断。结构错误两者都阻断 |
| 错误码 | Direct / Strict | 独立规则和用例对账，缺回执保留未执行，确定差异阻断 |
| UI | Fast / Reliable | Fast 在允许继续的失败后采集证据；Reliable 使用稳定定位并在失败后停止 |
| 专利材料 | 通用 Direct / Strict | Direct 保留待补材料；Strict 阻断未解决证据或检索问题 |

测试用例的 Direct/Strict 已实现并共用生成链路；Strict 目前不是完整的业务语义覆盖或冲突推理系统。UI 的 Fast/Reliable 是领域执行策略，不替代通用 Gate。详见 [策略边界](docs/policies.md)。

测试设计链路：`Scope → Context Pack → Requirement IR → Coverage Plan → Cases → Validator → Reviewer → Artifacts`。

- Runtime：统一输入契约、阶段事件、步数/耗时/重试预算、失败产物、结果摘要与 SHA-256 清单。
- Policy：Direct/Strict 共用链路。Direct 保留可评审草稿和缺口；Strict 在结构校验之外将未解决缺口阻断。
- Domain：测试设计、错误码检查、UI 计划与浏览器执行、专利材料与交底草稿各自独立；旧版模拟观察和简要材料格式继续兼容。
- Context：结构化输入按需求 ID 选取；Markdown 按明确标题选段，保留原文块与行号；同一规则可关联多个章节。此处不包含自动依赖检索或长期记忆。
- Reviewer：生成待人工核对的问题与清单。所有运行 `release_ready=false`。

## 输出与状态

测试设计输出 `scope.json`、`context-pack.json`、`requirements.json`、`coverage-plan.json`、`cases.json`、`cases.csv`、`validation.json`、`review.json`。所有领域都输出 `events.jsonl`、`result.json`、`review.md`、`manifest.json`。失败时只输出已经生成的产物。Agent 回填另有请求、引用、原文映射与导入审计。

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
| `arl/exchange.py` | Markdown 上下文打包、Agent 回填和引用校验 |
| `arl/input.py` / `arl/report.py` | 有界输入、严格 JSON 和可读评审草稿 |
| `arl/domains/` | 独立领域适配器 |
| `arl/browser/` | 有硬超时的子进程与 Playwright 执行器 |
| `examples/` | 从零构造的模拟输入 |
| `tests/` | 失败模式与契约回归 |
| `scripts/verify.py` | 一条命令跑回归与示例矩阵 |
| `scripts/verify_ui.py` | 真实浏览器的正常/缺陷/策略差异验证 |
| `docs/` | 运行边界、输入约定、数据边界和验证记录 |
| `.github/workflows/verify.yml` | Python 3.11/3.12 自动验证配置 |

阅读 [执行契约与边界](docs/execution-contract.md)、[模拟输入约定](docs/input-format.md)、[数据边界](docs/data-boundary.md) 和 [首版验证记录](docs/verification.md)。

## 项目自己的工具执行入口

借鉴DeepSeek Harness的工具契约、日志与生命周期设计；项目独立运行，无DeepSeek宿主、Cordis或dsh-tools依赖。用例、错误码、UI和专利共八个工具由共享Harness入口管理：输入/输出校验、工具范围与联网权限、总调用数与截止时间、重复调用抑制、取消及进程清理。

```bash
python -m arl tools list
python -m arl tools run examples/tools/patent-prepare.json --out runs/tool-prepare
python -m arl tools inspect runs/tool-prepare
python scripts/demo_domain_tools.py testcases --fixture gap --policy direct --out runs/cases-direct
python scripts/demo_domain_tools.py testcases --fixture gap --policy strict --out runs/cases-strict
python scripts/demo_domain_tools.py browser --fixture bug-fast --policy fast --out runs/ui-fast
python scripts/demo_domain_tools.py browser --fixture bug-reliable --policy reliable --out runs/ui-reliable
python scripts/demo_patent_search.py --out runs/patent-search
python scripts/demo_patent_search.py --out runs/patent-search-strict --policy strict
```

输出目录必须新建。Strict示例退出2，调用状态COMPLETED、领域门禁BLOCKED；保留可审阅草稿，不自动重试。每次调用保存JSON、Markdown、可用时的Word和哈希清单；会话保存事件日志和状态汇总。上面的检索示例是既有公开观察重放，没有执行新的联网查询。

详见[执行契约与使用](docs/tool-runtime.md)、[借鉴来源及取舍](docs/deepseek-reference.md)、[专利检索适配](docs/patent-search-adapters.md)。

## 下一步计划

[项目计划与完成标准](docs/roadmap.md)持续更新。五个领域共用执行契约，保留 Direct/Strict、Fast/Reliable 策略及失败证据。错误码先按[快速交付执行单](docs/errorcode-agent-handoff.md)复核已有试用范围，跨单据扩展另排。UI 独立验收下一步为多操作与未知预期的迁移试验。专利方向继续补检索与引文质量评估集，区分程序一致性和人工复核的语义支持，随后开展统一模型实验。
