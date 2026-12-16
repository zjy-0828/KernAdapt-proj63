# PriChain 公开数字复算

核对 [PriChain 固定提交](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)。按[仓内核验所录决赛 PDF 第 25–26 页](../../../docs/proj63/PriChain对照与指标核验.md)的整数毫秒，两个读者等权平均降幅为 `100 × ((1−96/145)+(1−185/231))/2 = 26.8533%`。改用 145.30、230.50、96.16、184.72 ms 得 26.8404%，先合计再算得 25.2581%。技术报告对获取与释放的标签和演示不一致。

[原生测试](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/tests/rwlock/rwlock_test.c#L12-L96)有两读一写、持锁忙等和共享计时变量。[候选测试](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/tests/rb_rwmutex/rb_rwmutex_test.c#L28-L155)增加高优先级读者，锁内多次睡眠 20 ms。两项观测只支持算术复核，不能推断同负载加速、P99 或本项目目标。这里没有运行对方内核。本轮应固定参与线程、工作量和等待端点，逐请求独立计时，窗口外输出。

固定提交顶层未见 LICENSE 或 COPYING。[模块 GPL 声明](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwmutex/rb_rwmutex.c#L1-L8)按[内核许可说明](https://docs.kernel.org/process/license-rules.html#module-license)不能单独确定源文件精确许可。本次仅引用和复算，未移植代码或转存展示材料。
