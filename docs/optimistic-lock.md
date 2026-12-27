# 乐观锁检查与旧版本覆盖复核

一张虚构的展品卡由编辑服务与批量交换服务共同维护。两位编辑同时打开时，后提交者会被拒绝。但批量导入没有推进版本，先导入再用旧页面保存，会把刚导入的估值覆盖掉。这个实验专门检验只看单份需求或一个服务会漏掉什么。

[Skill](../skills/optimistic-lock-audit/SKILL.md) · [私有接入和验收计划](lock-integration.md) · [模拟配置](../examples/locks/audit.json) · [回归测试](../tests/test_optimistic_lock.py)

## 先跑一次故障对照

Python 3.11+，仅标准库，在仓库根目录执行。每次换一个输出目录。下面的评测命令在临时 SQLite 内实际执行支持的 SQL，再用固定标签检查观察值。

```bash
python scripts/evaluate_locks.py --out runs/lock-eval
```

评测脚本应返回 0，内部任务的 Gate 应为 BLOCKED。两者同时成立说明预置的违规现象被查出来了。打开 `runs/lock-eval/locks.md` 看写入与组合，`trials.json` 查看两次读取、参数、影响行数和回查。对应 [固定标签](../examples/locks/gold.json) 如下。

| 先写 | 持有旧值的后写 | 观察 | 解释 |
| --- | --- | --- | --- |
| 编辑 | 编辑 | STALE_REJECTED | 先写推进版本，后写影响零行，前值保持 |
| 导入 | 编辑 | OVERWRITE | 后写虽检查版本，先写未使旧版本失效 |
| 编辑 | 导入 | OVERWRITE | 导入只按 ID 覆盖 |
| 导入 | 导入 | OVERWRITE | 两次写入均未保护原始版本 |
| 颜料箱领用、归档的四种组合 | 同对象 | NOT_RUN | 库存扣减与 ORM 操作超出该单字段重放范围 |

三次覆盖来自同一个有问题的导入入口。不能将三个可复现组合计作三个独立缺陷。负对照在测试中把导入替换为含校验和版本推进的写入，四个展品卡组合均应拒绝旧值。

## 按任务运行

```bash
python -m arl locks init examples/locks/audit.json --cache runs/lock.db --out runs/lock-base
python -m arl locks scan examples/locks/audit.json --service ingest --cache runs/lock.db --out runs/lock-service
python -m arl locks scan examples/locks/audit.json --prd requirements/edit.md --cache runs/lock.db --out runs/lock-prd
python -m arl locks scan examples/locks/audit.json --module catalog --object exhibit --out runs/lock-scope
python -m arl locks diff examples/locks/audit.json --baseline runs/lock-base --cache runs/lock.db --out runs/lock-delta
python -m arl locks verify examples/locks/audit.json --out runs/lock-trial
```

最后一条故意退出 2。无变更的 diff 应选中零个写入点。也可用 `python -m arl run examples/locks/audit.json --out runs/lock-run` 运行合成全量静态检查。锁专项直接接入共享 Harness 的领域管线，未向受管子进程工具开放本地源码目录。

