# 检索记录导入与深入评审

当前实现把已有公开文献检索记录接入同一专利材料流程。只接受独立模拟候选；公开文献元数据单独保存，不伪装成模拟数据或发明人材料。导入不进行网络访问，程序不证明文献正文、相似性判断或可专利性。

## 运行

```bash
python -m arl run examples/patent/casefile/complete.json \
  --search-record research/patent/2026-10-05/search-record.json \
  --out runs/patent-researched

python -m arl run examples/patent/casefile/complete.json \
  --search-record research/patent/2026-10-05/search-record.json \
  --policy strict --out runs/patent-researched-strict
```

本例Direct返回DEGRADED/退出码0，Strict返回BLOCKED/退出码2。两者都有交底草稿、对照表和待核对清单，均不批准发布。

## 导入契约

以[记录](../research/patent/2026-10-05/search-record.json)为完整格式示例。

- `candidate_sha256` 绑定实际传入候选文件的原始字节；格式变化也会使旧记录失效。`candidate_path` 仅为记录信息，程序不跟随该路径读取文件。对候选的修改需要人工重新检查对照并重新绑定，不能只为通过门禁机械更新哈希。
- `record_type=manual_public_patent_search`、`status=EXECUTED_LIMITED`，候选源为synthetic，文献源为public_patent_publications。新颖性/可专利性保持未判定，release_ready必须为false。
- 1–100条检索式，每条保留engine/query/outcome，未知总命中数为null。选读量不代表检索总量或同族数量。
- 1–100件选读文献：唯一id、公开编号、标题、管辖标识、公开日、访问日、URL、证据位置、披露概要、关系分析、差异/缺口、fact_ids。
- 当前仅接受与公开编号一致的 `https://patents.google.com/patent/{编号}/en` 或 `/zh` 链接。URL匹配是结构核对，不是正文真实性验证。公开日≤访问日≤检索日，法律状态保持NOT_VERIFIED。
- fact_ids必须引用候选中的真实事实编号。open_questions也必须关联事实；不从自由文本猜测对应关系。
- 缺失、过期候选绑定、错误引用、重复文献、数量或URL不一致均阻断。结构正确的导入仍保留PRIOR_ART_REVIEW_PENDING；机制/差异事实没有映射时另列FEATURE_COMPARISON_GAP。

## 输出与信任边界

| 产物 | 含义 |
| --- | --- |
| search-record.json | 导入记录的结构化快照 |
| search-import.json | 候选绑定核对，来源正文未验证，网络调用0 |
| search-plan.json | EXECUTED_LIMITED，实际导入检索式与选读量 |
| prior-art-comparison.json / .md | 文献披露概述、候选特征、分析与差异分别保留 |
| research-validation.json | 独立核对导入后内容未被阶段修改，不作语义判断 |
| research-review.json / .md | 缺口和研究问题转为OPEN条目，证据待补 |
| disclosure.md | 明示已导入有限检索，并指向对照表 |

导入数据仍是提交者提供的内容。编号、哈希、计数和格式正确，不等于来源或分析正确；当前不下载网页、核对全文、合并同族或判断完整权利要求覆盖。全部输出纳入原有manifest。导入后的缺口清单供人工补材料使用，尚无自动解决问题或审批接口。

## 本模拟候选的深入工作顺序

1. **补清机制定义。** 明确摘要字段、规范化规则、精确/近似匹配、碰撞二次确认、差异字段与原记录定位。整条记录完全相同时应如何表示“无差异”？这些是待回答的问题，不是已经存在的发明机制。
2. **补完整组合对照。** 对D1–D5逐项核查已读段落，再查看完整权利要求和相关实施例；分别标明披露、未确认、对象不同，不把多篇文献拼成“单篇已经全部披露”。
3. **建立效果证据。** 固定模拟输入，分别覆盖完全重复、关键字段相同但其他字段不同、格式差异和非重复记录。先由人工标注真值，再比较候选与明确基线的误报、遗漏、处理时间和人工复核时间；没有实测值就保持假设。
4. **再决定保护重点。** 使用前述机制、对照及实验结果由材料提供者判断是否存在具体差异；当前不把增加AI、换应用场景或保留人工确认直接写成创新点。

这轮完成的是检索接入和可追溯的深入评审入口，未代替材料提供者做发明决策，也未执行真实效果实验。

## 正文摘录与引文核对

```bash
python -m arl run examples/patent/casefile/complete.json \
  --search-record research/patent/2026-10-05/search-record.json \
  --source-evidence research/patent/2026-10-05/evidence/bundle.json \
  --out runs/patent-evidence
```

`--source-evidence` 必须与 `--search-record` 一起使用。证据包的search_record_sha256绑定检索记录的规范JSON（UTF-8、键排序、无多余空白）；修改记录内容使原包失效。每篇文献记录document_id/source_url、scope（excerpt或full_text）、provenance=manually_supplied、snapshot_path、sha256，以及带line_start/line_end/quote/fact_ids的citations。

快照路径必须在证据包目录内，绝对路径、越界路径及越界符号链接均拒绝。单份限1MiB、全部限4MiB；先检查原始字节哈希，再去BOM并统一换行，按从1开始的闭区间行号检查逐字引文。fact_ids必须属于检索记录中该文献的映射。引文、URL、哈希或版本不一致均阻断；缺文献快照和未附引文的特征明确列为缺口。

新增 `source-evidence.json` 保存逐篇核对结果，`source-snapshots.json` 保存规范文本和原始字节摘要；二者都纳入manifest和阶段独立保真校验。对照Markdown显示引文及快照行号。成功状态为LOCAL_QUOTE_MATCHED，source_authenticity_verified和semantic_support_verified始终为false。手工保存的文本可以被伪造，哈希只能证明后续一致性，不能证明网页真实性。

[公开短摘录包](../research/patent/2026-10-05/evidence/README.md)用于演示机械核对；不是全文或完整特征证据。D1/F4及D4/F6未附定位引文，运行结果保留这两个缺口。Direct降级、Strict阻断，不会把短引文匹配升格为完整披露判定。
