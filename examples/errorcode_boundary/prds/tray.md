# 彩片匣

有彩片留在匣中时禁止封存。直接调用应返回约定的对外错误码，页面提前提示时不发送封存请求。两种路径均应保留原状态。

| rule | action | fact | code | message |
| --- | --- | --- | --- | --- |
| TRAY-01 | seal | occupied | DISPLAY_09 | 请先取出彩片 |
