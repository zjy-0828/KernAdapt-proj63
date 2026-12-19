# 全部正式对照与计时资格

按负载单列，包含全部不利对照。点开可核对逐臂分位数、极值、资源、动作与成对增减。计时项按配置和端点去重，含很短的诊断分段，不能用合格比例代替正确率。正式启动数不含预检、画像、确认和加载失败注入。

留出实验按宿主重启前后分列。前段每臂 9 次正式启动，续段 3 次。两段均未满足单一启动周期的完整计时条件，所有留出时延仅供描述。

|实验|用途|配置|正式启动|计时合格项|未合格项|
|---|---:|---:|---:|---:|---:|
|[撤销后的双锁链](chain.md)|消融|K0、K1、K2、K3、K4、K5|72|29|19|
|[安静单锁交接](quiet.md)|消融|K0、K1、K2、K3、K4、K5|72|10|26|
|[周期性高优先级请求](periodic.md)|消融|K0、K1、K2、K3、K4、K5|72|7|35|
|[共享热数据](hot.md)|消融|K0、K1、K2、K3、K4、K5|72|2|40|
|[rwsem · 普通后台](r8-ext.md)|消融|F、O、C、L|48|33|31|
|[线程态 rwlock · 普通后台](r9-ext.md)|消融|F、O、C、L|48|32|32|
|[rwsem · FIFO 后台](r8-fifo.md)|消融|F、O、C、L|48|27|37|
|[线程态 rwlock · FIFO 后台](r9-fifo.md)|消融|F、O、C、L|48|30|34|
|[新负载 · 双锁链](residual.md#initial)|留出 · 前段|A、B、C|27|0|24|
|[新负载 · 双锁链](residual.md#resumed)|留出 · 续段|A、B、C|9|0|24|
|[新负载 · 仅普通交接](handoff.md#initial)|留出 · 前段|A、B、C|27|0|18|
|[新负载 · 仅普通交接](handoff.md#resumed)|留出 · 续段|A、B、C|9|0|18|
|[新负载 · 短临界区](short.md#initial)|留出 · 前段|A、B、C|27|0|24|
|[新负载 · 短临界区](short.md#resumed)|留出 · 续段|A、B、C|9|0|24|
|[新负载 · 持续客户](clients.md#initial)|留出 · 前段|A、B、C|27|0|21|
|[新负载 · 持续客户](clients.md#resumed)|留出 · 续段|A、B、C|9|0|21|
|[新负载 · 长读段](long-read.md#initial)|留出 · 前段|A、B、C|27|0|48|
|[新负载 · 长读段](long-read.md#resumed)|留出 · 续段|A、B、C|9|0|48|
|[新负载 · FIFO 干扰](fifo-read.md#initial)|留出 · 前段|A、B、C|27|0|48|
|[新负载 · FIFO 干扰](fifo-read.md#resumed)|留出 · 续段|A、B、C|9|0|48|
|[新负载 · 安静读者](idle-read.md#initial)|留出 · 前段|A、B、C|27|0|42|
|[新负载 · 安静读者](idle-read.md#resumed)|留出 · 续段|A、B、C|9|0|42|

[统计方法](../replay.md)　[原始证据](../../../../evidence/proj63/2026-12-18-kernadapt-cooperation/)　[生成程序](../../../../tests/proj63/kernadapt-cooperation/review_tables.py)
