# 展箱入库

收起展箱时先检查操作资格，再查冻结，最后查外借。任一条件成立即拒绝，展箱状态保持不变。

| rule | action | fact | code | message |
| --- | --- | --- | --- | --- |
| BOX-R | stow | restricted | BOX_1 | 当前角色不能收箱 |
| BOX-F | stow | frozen | BOX_7 | 展箱暂不可收起 |
| BOX-L | stow | on_loan | BOX_7 | 展箱暂不可收起 |
