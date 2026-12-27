# 运行错误码检查

[首版快速交付](errorcode-agent-handoff.md) · [完整专项](errorcode-full-handoff.md) · [实施手册](errorcode-implementation.md) · [Skill](../skills/errorcode-check/SKILL.md) · [模拟输入](../examples/errorcodes/) · [回归测试](../tests/test_errorcodes.py)

使用 Python 3.11+ 标准库，从仓库根目录运行。所有示例各用新的输出目录。不会访问业务系统或调用模型。只有下文指定的页面实验需要浏览器。

## 独立评估与复算

```bash
python scripts/evaluate_errorcodes.py --out runs/ec-eval
python scripts/evaluate_errorcodes.py --predictions runs/ec-eval/predictions.json --out runs/ec-rescore
```

第一条调用两个固定 Python 模拟服务，检查 5 条规则、16 条回归用例和 5 条换服务对照。第二条只用已存结果和[独立预期清单](../examples/errorcode_eval/gold.json)评分，不重跑服务和检查器。两次 `score.json` 应逐字节相同。替换合成基准时用 `--gold` 指定已复核清单，禁止根据实际输出反填答案。

| 用例 | 独立观察 | 目标判定 |
| --- | --- | --- |
| B03 | 冻结且在借，在 [gallery.py](../examples/errorcode_eval/backend/gallery.py) 第 12 行抛出 BOX_7 | 前序拒绝 PREEMPTED，目标未验证 |
| B04 | 仅在借，同码同提示，在第 14 行抛出 | 简单条件排除其他分支，ISOLATED |
| B05 / B09 | 同样是正确 API 回执，均无页面证据 | B05 仅要求 API，UI 为 NOT_REQUESTED。B09 要求两端，后端 MATCH、UI 与整体 UNVERIFIED |
| B07 / B15 / B16 | 缺少排除证据、另有目标抛出位置、另有其他抛出位置 | UNKNOWN、OBSERVED、OTHER |
| C02 / C03 | 换动作与字段，仍有两个同码分支 | 前一条提前拒绝，后一条隔离命中 |

1. [采集脚本](../scripts/evaluate_errorcodes.py)按 [controls.json](../examples/errorcode_eval/controls.json) 设置条件并注入故障。实际异常栈行号留在 `throw-lines.json`，只有 B15、B16 将位置给检查器。`observations.json` 保存模拟回执。UI 用本地模拟数据，浏览器实验见下文。
2. 检查器只接收任务和回执。查看 `planning/check-plan.json`、`checks/errorcodes.md` 和 `checks/replay-checks.json`。脚本把实际行号和输出合并为 `predictions.json`，然后才读取答案。
3. [评分器](../arl/errorcode_eval.py)按规则和用例 ID 对账，核对范围、用例预期一致性、整体、后端、页面、分支、原因列表、实际抛出行、Gate 和发布标志。缺项、额外项、重复 ID、改判或误放均退出 2。格式无效时直接报错。合法但有差异时另存 `score.json`。按组报告完全一致数、以 MISMATCH 为阳性的查准率、召回率、漏检率和误放 ID。无分母时为 null。规则 ID 覆盖仅代表清单完整性。
4. 预期 21/21 行与答案一致。检查结果包含 8 条 MATCH、5 条 MISMATCH、7 条 UNVERIFIED 和 1 条 NOT_RUN。故障触发 `BLOCKED` 且 `release_ready=false`，此时评估程序应退出 0。运行 `python -m unittest discover -s tests -p 'test_errorcode_eval.py'` 验证删记录、换 ID、篡改结论和发布标志的反例。

评分逻辑与检查器分开。公开答案可见，哈希只用于复现输入。换服务样本仍为公开回归。真实盲评须由独立复核者保管留出样本、原始采集和冻结答案。

## 如何确认分支和检查范围

在 `cases.json` 中预先为每个用例设置 `check`，缺省为 `both`。`api` 只验响应和拒绝后的业务状态，`ui` 验页面、已有拦截证据与业务状态，`both` 分开验收。只核对 UI 时，后端未请求验收为 NOT_REQUESTED，完整零请求证据确认拦截时为 NOT_RUN。联合用例缺响应仍可独立核对已绑定的页面证据。缺任一必要渠道均不能整体通过，确定差异仍会阻断。

`check-plan.json` 中 `preparation` 为必须成立的事实。`exclude_before` 按服务源码顺序列出要排除的条件，跨批次仍保留。空数组表示没有前序条件，null 表示无法推断。已登记的前序条件及其依赖参与增量指纹。仅在简单顺序判断中，全部前序值明确为布尔 false 才能通过排除法给出 ISOLATED。任一为 true 时记 PREEMPTED，值缺失、数字 0 或不支持的控制流保留未知。

