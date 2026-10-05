# 人工评审草稿

任务：markdown\-demo

Gate：DEGRADED；草稿状态：NEEDS_CLARIFICATION。

该结果未获人工批准，不能据此自动发布。

## 待处理问题

- REQUIREMENT\_GAP：R\-003: 重复名称是拒绝创建还是允许创建？
- UNKNOWN\_EXPECTED：R\-003: 尝试创建重复名称

原文块引用：4/4（引用数量不代表语义覆盖率）。

## TC\-001 合法整数保存

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 3\}

步骤：

1. 设置 quantity = 3
2. 点击保存

预期：允许保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-002 数量下边界

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 1\}

步骤：

1. 设置 quantity = 1
2. 点击保存

预期：允许保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-003 数量上边界

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 5\}

步骤：

1. 设置 quantity = 5
2. 点击保存

预期：允许保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-004 数量小于下界

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 0\}

步骤：

1. 设置 quantity = 0
2. 点击保存

预期：拒绝保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-005 数量大于上界

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 6\}

步骤：

1. 设置 quantity = 6
2. 点击保存

预期：拒绝保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-006 数量不是整数

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: 2\.5\}

步骤：

1. 设置 quantity = 2\.5
2. 点击保存

预期：拒绝保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-007 数量为非数字

等级：P1；状态：DRAFT

需求：R\-001

前置：\[\]

数据：\{&quot;quantity&quot;: &quot;abc&quot;\}

步骤：

1. 设置 quantity = abc
2. 点击保存

预期：拒绝保存

来源：\[&quot;L00005\-L00005&quot;\]

## TC\-008 编辑者修改草稿名称

等级：P1；状态：DRAFT

需求：R\-002

前置：\[\]

数据：\{&quot;role&quot;: &quot;editor&quot;, &quot;state&quot;: &quot;draft&quot;, &quot;name&quot;: &quot;模拟物品乙&quot;\}

步骤：

1. 设置 role = editor、state = draft
2. 将 name 改为模拟物品乙

预期：允许修改名称

来源：\[&quot;L00009\-L00009&quot;, &quot;L00013\-L00013&quot;\]

## TC\-009 查看者不能修改草稿名称

等级：P1；状态：DRAFT

需求：R\-002

前置：\[\]

数据：\{&quot;role&quot;: &quot;viewer&quot;, &quot;state&quot;: &quot;draft&quot;\}

步骤：

1. 设置 role = viewer、state = draft
2. 尝试修改 name

预期：名称只读

来源：\[&quot;L00009\-L00009&quot;, &quot;L00013\-L00013&quot;\]

## TC\-010 编辑者不能修改归档名称

等级：P1；状态：DRAFT

需求：R\-002

前置：\[\]

数据：\{&quot;role&quot;: &quot;editor&quot;, &quot;state&quot;: &quot;archived&quot;\}

步骤：

1. 设置 role = editor、state = archived
2. 尝试修改 name

预期：名称只读

来源：\[&quot;L00009\-L00009&quot;, &quot;L00013\-L00013&quot;\]

## TC\-011 尝试创建重复名称

等级：P1；状态：NEEDS\_CLARIFICATION

需求：R\-003

前置：\[&quot;已存在 name = 模拟物品甲 的记录&quot;\]

数据：\{&quot;name&quot;: &quot;模拟物品甲&quot;\}

步骤：

1. 设置 name = 模拟物品甲
2. 点击创建

预期：待澄清（原文未给出确定结果）

来源：\[&quot;L00017\-L00017&quot;\]
