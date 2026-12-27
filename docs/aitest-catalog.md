# 用公开站点验证 AITest 的页面计数和同对象比对

只读访问 [Books to Scrape](https://books.toscrape.com/) 演示站。做两件事。先从十个固定分类里选择三个来回访问，再核对一次列表和详情展示的价格。这个实验的分母是十个分类，共用一套页面模板。不能把三个分类记作三个独立业务功能。

## 运行

需要 Python 3.11+、Node.js、Playwright 和 Chromium。按[实施手册](aitest-acceptance.md)安装浏览器。在仓库根目录执行以下命令。只有第一条会联网。

```bash
python -m arl catalog-ui --allow-network --max-seconds 100 --out runs/catalog
RID=$(python -c 'import json; print(json.load(open("runs/catalog/capture-receipt.json"))["run_id"])')
PIN=$(python -c 'import json; print(json.load(open("runs/catalog/capture-receipt.json"))["receipt_sha256"])')
python -m arl catalog-ui --replay runs/catalog --run-id "$RID" --receipt-sha256 "$PIN" --out runs/catalog-replay
python -c 'from pathlib import Path; assert Path("runs/catalog/catalog-review.json").read_bytes() == Path("runs/catalog-replay/catalog-review.json").read_bytes()'
```

原始记录保留在 runs/catalog/raw，包含事前清单、截图、导航、商品和展示金额投影。输出目录不可复用。读取首次结果中的摘要仅供本地演练，现场须由调度端独立留存。独立复算只读原始记录，修改衍生报告不能改变复算。

如只需检查连通性、复算和改写拦截，可直接执行 `python scripts/verify_public_catalog.py --allow-network`。它会清除临时采集包。日常 CI 在断网浏览器里用虚构条目验证同一采集器。只有直接推送 main 且提交消息包含 `[verify-public-catalog]` 才追加一次联网检查，日志只列运行结果，不上传公开站点截图。

## 判定依据

| 核对项 | 要求 |
| --- | --- |
| 范围 | 验收端预设十个分类和地址，执行前逐项匹配主页菜单。菜单变动先复核，禁止自动换样。 |
| 访问 | Travel → Mystery → Classics → Travel。每次需要选中链接、目标地址、主文档 GET 成功、可见标题、商品卡片及截图。回访保留两次记录，按分类去重。 |
| 一致性 | 在最后一个列表点击前固定商品链接、完整标题和显示金额。只比对同一 URL 和标题下的详情金额。另一商品即使同价也不能算匹配。 |
| 分级 | 覆盖 3/10、还缺 7 个分类，即使金额相符，Direct 仍为 DEGRADED，Strict 为 BLOCKED。金额不符明确阻断并保留差异。对象不明、采集中断、文件缺失或摘要不符均不生成有效比例。 |
| 边界 | 只验证两个界面的展示一致性。两个界面可能同时出错。没有后台价格真值、权限隔离或全站覆盖结论。 |

[采集器](../arl/browser/catalog.cjs)使用新建浏览器上下文，不加载登录状态，不执行站点脚本。限定同源的六次文档 GET 和有限样式资源，禁止跳转到其他地址。不接受自定义站点、任务脚本或账号。若站点限制访问，保留失败结果，不自动降级成模拟页。[验收器](../arl/acceptance/catalog.py)独立检查原始投影。演示站数据、截图和复算结果不提交到仓库。