可选 `raise_site` 包含与本次回执相同的 `subject`、`request_id`、`action`，还需 `source_sha` 和正整数 `line`。前者取对应服务在 `rule.sources` 中的版本摘要，后者来自独立采集的实际异常位置。与 `target_line` 不同记 OTHER，位置匹配但已知前序条件矛盾记 CONFLICT，绑定有效且一致才记 OBSERVED。禁止从计划复制预期行号充当采集结果。

## 先区分页面拦截和服务换码

[彩片匣样本](../examples/errorcode_boundary/)有两条路径。封存有彩片的匣子时，网页在本地提示，直接调用服务则触发内部异常。两次尝试分开运行、分开留证，不能拿另一条路径的成功补齐当前路径。

```bash
python scripts/demo_error_boundaries.py --scenario mapped --out runs/ec-mapped
python scripts/demo_error_boundaries.py --scenario unknown --out runs/ec-unknown
python scripts/demo_error_boundaries.py --scenario missing-field --out runs/ec-missing
python scripts/demo_error_boundaries.py --scenario dropped --out runs/ec-dropped
```

前三条预期退出 0，最后一条故意丢码，退出 2。以下三条另需按 [仓库安装步骤](../README.md) 安装 Node.js、Playwright 和 Chromium。脚本通过固定的本地页面采集点击、请求、截图和提示，不访问外部站点。浏览器不可用时直接退出 2，不生成替代回执。

```bash
python scripts/demo_error_boundaries.py --scenario intercept --out runs/ec-stop
python scripts/demo_error_boundaries.py --scenario wrong-message --out runs/ec-bad-display
python scripts/demo_error_boundaries.py --scenario leak --out runs/ec-leak
python scripts/run_errorcodes.py runs/ec-stop/index --observations runs/ec-stop/observations.json --out runs/ec-review-stop
```

| 场景 | 实际测试的条件 | 提示 | 后端 | Direct Gate |
| --- | --- | --- | --- | --- |
| mapped | 内部 TRAY_OCCUPIED 按约定转换到 DISPLAY_09 | MATCH | MATCH | NEEDS_REVIEW |
| unknown | 实际对外码相同，缺少已确认的转换依据 | MATCH | UNVERIFIED | DEGRADED |
| missing-field | 回执缺少 code 键，采集不完整 | MATCH | UNVERIFIED | DEGRADED |
| dropped | 确认收到空码，提示仍正确 | MATCH | MISMATCH | BLOCKED |
| intercept | 点击后本地拦截，完整观察窗口内 0 条请求 | MATCH | NOT_RUN | DEGRADED |
| wrong-message | 本地拦截，文案错误 | MISMATCH | NOT_RUN | BLOCKED |
| leak | 页面显示拦截，浏览器仍发出 1 条 POST | MATCH | UNVERIFIED | BLOCKED |

查看每次输出的 `capture.json`、`observations.json` 和 `session/check/errorcodes.md`。浏览器场景另存 `screen.png`。触发前计划在 `planning/check-plan.json`，汇总字段 `ui` 与 `backend` 分别统计，`replay` 仍保留整体缺口。Strict 会阻断未验证项，包括要求两端却只有页面证据的用例。

### 格式与证据边界

- 模拟文档清单的 `code_policy` 默认 `direct`。有统一转换的入口标记 `translated`。索引器读取服务对应的 [映射表](../examples/errorcode_boundary/backend/rack.codes.json)，按唯一守卫的内部码查找 `public` 和 `source`。整个表缺失、查不到或分支不唯一时保留未知，声明了映射却未给来源的条目拒绝入库。实际模拟处理器独立于映射表。回执中 `reply.internal_code` 对应内部异常，`reply.code` 对应外部响应。键不存在代表未知，显式 null 或空串代表确定空码。
- 页面样本在清单中以 `browser_fixture` 记录 HTML 文件名主干。页面和映射文件参与输入指纹。此版格式为 `errorcode-index-v3`，请重建旧索引并重新采集，不要替换旧回执的 basis。
- 本地拦截回执使用 `channel=frontend` 与唯一 `attempt_id`，没有 request_id 和 reply。点击前后的对象、动作、尝试标识需要一致。页面给出 `ui.intercepted`，独立的 `dispatch` 包含观察到的请求数组和窗口完整性。只有完整的空数组才支持后端 NOT_RUN。缺失或跨对象证据保留 UNVERIFIED。每条用例每次只接收一份回执。
- 测试页只有封存一个动作。观察窗口从按钮点击前开始，至固定页面完成所有等待中的操作并关闭上下文结束。故障样本中的 POST 由 Playwright 本地响应，未调用真实服务。对有轮询、延迟任务、埋点等业务页面，须按真实路由、对象和动作筛请求，单独验证窗口完整性。截图和输入摘要都不能证明真实后端执行。

