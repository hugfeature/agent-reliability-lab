# 首版验证记录

## 0.3 UI 与专利领域增量

2026-10-05，Python 3.12.14：本地 **78 项回归、13/13 离线命令行示例通过**。UI 新增计划校验、Fast/Reliable、固定子进程执行器、硬超时和截图/DOM/Trace 证据；专利新增材料引用核对、候选、未执行检索计划、交底草稿与独立材料保真校验。

本地 Chromium 下载未成功，因此真实浏览器验证在 GitHub Actions 执行。代码提交 `3b2ccec` 的 [CI 运行](https://github.com/hugfeature/agent-reliability-lab/actions/runs/37282000927) 中，Python 3.11/3.12 回归与独立 browser-verification 均通过，真实浏览器矩阵 3/3 通过：

| 页面与策略 | 通过 | 失败 | 未执行 | Gate |
| --- | --- | --- | --- | --- |
| 正常页面 / Reliable | 2 | 0 | 0 | NEEDS_REVIEW |
| 上限缺陷 / Fast | 1 | 1 | 0 | BLOCKED |
| 上限缺陷 / Reliable | 0 | 1 | 1 | BLOCKED |

已下载 browser-evidence 核验三组 manifest，全部匹配；已查看失败截图和操作记录，确认输入 quantity=6 后页面错误显示“保存成功”，断言与预期“数量必须为1到5的整数”不一致。该证据来源于浏览器实际操作，不是预先写入观察值。CI artifact 保留7天，过期可用同一脚本重建。

专利例子全部模拟，未做真实检索、效果试验或可专利性判断；模型调用仍未接入。测试用例继续保留共用链路的 Direct/Strict，策略边界见 policies.md。

## 0.2 文件交接增量

2026-10-05，Python 3.12.14：`python scripts/verify.py` 验证 **56 项回归、10/10 命令行示例**。Markdown 请求经过固定参考响应导入，生成 11 条用例和可读 review.md；Direct 保留缺口，Strict 阻断。

新增回归覆盖请求绑定、伪造引文、选段外引用、原文与请求变更、未映射原文、额外发布字段、严格 JSON、输入和上下文预算、章节选择、换行规范化、Markdown 转义和 CLI 文件交接。修复了 cases 与 Requirement IR 共享可变列表/字典的问题，用嵌套字段篡改回归验证独立校验不会被同步改写。

增量不包含实际外部模型调用；固定响应标识为 reference-fixture，不用其通过率推断模型质量。下面保留 0.1 的基线记录。远端 CI 结果以当前提交的 Actions 为准。

日期：2026-10-05。实际验证环境：Python 3.12.14，Linux。以下记录对应此提交包含的代码和模拟输入。

## 自动验证

执行 `python scripts/verify.py`：**30 项回归通过，8/8 命令行示例通过**。

覆盖正常用例、跨章节来源、Direct 保留未知、Strict 阻断缺口、错误来源、重复编号、范围错误、畸形字段、非模拟声明、阶段预算、耗时预算、有限重试、重试失败状态回滚、一般异常停止、结构化产物保留、独立校验发现预期篡改和用例丢失、CSV 字段与空行、UI 正反断言、候选材料未评估标记、产物哈希以及输出目录不可覆盖。

| 模拟输入 | 策略 | 最终 Gate | 退出码 |
| --- | --- | --- | --- |
| 正常数量规则 | direct | NEEDS_REVIEW | 0 |
| 跨章节状态与权限 | direct | NEEDS_REVIEW | 0 |
| 重复名称规则缺口 | direct | DEGRADED | 0 |
| 正常数量规则 | strict | NEEDS_REVIEW | 0 |
| 重复名称规则缺口 | strict | BLOCKED | 2 |
| UI 观察符合预期 | direct | NEEDS_REVIEW | 0 |
| UI 观察不符合预期 | direct | BLOCKED | 2 |
| 候选专利材料 | direct | DEGRADED | 0 |

## 交付检查

- 目录包含共享契约、Runtime、三类领域适配器、六份模拟输入、回归、验证脚本和文档。
- README 与输入文档中的相对文件链接检查通过。
- 逐份检查六份输入，来源均为从零构造的 `synthetic` 示例。
- 检查代码、文档和例子：未导入真实文档、专有业务规则、内部代码、公司标识或真实专利材料；辅助关键词扫描未发现相关标识和常见密钥模式。关键词扫描不证明内容已自动脱敏。
- JSON/CSV 未把缺口编造为确定结果；所有模拟运行保持 `release_ready=false`。

## 验证限度

只验证离线契约、输出结构和失败处理，没有验证真实 PRD、真实模型质量、真实浏览器执行、业务覆盖完整性或专利价值。Python 3.11 未在本地执行；仓库提供 Python 3.11/3.12 的 GitHub Actions 配置，远端实际结果以 Actions 为准。

耗时检查不是强制中断；进程崩溃恢复与 Resume 未实现。阶段事件用于证据追踪，不能宣称可恢复检查点。新增适配器后应补充相应真实失败回归，不能把这次模拟通过外推为上线可靠性。

## 检索导入验证（2026-10-05）

新增15项检索导入回归，共93项通过；离线CLI矩阵15/15通过。覆盖候选变化、未知特征、文献重复、URL/编号不一致、日期顺序、计数错误、越权审批、导入后篡改及Direct/Strict状态。已检查生成交底、特征对照和深入核对清单。来源正文未联网独立验证，未评判新颖性或执行效果实验。

## 本地正文证据验证（2026-10-05）

新增11项回归，共104项通过；离线CLI矩阵17/17通过。检查引文伪造、行号错误、快照篡改、记录变更、路径及符号链接越界、特征错引、缺失文献和换行规范化。5份公开短摘录全部匹配，D1/F4及D4/F6缺口仍显式保留。此结果不证明来源真实性或语义支持，不代表已核对全文。

## DeepSeek Harness插件最小接入（2026-10-06）

Python109项回归与17/17离线CLI示例通过；插件7项Node测试使用实际安装的dsh-tools@0.0.1-rc.1及Cordis4.0.4通过。覆盖注册、调用、输出校验、Strict领域结果、取消和卸载清理。Python能力与离线领域产物一致，不调用原Harness。完整dsh CLI/Web宿主与真实模型调用尚未验证。该插件已于2026-10-07移除；现在使用[项目工具入口](tool-runtime.md)。

## 2026-10-06 专利检索适配

120项Python测试、9项插件Node测试及17项离线CLI场景通过。新增验证覆盖宿主检索准备与导入、行号引文、快照与候选错绑、伪造quote拒绝、正文HTML解析、网络失败/大小限制、Word XML与草稿状态保全。Direct/Strict重放示例分别输出DEGRADED/BLOCKED。

CNIPA入口的当前环境访问超时，未获得官方查询结果；插件直接镜像读取返回HTTP_503，成功正文阅读来自宿主网页读取工具。HTML成功解析只通过合成fixture验证；没有完整DeepSeek模型/浏览器端到端实测，也未得到召回率指标。详见patent-search-adapters.md与research/patent/2026-10-06/access-log.json。

## 项目独立工具运行（2026-10-07）

136项Python回归通过，其中16项新增工具测试覆盖：版本化目录与CLI批次、输入/输出契约、工具范围与联网准入、重复参数与ID、预算、预取消、活动调用关闭、超时进程等待、进程非零退出、无效/超大输出、产物路径与Word/哈希清单、日志截断及坏序号。17/17原离线CLI场景与2/2独立工具专利重放通过。Direct为COMPLETED/DEGRADED，Strict为COMPLETED/BLOCKED；工作进程均回收，结果不自动重试。

已检查独立执行的事件日志、调用结果、交底/特征对照Markdown、Word及清单。新增请求示例仍使用独立模拟候选；观察重放只包含已记录的公开短摘录。移除了DeepSeek宿主插件与相应Node CI任务；保留Python 3.11/3.12与原浏览器CI。

当前取消回归验证了直接工作进程的实际终止与等待；另验证POSIX工作进程已退出时，其进程组内后代仍会终止。不声称验证逃逸后代、Windows进程树或任意命令沙箱。fsync日志不构成掉电下的全事务保障；残缺调用标INTERRUPTED，不能自动resume。旧阶段Runner的时间限制仍是阶段边界检查。

本批未调用真实模型、未发起新的CNIPA查询，未在本地安装/重跑Playwright。镜像解析成功仍由合成HTML测试证明，真实网络限制沿用2026-10-06记录。Word为基础段落输出，未声称复杂排版完成。实现提交3617c43的[GitHub Actions运行37551123656](https://github.com/hugfeature/agent-reliability-lab/actions/runs/37551123656)已完成：Python 3.11、Python 3.12及浏览器任务全部success。浏览器任务验证已有UI执行器，不代表专利浏览器或模型端到端完成。


## 用例与UI统一工具契约（2026-10-07）

本地150项Python回归通过（新增14项领域工具回归），17/17原离线CLI场景、8/8工具示例通过。包含用例normal/gap×Direct/Strict、模拟UI观察成功/失败及专利重放。已比较用例IR、coverage、cases与原适配器产物，Strict仍保存未知预期和CSV草稿；三个领域可在同一ToolSession顺序运行。

新增输入范围、跨领域/非模拟拒绝、UI策略冲突、内联HTML必填、Reliable拒绝CSS、调用者fixture路径不读取、工作产物预算与三领域权限检查。实际固定测试工作进程的脱离进程组后代也已验证清理。Linux归属扫描支持PID命名空间映射；没有把进程组单独当作Chromium清理证明。

本地Playwright 1.62.1可加载，Chromium headless shell下载返回无效ZIP，未取得本地真实浏览器成功证据。实现提交4603ece的[CI运行37554020794](https://github.com/hugfeature/agent-reliability-lab/actions/runs/37554020794)已实际完成，Python 3.11/3.12及浏览器任务均success。已读取浏览器任务日志：原3场景、工具4种策略场景、真实浏览器取消/超时2场景全部通过。取消输出CANCELLED、超时输出TIMED_OUT，归属工作进程和Chromium后代无存活，已写出的actions在清单中保留。中断时保留部分actions与清单，不能宣称trace完整或领域通过。无真实模型、真实网站、公司材料或新增专利联网检索。

## AITest 独立验收 · 2026-12-27

[实施手册](aitest-acceptance.md)提供复算命令。首个实现提交 3bee72f 的[验证运行](https://github.com/hugfeature/agent-reliability-lab/actions/runs/52029442450)中，Python 3.11、3.12 及 Chromium 三项检查均通过。原有 9 个浏览器场景全部通过。[浏览器日志](https://github.com/hugfeature/agent-reliability-lab/actions/runs/52029442450/job/160872093003)还记录了以下真实浏览器操作，页面和服务为虚构应用。

| 控制实验 | 访问页 | 有关联操作的页 | 已比对页 | Gate |
| --- | --- | --- | --- | --- |
| 五次访问并虚报十页 | 3 | 1 | 1 | DEGRADED |
| 十页只打开 | 10 | 0 | 0 | DEGRADED |
| 页面把 OPEN 显示为 CLOSED | 3 | 1 | 1 | BLOCKED |

后续独立换数据发现，详情页为 S2，请求和回查均为 S1 时，首版会将三项都记为 1。已把页面、请求路径、请求对象及回查对象一同核对。新增两条 Python 回归，覆盖错单及同一详情模板内跳转至其他对象。修复后本地 187 项 Python 测试、17 个原离线场景和 8 个工具场景通过。浏览器脚本增加十页逐一比对和详情错单两组实验，两组结果以修复提交的 CI 为准。

本地缺少 Chromium，已核对启动失败时回执为不完整且不生成正式覆盖报告。离线示例截图使用可辨识的测试字节。真实采集只覆盖 Chromium 对模拟应用执行的有限动作，没有访问外部站点或公司服务，未验证操作系统身份隔离。
