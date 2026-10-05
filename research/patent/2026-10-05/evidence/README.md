# 公开专利短摘录证据包

2026-10-05重新从Google Patents公开文本核对并手工保存。每份只保留一段短引文，scope=excerpt；不是全文，也不是经过签名认证的官方副本。快照行号从1开始，与网页行号无关。原始URL也保存在bundle.json中。

| 文件 | 原文位置 | 关联候选特征 |
| --- | --- | --- |
| [D1.txt](D1.txt) | [US20170076342A1](https://patents.google.com/patent/US20170076342A1/en) 权利要求1，哈希计算步骤 | F3 |
| [D2.txt](D2.txt) | [US20070283287A1](https://patents.google.com/patent/US20070283287A1/en) 说明书重复处理段落，延迟处理 | F5 |
| [D3.txt](D3.txt) | [US20190034475A1](https://patents.google.com/patent/US20190034475A1/en) 权利要求1，候选对与局部敏感哈希 | F4 |
| [D4.txt](D4.txt) | [US20120093421A1](https://patents.google.com/patent/US20120093421A1/en) 说明书差异高亮目的段落 | F5 |
| [D5.txt](D5.txt) | [CN120910036A](https://patents.google.com/patent/CN120910036A/zh) 权利要求1，S7 | F8 |

[证据包](bundle.json)绑定上一层检索记录。短摘录仅用于展示定位与一致性检查，不足以支持完整方案对照；未给D1/F4、D4/F6附引文，程序必须保留缺口。更完整分析需回到来源阅读全文，不应通过扩大fact_ids掩盖证据不足。
