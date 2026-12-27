# 工具执行契约

项目独立运行。`arl.runtime.ToolSession`管理调用，`arl.tools.catalog()`提供版本化契约；固定Python工作进程复用用例、错误码、UI和专利领域能力。没有模型调用、后台Agent循环或自动重试，DeepSeek不参与运行。原有`arl run/prepare/ingest`保持兼容。

## 可运行示例

```bash
python -m arl tools list
python -m arl tools run examples/tools/patent-prepare.json --out runs/prepare --allow-tool patent.search_prepare
python -m arl tools inspect runs/prepare
python scripts/demo_domain_tools.py testcases --fixture normal --policy strict --out runs/cases-normal
python scripts/demo_domain_tools.py testcases --fixture gap --policy direct --out runs/cases-gap-direct
python scripts/demo_domain_tools.py testcases --fixture gap --policy strict --out runs/cases-gap-strict
python scripts/demo_domain_tools.py observations --fixture failure --out runs/ui-observations
python scripts/demo_domain_tools.py browser --fixture pass --policy reliable --out runs/ui-pass
python scripts/demo_domain_tools.py browser --fixture bug-fast --policy fast --out runs/ui-fast
python scripts/demo_domain_tools.py browser --fixture bug-reliable --policy reliable --out runs/ui-reliable
python scripts/demo_patent_search.py --out runs/patent-direct
python scripts/demo_patent_search.py --out runs/patent-strict --policy strict
```

浏览器工具需先安装Node.js、Playwright与Chromium，命令见[UI流程](ui-workflow.md)。每次使用新输出目录。最后一个专利命令退出2，领域BLOCKED草稿仍有完整日志与Word。专利示例重放公开观察，不执行网页查询。正文单次读取工具必须显式开启`--allow-network`；该选项只允许注册的固定公开来源，不接受任意URL或进程命令。

## 四领域工具目录

| 工具 | 输入与策略 | 输出 |
| --- | --- | --- |
| testcases.generate | task_json；policy=direct/strict，默认direct | 复用结构化需求IR→覆盖→用例→校验；cases、CSV和评审草稿 |
| errorcodes.check | task_json 和可选的 policy，支持 direct/strict | [错误码计划、静态检查、观察对账和报告](errorcode-workflow.md) |
| ui.check | task_json；只接受simulated观察任务 | 复核已有观察，不启动浏览器；断言与门禁 |
| ui.execute | task_json、fixture_html、execution_policy=fast/reliable | 真实离线浏览器；截图、DOM、actions、trace及UI报告 |
| patent.review / search_prepare / search_import / fetch_publication | 保留现有专利契约 | 草稿、查询计划、引文对照或固定来源正文读取 |

用例仅从已有独立模拟结构化需求生成，不执行LLM或自由文本PRD理解。UI策略不与用例策略互换：Fast允许CSS定位且断言失败后继续采证，动作失败仍停止当前用例；Reliable要求稳定定位并在失败时停止、标记后续SKIPPED。两者均可直接选择，没有强制Fast→Reliable流水线。

ui.execute只接收自建模拟HTML正文，不读取task_json.fixture指向的调用者文件；工作进程将正文写入临时fixture.html。task中的execution_policy如已存在必须与参数一致。页面JavaScript在离线浏览器中运行，不接受任意shell、动作eval、生产站点或账号。网络权限仍只控制public_network工具，UI本地浏览器不要求--allow-network。

## 请求与结果

请求是单个对象或按顺序执行的对象列表：

```json
{
  "schema_version": "1",
  "call_id": "fetch-1",
  "name": "patent.fetch_publication",
  "arguments": {"publication_number": "CN103970722A", "language": "zh"}
}
```

`call_id`只允许1..80个字母、数字、下划线或短横线，会话内不能重复。工具输入不接受契约以外字段。目录中`result.json`包含调用状态、错误代码及独立的领域`result`。工具契约版本为1，所有契约可通过`tools list`查看；校验器只实现目录实际使用的JSON Schema子集：type、enum、required、properties、additionalProperties、字符串/数组长度、items及oneOf。

