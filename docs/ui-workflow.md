# UI 领域流程

需要核对探索过程中实际访问了哪些页面时，使用[独立验收流程](aitest-acceptance.md)。下文的 browser 后端继续负责按既定用例执行。

输入是结构化用例和同目录内的模拟 HTML 页面。执行路径：计划校验 → 浏览器操作 → 独立结果核对 → 人工评审与证据。统一模型接入之前，先验证这条确定性链路。

## 两种执行策略

| 行为 | Fast | Reliable |
| --- | --- | --- |
| 定位方式 | test_id / role / label / css | test_id / role / label |
| 断言失败 | 记录失败，继续本用例后续断言及后续用例 | 停止当前用例与后续用例 |
| 操作失败 | 停止当前用例，继续其他独立用例 | 停止全部后续用例 |
| 失败结论 | BLOCKED，不能以继续执行掩盖失败 | BLOCKED，后续标记 SKIPPED |
| 用例隔离 | 每个用例使用新浏览器上下文 | 同左 |

UI 的 `execution_policy` 与通用 `--policy direct/strict` 是不同维度。UI 断言失败对两种通用 Policy 都阻断。Reliable 目前不包含自动修复定位器、自动恢复页面状态或崩溃续跑；重新执行同一任务可做回归，但不是从断点恢复。

## 输入契约

见 [正常示例](../examples/ui/browser/pass.json)。公共 envelope 不变，另需：

- `backend: browser`；不指定 backend 时兼容旧模拟观察格式。
- `fixture`：相对任务 JSON 所在目录的 `.html` 文件；不允许逃出该目录。此版不接受远端网站 URL。
- `execution_policy`：fast 或 reliable，默认 reliable。
- `sources`：模拟需求规则映射；每个用例必须有有效 source_refs。
- `ui_cases`：用例 id/title/source_refs/steps；每例至少一条明确断言。
- `action_timeout_ms`：100–5000，默认 1500。

支持操作：fill、click、select、check、uncheck；断言：assert_text、assert_value、assert_visible、assert_enabled。操作数据只包含固定动作、定位器和值，不接受 eval、任意脚本或 shell。页面中的 JavaScript 是模拟页面自身代码，仅使用可信的自建 HTML。

Locator 格式为 `{by, value}`；role 额外需要 name。role 与 label 使用精确匹配，多个元素匹配会失败。不存在的元素不会被当作 visible=false 的成功结果；要检查隐藏状态，应提供存在但隐藏的元素。

上限：20 用例、100 步操作、1 MiB HTML。断言在动作超时范围内轮询最终观察值。只有断言会轮询；不会自动重放失败的保存/点击等副作用动作。

## 运行与证据

```bash
npm ci --ignore-scripts
npx playwright install chromium --only-shell
python -m arl run examples/ui/browser/pass.json --out runs/ui-good
python -m arl run examples/ui/browser/bug-fast.json --out runs/ui-bug-fast
python -m arl run examples/ui/browser/bug-reliable.json --out runs/ui-bug-reliable
python scripts/verify_ui.py
```

两条 bug 命令预期退出 `2`。Fast 检出一条失败后仍执行另一条正常用例；Reliable 将另一条标为 SKIPPED。缺陷由模拟页面的数量上限从 5 改成 6 引起，测试预期不变。

输出 `ui-plan.json`（含 fixture 指纹）、`ui-execution.json`、`ui-summary.json`、`ui-report.md`。每个已执行用例在 `ui/<case-id>/` 下保存 `final.png`、`dom.html`、`actions.jsonl`、`trace.zip`。DOM 最多保存 1 MiB，截断状态在执行结果标明。manifest 覆盖这些嵌套证据文件。

执行前会再次核对 HTML 指纹。独立核对阶段比较计划与实际步骤、明确预期和观察值、已执行数量与证据存在性；不会把未执行的用例算作通过。

截图为用例结束时截图；逐步屏幕与 DOM 快照查看 trace：

```bash
npx playwright show-trace runs/ui-good/ui/UI-valid/trace.zip
```

使用方式参考 [Playwright Library](https://playwright.dev/docs/library) 和 [Trace Viewer](https://playwright.dev/docs/trace-viewer)。

## 执行边界

浏览器运行在固定 Node 子进程里，Python 对子进程执行硬时间限制，超时终止进程树。Unix 使用进程组，Linux还追踪脱离进程组的固定浏览器后代；Windows使用taskkill，路径尚未在本项目CI验证。硬中断时 trace 或最终截图可能不完整，仍保留已经写出的操作记录与 Harness 阻断结果。

浏览器上下文使用全新存储、离线设置、路由拦截与禁用下载；不复用用户浏览器会话。它不是操作系统安全沙箱，也不是运行任意不可信 HTML 的承诺。当前不接真实网站、账号、凭据和生产副作用。

页面截图与运行记录保存于本地 runs（Git 忽略）。本仓库的页面、规则和用例全部从零模拟。


## 同一工具契约中的UI入口

`ui.check`只复核模拟观察；`ui.execute`运行上述浏览器适配器，强制提供内联fixture_html和Fast/Reliable策略。共享ToolSession负责权限、预算、取消和调用日志，领域适配器复用已有阶段、关闭自动重试。示例：

```bash
python scripts/demo_domain_tools.py browser --fixture pass --policy fast --out runs/tool-ui-pass
python scripts/demo_domain_tools.py browser --fixture bug-reliable --policy reliable --out runs/tool-ui-bug
python -m arl tools inspect runs/tool-ui-bug
```

UI报告位于ui-browser/ui-report.md，原始执行证据位于ui-browser/domain/ui/；调用结果中的artifacts包含ui-plan、ui-execution和ui-summary。正常执行后保存截图、DOM、actions和trace。取消/超时仍保留已写出证据，调用状态为CANCELLED/TIMED_OUT，不能伪造领域通过。

Playwright的Chromium会另建进程组，因此仅杀Python/Node进程组不足以保证清理。本版在Linux以唯一继承标记及/proc父子关系识别固定工作进程拥有的后代，核对启动时间/PID命名空间后终止并检查静止。原离线浏览器入口也复用该清理原语；不承诺任意恶意程序、隐藏标记、Windows或其他平台的同等进程隔离保障。`scripts/verify_ui.py`保留旧3场景，另验证工具Fast/Reliable成功与缺陷、真实浏览器取消/超时及无存活归属进程。
