# DeepSeek Harness 专利工具插件（首版）

在DeepSeek Harness中注册review、search_prepare、fetch_publication和search_import四个专利工具。复用Python领域函数，返回检索计划、公开正文、来源快照、特征引文表、候选与交底草稿。插件运行时不调用 `arl.runtime.run`，没有Agent循环、内部重试或独立运行预算。

## 安装与运行

本版为**仓库本地链接插件**，需要完整agent-reliability-lab目录、Python 3.11+（命令python3）和Node 22+；不要把插件子目录单独复制或打包发布。Python代码相对于插件定位，不能由模型指定工作目录、命令或文件路径。

从本仓库根目录执行：

```bash
npm ci --ignore-scripts --prefix plugins/dsh-patent
npm test --prefix plugins/dsh-patent
```

在支持bundle的DeepSeek Harness安装中，按照官方本地插件安装入口：

```bash
dsh plugin --profile arl add /absolute/path/to/agent-reliability-lab/plugins/dsh-patent
dsh --profile arl
```

也可使用本地overlay。将以下内容保存到一个临时YAML，将路径替换为本仓库的实际路径：

```yaml
- insert:
    - id: arl-patent
      name: '/absolute/path/to/agent-reliability-lab/plugins/dsh-patent/index.js'
```

然后在已有宿主中执行 `dsh --profile web --patch /absolute/path/to/overlay.yml`。以上启动路径依据官方文档；本轮未启动完整Web/桌面宿主或调用真实模型。已实测的是官方Cordis和工具注册器中的插件加载、工具执行、输出校验、取消与卸载。

依赖锁定为 `@deepseek-ai/dsh-tools@0.0.1-rc.1`；npm锁文件中的Cordis为4.0.4。官方仓库master的工具包已标记0.2.1-alpha.1，与npm可安装版本不同。不要将当前结果理解为新版API兼容承诺；升级需重跑插件测试。

## 模型调用契约

- task_json：完整候选JSON原文字符串，必须为synthetic patent casefile。不是文件路径。
- policy：direct或strict，缺省direct，只控制质量判据。
- search_json：可选检索JSON字符串；仍绑定task_json的UTF-8字节哈希，传递候选时不得重新排版。
- sources_json：可选内联快照包；包含检索记录哈希、正文哈希和行号选择，引文由程序提取。

新增工具的宿主调用顺序、观察JSON与示例见[检索适配说明](../../docs/patent-search-adapters.md)。国知局表单查询由宿主浏览器完成；fetch_publication是单次公开镜像正文读取，访问失败不表示零命中。

返回结构化JSON，包含gate、release_ready=false、findings、artifacts、documents和execution_owner=host。BLOCKED是正常领域结果，不是工具基础设施错误；宿主不应对相同输入自动反复重试。进程启动失败、取消等才作为工具错误抛出。

如需示范，可让宿主用其已授权的读取工具读取 `examples/patent/casefile/complete.json` 原文，再调用本工具。输出文档位于返回对象的documents字段，由宿主决定是否保存；本工具不写文件。

## 责任边界

| 事项 | 负责方 |
| --- | --- |
| 模型、Agent循环、调用权限、超时/预算、会话记录 | DeepSeek Harness |
| 材料与引用校验、Direct/Strict质量判据、草稿内容 | 纯Python领域能力 |
| JSON桥接、字节上限、宿主取消传递和卸载清理 | 此插件 |
| 原离线脚本、证据包快照核对、回归入口 | 现有Python CLI |

插件只启动固定Python模块，通过stdin交换JSON，无shell或模型调用。review/prepare/import无网络调用；fetch_publication单次访问固定公开镜像，禁止任意URL和重定向。输入上限4MiB，输出上限8MiB。宿主AbortSignal触发时终止子进程；卸载也会取消并等待清理。插件不设置自己的超时，部署时应配置宿主运行预算。

工具不自动进入宿主的文件沙箱；它通过不接收路径、不执行任意命令、不读写任务文件来限定首版能力。是否允许工具调用仍由宿主权限策略决定。

插件支持内联来源快照与行号引用，原CLI继续支持source-evidence文件包。当前尚无国知局自动表单适配、完整Web UI卡片或模型端到端实验，也未迁移UI/测试用例插件。`arl.runtime`离线入口保持原行为；不嵌套到工具执行中。

## 已验证

9项Node测试使用真实Cordis生命周期和官方ToolRegistry（仅提示词组装服务使用最小替身），执行真实Python子进程，覆盖注册/卸载、结构化输出、Strict阻断、预取消、执行中取消、卸载取消和启动失败。Python另验证与离线领域产物一致、不会调用或加载原运行时，以及快照篡改、候选错绑、引文行号、网络错误与正文解析。实时访问限制见检索适配说明。

接口依据（核对日期2026-10-06）：
- https://deepseek-harness.github.io/deepseek-harness/en/reference/cookbook/adding-a-tool
- https://deepseek-harness.github.io/deepseek-harness/en/develop/basic/publish
- https://github.com/deepseek-ai/deepseek-harness