| 调用状态 | 含义 |
| --- | --- |
| COMPLETED | 工作进程返回符合契约的结果；领域BLOCKED、UNAVAILABLE或NO_INSPECTED_DOCUMENTS也可正常完成 |
| DENIED | 工具范围、联网权限或重复输入拒绝；不启动进程 |
| CANCELLED | 取消已生效，工作进程已回收 |
| TIMED_OUT | 执行截止时间已到，工作进程已回收 |
| FAILED | 契约错误、进程退出、无效JSON或输出超限；不自动重试 |

会话OPEN→CLOSING→CLOSED。同步API按顺序执行；关闭会话会先发取消，再等待活动调用结束。调用开始后对应一个终止事件；异常掉电或写入失败仍可能只有开始事件，读取时明确标INTERRUPTED。入场前的请求格式、ID或会话调用数错误直接拒绝，没有虚构调用事件。

CLI退出2表示调用未完成或领域BLOCKED；DEGRADED和UNAVAILABLE并不自动变成可发布结果。所有领域产物保持`release_ready=false`。

## 预算与防重复

默认12次调用、30秒执行截止时间；调用数可配置1..100。计数包含已入场的拒绝和失败。相同工具与规范排序后的参数在一次会话中最多执行一次，即使换call_id或调整字段顺序也拒绝；修改参数或明确开启新会话可重新执行。这个严格批次策略比DeepSeek的提示式重复提醒更保守，不声称实现远程幂等或跨会话去重。

单次输入4MiB，JSON输出8MiB；调用生成的工作文件最多监控64MiB/512个文件。固定工作进程另有领域大小限制；父进程用临时文件接收并监控输出、限制读取量，避免无限内存收集。监控不是通用磁盘配额，轮询间隔内仍可暂时超限。`--max-seconds`是调用执行截止时间，取消后的等待、文件保存及fsync可能继续耗时。

POSIX终止工作进程组并等待直接子进程。Linux另外以唯一继承标记和/proc父子关系追踪脱离进程组的Chromium；信号前核对启动时间和PID命名空间，清理后确认没有存活的已归属进程。Windows使用taskkill树清理，未完成同等验证。这里没有通用OS沙箱、任意恶意进程逃逸追踪或跨机器执行保障；去除归属标记、改变命名空间或隐藏/proc的任意程序不在固定工作进程保证范围内。旧的离线阶段Runner仍在阶段边界检查时间，不改成强制中断；强制取消只覆盖新的独立工作进程入口。

## 日志与产物

```text
run-directory/
  events.jsonl
  session.json
  manifest.json
  call-id/
    result.json
    manifest.json
    disclosure.md             # 领域提供时保存
    feature-chart.md           # 有证据对照时保存
    patent-review.docx         # 有交底草稿时导出
```

日志采用版本、会话ID、连续序号、事件类型、耗时、工具版本/效果类别、输入/结果哈希及终止代码。事件不写入原材料、网页正文、stderr或异常消息；审阅材料在调用产物中保存。输入经过JSON快照，返回值与保存产物不共享可变对象。每次追加日志flush+fsync；每个产物清单记录文件路径、字节数和SHA-256。清单用于完整性检查，不代表来源真实性。

`tools inspect`校验日志版本、序号、会话身份及生命周期，从事件还原状态。末行残缺和未终止调用标为INTERRUPTED；不重新执行，也不从日志恢复工作。单会话日志读取上限2MiB；缺日志/损坏日志报错。汇总包含状态计数与总耗时。

用例与UI调用还保留call-id/domain/：已有阶段events.jsonl、产物JSON、review.md、用例cases.csv，或ui/下的浏览器证据。父入口保存调用结果和清单，领域层只运行已有阶段适配器，重试固定为0，不创建第二个ToolSession或Agent循环。根目录ui-report.md的链接指向domain/ui/，领域原报告仍在domain/内有效。取消/超时时result可能为空，已写出的工作文件仍由清单保存；中断时不保证final截图或trace完整。

## 验证与后续

`python scripts/verify.py`覆盖工具契约、准入范围、联网拒绝、Strict门禁、重复调用、取消、超时、进程退出、无效/超大输出、路径约束、清单及截断日志，并重放用例Direct/Strict、观察成功/失败及两种专利策略。真实UI策略与取消/超时检查使用python scripts/verify_ui.py。真实联网和模型质量不由这些离线测试证明。四个领域已接入同一契约；后续先补专利质量评估，再以明确任务开展模型实验，见[计划](roadmap.md)。
