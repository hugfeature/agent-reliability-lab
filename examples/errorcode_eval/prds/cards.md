# 印卡

卡片未干和内容缺失共用一个提示，未干时先拒绝。拒绝后卡片状态不变。

| rule | action | fact | code | message |
| --- | --- | --- | --- | --- |
| CARD-W | print_card | wet | CARD_4 | 暂时不能印卡 |
| CARD-I | print_card | incomplete | CARD_4 | 暂时不能印卡 |
