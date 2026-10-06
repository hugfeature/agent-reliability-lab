# 中国专利补充检索与接入示例

候选为独立模拟批量记录复核方法，输入仍是examples/patent/casefile/complete.json。这里记录的是有限公开检索，不涉及公司材料。

- observations.json：宿主查询尝试、已检查中国专利CN103970722A及说明书S1–S3短摘录。快照行号属于此摘录，不是原PDF行号。
- access-log.json：CNIPA入口访问失败、独立镜像读取HTTP_503及宿主网页正文读取成功的实际边界。
- candidate_sha256绑定候选原文。程序生成检索记录、快照哈希和技术特征引用，不由模型编写引文。

公开镜像：https://patents.google.com/patent/CN103970722A/zh ，本轮读取记载公开日2014-08-06。所选片段与摘要/判重步骤相关，不能证明候选的字段差异清单或人工复核机制；这些缺口在输出保留。CNIPA官方检索未完成，没有零命中判断。

从仓库根目录运行 `python scripts/demo_patent_search.py --out out/patent-search`，可生成交底草稿、特征引文对照及Word。流程说明见docs/patent-search-adapters.md。不能据此判断新颖性、授权前景或解除Strict。