- `init` 建立清单和结构化事实。缓存是可选的，未传时仅在内存内使用。持久缓存按解析器版本、词表、路径、类别和文件内容寻址。每批最多 32 个文件，一批提交一次，重启时沿用已提交记录。默认两个解析线程，可设 `--workers 1..8`。
- `scan` 解析当前快照，从后端写入位置反查对象、动作、前端和 PRD。范围交集决定焦点。只要某个入口是焦点，就纳入同对象的所有其他入口和两种先后顺序，保留同入口相互冲突。组合是保守候选，可能涉及互不冲突的字段。
- `diff` 核验旧目录的 inventory 文件摘要，比较新旧文件清单，追踪删除及改名前后的对象。词表、策略、配置、公共组件和无法确定归属的文件变更触发全局重评。仍遍历并读取源文件确认内容，节约的是重复解析和后续检查。缓存本身无可信签名，只在可信私有目录复用。手工修改过基线或缓存时请重新建库。
- `verify` 也会重新扫描当前快照，不沿用旧结论。每对写入在独立内存库中按 A 读、B 读、A 提交、B 持旧版本提交、回查的次序执行。没有同时调度线程，无法判断锁等待和死锁。未启动前端、ORM、触发器、消息队列或线上数据库。只支持同一表的独立 .sql 更新，模板见 [编辑](../examples/locks/editor/edit.sql) 和 [导入](../examples/locks/bulk/import.sql)，命名参数取小写。其他语句记为 NOT_RUN。
- `--policy direct` 保留缺口并降级，`--policy strict` 有缺口即阻断。已配置拒绝策略与试验覆盖或假成功相冲突时两种策略都阻断。退出 2 还可能是输入或预算失败。退出 0 包含 DEGRADED 和 NEEDS_REVIEW，均不批准发布。Harness 默认 30 秒，在阶段边界检查，用 `--max-seconds 180` 调整。

## 如何核对结果

| 产物 | 先看什么 |
| --- | --- |
| inventory.json / indexing.json | 文件摘要、来源类别、对象归属、解析次数、命中和索引耗时 |
| changes.json | 新旧差异路径、删除、受影响对象、是否全局重算 |
| facts.json / gaps.json | 文件和行号、提取片段与无法解析原因。init 包含全部事实，其他模式聚焦选中范围 |
| writes.json | 写入点、服务、动作、默认调查问题、策略层级、静态线索、关联数 |
| packs.json / proposals.json | 每个写入点的上下文和引用，包外内容数量，回填假设与未评审项 |
| pairs.json / trials.json | 当前页有序组合及复核结果。未执行与拒绝旧值单独计数 |
| lock-report.json / locks.md | 独立分母、遗漏、额外入口、关联数、分页、实测情况、应用未验证标记 |
| events.jsonl / result.json / manifest.json | 每阶段耗时与终止位置、策略门禁、文件摘要 |

`expected_writes` 来自独立清点。未提供时 recall 为 null。写入发现率是清单命中数除以清单长度，不衡量缺陷检出率。缺口清单包括焦点之外的全局源问题。重点检查未归属入口、复杂 SQL、ORM 旁路、状态保护范围、旧版本替换、异常吞掉、未使用行数和盲目重试。

单页组合上限由 pair_limit 控制。报告中 pairs + omitted_pairs 是当前范围的组合总数，omitted_pairs 包含之前的页。按 next_offset 追加 `--pair-offset N`，沿用原模式、范围和快照。按有序写入点对去重，快照变化时从头开始。被截断的证据保留计数，禁止将部分结果当作全量。

## 可复核的规模实验

```bash
python scripts/benchmark_locks.py --documents 2100
python -m unittest discover -s tests -p test_optimistic_lock.py -v
python scripts/verify.py
```

规模脚本生成 100 个对象、每对象 2 个写入、1 份共享组件及 2,100 份短说明，在临时目录校验全量、无变化、单文件变化和公共变更。输出的 seconds 包含本机读取、分析、Harness 及写报告。没有模型调用。长文档、多语言工程、真实调用图和外部模型的成本需另测。

## 技术依据

- [Jakarta Persistence 3.2](https://jakarta.ee/specifications/persistence/3.2/jakarta-persistence-spec-3.2) 的 3.5 与 4.11 说明版本校验和批量更新的边界。
- [RFC 9110 §13.1.1](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1) 说明 If-Match 如何保护请求对应的原始表示。
- [SAP RAP ETag](https://help.sap.com/docs/abap-cloud/abap-keywords/rap-etag) 是业务对象并发保护的一种实现参考。

这些资料用于设计调查问题，不能据此断定所有业务必须有名为 version 的字段。