## 先看一个会漏检的例子

星图撤展时仍有投影镜未还，规则要求拒绝并保留原状态。第一条命令创建内存星图和借镜单，计算未归还数量，直接调用固定的模拟服务，用本地消息表映射提示，再交给共享工具 `errorcodes.check` 对账。第二条故意在服务调用后改掉返回码。第三条提前归还全部器材，前置条件不成立，不发出撤展动作。

```bash
python scripts/demo_errorcodes.py --out runs/sky-match
python scripts/demo_errorcodes.py --scenario wrong-code --out runs/sky-wrong
python scripts/demo_errorcodes.py --scenario returned --out runs/sky-returned
python scripts/demo_errorcodes.py --scenario changed-state --out runs/sky-state
```

| 场景 | 静态 | 观察 | Gate | 退出码 |
| --- | --- | --- | --- | --- |
| match | MATCH | MATCH | NEEDS_REVIEW | 0 |
| wrong-code | MATCH | MISMATCH | BLOCKED | 2 |
| returned | MATCH | NOT_RUN | DEGRADED | 0 |
| changed-state | MATCH | MISMATCH | BLOCKED | 2 |

打开 `runs/sky-wrong/session/check/errorcodes.md` 查看差异，在 `session/check/domain/check-input.json` 核对原文、服务位置、前提和回执。`preparation.json` 记录是否真的调用了模拟动作。`planning/` 是触发前的计划，无回执时必然有缺口。`session/check/result.json` 的 `status` 表示工具调用，里面的 `result.gate` 表示质量判断。模拟服务调用成功、故障注入被识别和真实业务已验证是三个独立问题。

## 用已有用例做批量检查

```bash
python scripts/index_errorcodes.py examples/errorcodes --out runs/ec-all --batch-size 1
python scripts/run_errorcodes.py runs/ec-all --out runs/ec-review
python scripts/run_errorcodes.py runs/ec-all --out runs/ec-restart --resume-from runs/ec-review
python scripts/index_errorcodes.py examples/errorcodes --module exhibition --service dome --out runs/ec-sky
python scripts/run_errorcodes.py runs/ec-sky --observations runs/sky-match/observations.json --out runs/ec-replay --policy strict
```

最后一条需要上节的 `sky-match` 输出。也可单独对一个分片执行 `python -m arl run runs/ec-all/tasks/0001.json --out runs/ec-one`。未导入回执时静态核对仍运行，观察为 `NOT_RUN`。Direct 保留缺口并返回 `DEGRADED`，Strict 返回 `BLOCKED`。匹配的回执只证明给定输入内部一致，始终 `release_ready=false`。

`--prd`、`--module`、`--service` 可组合，按交集挑选规则。每批默认 50 条，最多 200 条。恢复仅用于可信本机离线目录。输入、策略、格式版本、关键产物及哈希一致时引用上次结果目录，保留旧 Gate。恢复过程中不复制旧证据，删除旧目录会丢失引用。缺批、证据文件损坏或回执改变时重算。修改解析或判断语义时应更新 `FORMAT` 并全量重建。哈希用于发现意外改动，不证明提交者身份或证据真实。

### 验证只有上游变化的情形

```bash
python scripts/index_errorcodes.py examples/errorcodes --previous runs/ec-all --delta --out runs/ec-same
python scripts/run_errorcodes.py runs/ec-same --out runs/ec-empty
python scripts/benchmark_errorcodes.py --documents 2100
```

基准脚本在临时目录生成 2,100 份短文档。1 份星图规则与 2,099 份独立编号的印刷规则共用两个模拟服务。三轮依次为首次建立索引、不变、只改借镜关联的上游事实。程序断言最后一轮仅选中 `SKY-01`。初次 42 批，无变化 0 批，上游变化 1 批。打印建索引和整轮秒数，不设依赖机器速度的门槛。没有模型调用或真实回执，首次和上游变化的批次应为 `DEGRADED`。

`--previous` 复用匹配的解析结果。加 `--delta` 才缩小检查范围。新纳入范围的项也会入选。基线是上一份输入快照，不能证明此前已执行或已通过。无差异返回批处理状态 `NO_CHANGES`，不产生伪造成功的用例。旧问题复查、补录回执或改变策略时选全量或指定范围，避免仅用变更集。指定服务筛选会排除服务外的受影响项，评估全局影响时不加筛选。

## 输入契约与适配点

