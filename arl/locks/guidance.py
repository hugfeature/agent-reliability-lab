"""Default investigation prompts. These are hypotheses, never mandatory policies."""

QUESTIONS = {
    'edit': '两人基于同一快照覆盖同一字段，能否拒绝过期写入或显式合并？',
    'delete': '编辑后提交旧删除或作废请求，能否识别中间变更？',
    'transition': '审批时单据仍处于原状态但金额已经变化，审批依据是否仍有效？',
    'detail': '明细变更会让整单操作依据失效吗，父子版本分别保护哪些字段？',
    'batch': '导入修改后旧页面能否覆盖新数据，部分失败能否逐行识别？',
    'delta': '扣减条件和更新是否原子，余额不足及重试会怎样处理？',
    'async': '消息迟到、重复或乱序时是否会回退已生效的状态？',
    'create': '新增是否需要唯一约束或请求幂等，是否含更新既有数据的分支？',
}
HINTS = (
    ('delete', ('delete', 'remove', '作废', '删除')),
    ('transition', ('approve', 'reject', 'archive', '审核', '审批', '驳回', '归档')),
    ('detail', ('detail', 'lineitem', '明细', '子表')),
    ('batch', ('batch', 'import', '导入', '批量')),
    ('delta', ('consume', 'debit', '扣减', '领用')),
    ('async', ('event', 'message', '异步', '消息')),
    ('create', ('create', '新增')),
)


def investigation(write, cfg, action):
    terms = [write['type'], action or '', *cfg['actions'].get(action, [])]
    hint = ' '.join(terms).casefold()
    scenarios = [k for k, words in HINTS if any(word in hint for word in words)] or ['edit']
    return [{'scenario': k, 'question': QUESTIONS[k]} for k in scenarios]
