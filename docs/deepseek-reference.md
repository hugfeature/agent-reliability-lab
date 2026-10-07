# DeepSeek Harness借鉴记录

参考项目：[deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)，本次阅读固定版本`5badb15009ae1756c3afe0ae0cef1faafc290ccc`。当前实现用Python标准库独立编写，没有引入其运行包或复制整套调度系统。参考项目是设计来源，项目自己的Harness仍负责执行。

| 阅读来源 | 借鉴原则 | 本项目落实 |
| --- | --- | --- |
| [工具类型](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/core/tools/src/types.ts)、[注册表](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/core/tools/src/index.ts) | 工具身份、输入与规范输出分离；执行前权限；开始/结束配对；取消时等待拥有的工作结束 | 独立工具目录与版本；输入/输出校验；工具范围与网络效果准入；调用终止状态和领域门禁分开 |
| [Session](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/core/session/README.md) | 类型化追加事件、JSON快照、连续序号、派生视图与原日志分离 | JSONL事件、输入/结果隔离、状态与耗时统计；inspect只还原状态 |
| [JSONL持久化](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/session/session-persistence-jsonl/src/index.ts) | 存储契约校验；不能把残缺日志当成已完成 | fsync追加；版本/序号/生命周期检查；残缺末行与未终止调用标INTERRUPTED |
| [子进程运行时](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/subprocess/subprocess/README.md) | argv不交给shell；进程退出与拥有工作静止的区别；dispose终止并等待 | 固定工作进程argv；执行截止时间；POSIX进程组清理；close取消并等待；输出大小与内存读取有界 |
| [重复工具提醒](https://github.com/deepseek-ai/deepseek-harness/blob/5badb15009ae1756c3afe0ae0cef1faafc290ccc/packages/guard/repeat-tool-reminder/README.md) | 按工具与规范参数识别重复，字段顺序不影响身份 | 同会话相同输入禁止再次执行。参考实现只提示、按Agent连续计数；这里是单批次严格拒绝，适配当前工具重放场景 |

额外落实了调用预算、无原材料的事件摘要、结果清单、Word留存和领域错误无自动重试。它们针对当前专利链路的具体需要，不宣称和参考项目功能等价。

暂不引入多Agent调度、模型循环、远程执行服务、会话fork/resume、压缩日志迁移、通用插件热装卸、任意命令工具或复杂事件钩子。当前没有验证这些机制的场景；先把三领域接到同一契约，再按[计划](roadmap.md)验证实际任务。

已移除先前误设的`plugins/dsh-patent`及其CI安装步骤；领域能力继续保留，运行示例见[工具契约](tool-runtime.md)。公开页面内容只当作证据数据，不执行其中的指令。样例独立模拟，公开专利摘录保持来源与真实性限制，公司材料不进入仓库或联网请求。