| 来源 | 最小字段或语法 | 约束 |
| --- | --- | --- |
| [catalog.json](../examples/errorcodes/catalog.json) | documents 中的 id、module、service | 文档 ID 唯一。只接受 synthetic |
| [prds/sky.md](../examples/errorcodes/prds/sky.md) | 固定五列表格 rule、action、fact、code、message | 规则 ID 全局唯一。未知码或文案写 `?`，保留原文和行号 |
| [backend/dome.py](../examples/errorcodes/backend/dome.py) | 顶层函数中的 `if object.fact: raise Reject("CODE")` | 只读 AST。按服务、动作、条件关联。缺失或多义分支待复核 |
| [frontend/dome.json](../examples/errorcodes/frontend/dome.json) | 错误码到展示文本 | 精确匹配单语言消息，缺映射单列 |
| [facts.json](../examples/errorcodes/facts.json) | needs、prepare、source | 仅正向且同时成立的前提，深度上限 24，每条最多 128 项。缺依赖、环或超限阻断 |
| [cases.json](../examples/errorcodes/cases.json) | id、requirement_id、check、expected 或 expected_message | API 及联合检查提供 expected（错误码或 null），纯 UI 用 expected_message。用例不决定需求预期 |
| 模拟观察 | 一条用例一份记录，可缺省 | 由 `demo_errorcodes.py` 写出。错误归属、重复请求和过期回执不可作为匹配 |

已有 `testcases.generate` 输出可以按上述字段投影。若 `expected` 是一句自然语言，先把确认过的错误码映射到独立副本并保留原文，不能直接拿整句话当码。若某个需求包含多个拒绝条件，先拆成原子规则并重建用例关联。`integration.example.json` 是私有侧待填的接入清单，程序不会加载它。

回执最小示意见下。`basis` 取计划中对应规则的 `bindings[case_id]`，由版本、规则、快照、传递前提与用例范围计算。同一规则下的不同用例不能共用绑定。执行前冻结，禁止为旧回执补写新值。以下占位值不能直接作为证据。

```json
[
  {
    "case_id": "TC-01",
    "basis": "<FROZEN_BASIS>",
    "action": "retire",
    "subject": "chart1",
    "request_id": "attempt1",
    "before": {
      "subject": "chart1",
      "state": "open",
      "facts": {"chart_open": true, "loan_linked": true, "lens_out": true}
    },
    "reply": {"subject": "chart1", "request_id": "attempt1", "rejected": true, "code": "SKY_17"},
    "ui": {"subject": "chart1", "request_id": "attempt1", "message": "请先归还投影镜"},
    "after": {"subject": "chart1", "request_id": "attempt1", "settled": true, "state": "open"}
  }
]
```

## 对账与故障定位

| 查什么 | 先看哪里 | 处理 |
| --- | --- | --- |
| 范围、删除、未映射 | 索引目录下的 `impact.json` | 先解决空范围、漏表、未绑定分支和用例，保留删除清单 |
| 业务依赖与指纹 | 分片的 `check-plan.json` | 比对引用与准备顺序，确认规则和用例分母 |
| PRD 与实现 | `static-checks.json`、`check-input.json` | 区分不支持、缺映射、候选冲突和确定差异 |
| 观察与断言 | `replay-checks.json` | NOT_READY 表示收到回执但前提未证实。UNVERIFIED 表示错绑、缺证、未知预期或终态未定 |
| 漏检和汇总 | `reconciliation.json`、批处理根目录 `batch-summary.json` | 分别计规则和用例，按证据目录定位复用批。缺最终汇总意味着任务中断 |
| 调用与预算 | `events.jsonl`、`result.json`、`manifest.json` | 检查实际失败阶段、退出码、产物及摘要 |

确定的静态或观察差异、用例错误码与需求冲突、结构错误会阻断。全局清单有问题时索引命令退出 2 并在可生成时保留清单，批处理汇总始终阻断。共同前提、对象与终态确认后，各渠道按所需证据分别核对。单一状态字段无法证明其他数据没有副作用。

## 限制

- 这是普通文件上的离线参考实现。只索引清单列出的材料，每轮仍读取并散列文件，复用解析值，重算规则及其传递依赖指纹。没有自动发现全部依赖、解析自由文本、多语言 AST、模型调用、流水线并发或跨进程事务。
- 只支持表格中的显式规则。源码中未匹配受支持语法的分支可能漏掉，复杂控制流、跨函数优先级及真实可达性需要另行验证。对未显式登记的上游变动无法自动判断影响。常规服务用例的展示文本来自本地映射。仅彩片匣的三项页面实验采集真实浏览器观察。
- 单文件上限 1 MiB，来源合计上限 64 MiB，单次任务、观察文件和普通 JSON 输入受 4 MiB 上限约束。超限应按文档和规则拆分。2,100 份小文档测的是调度与缓存，不代表同数量长 PRD 的语义分析性能。
- 执行器只核对输入中声明的观察，无法证明来源未造假。内网需额外绑定环境、构建、运行、原始证据与独立只读回查。详细接入步骤见 [实施手册](errorcode-implementation.md)。
