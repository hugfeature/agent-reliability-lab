# 工具执行契约

项目独立运行。`arl.runtime.ToolSession`管理调用，`arl.tools.catalog()`提供版本化契约；固定Python工作进程复用专利领域能力。没有模型调用、后台Agent循环或自动重试，DeepSeek不参与运行。原有`arl run/prepare/ingest`保持兼容。

## 可运行示例

```bash
python -m arl tools list
python -m arl tools run examples/tools/patent-prepare.json --out runs/prepare --allow-tool patent.search_prepare
python -m arl tools inspect runs/prepare
python scripts/demo_patent_search.py --out runs/patent-direct
python scripts/demo_patent_search.py --out runs/patent-strict --policy strict
```

每次使用新输出目录。最后一个命令退出2，领域BLOCKED草稿仍有完整日志与Word。专利示例重放公开观察，不执行网页查询。正文单次读取工具必须显式开启`--allow-network`；该选项只允许注册的固定公开来源，不接受任意URL或进程命令。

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

单次输入4MiB，输出8MiB。固定工作进程另有领域大小限制；父进程用临时文件接收并监控输出、限制读取量，避免无限内存收集。监控不是通用磁盘配额，轮询间隔内仍可暂时超限。`--max-seconds`是调用执行截止时间，取消后的等待、文件保存及fsync可能继续耗时。

POSIX终止工作进程组并等待直接子进程；Windows保证直接工作进程的终止与等待。这里没有通用OS沙箱、逃逸进程追踪或跨机器执行保障。旧的离线阶段Runner仍在阶段边界检查时间，不改成强制中断；强制取消只覆盖新的独立工作进程入口。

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

## 验证与后续

`python scripts/verify.py`覆盖工具契约、准入范围、联网拒绝、Strict门禁、重复调用、取消、超时、进程退出、无效/超大输出、路径约束、清单及截断日志，并重放两种专利策略。真实联网和模型质量不由这些离线测试证明。后续把用例与UI能力接入同一契约，再以明确任务开展模型实验，见[计划](roadmap.md)。
