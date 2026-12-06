# PriChain 公开归档与本项目对照

PriChain 是 2025 全国大学生操作系统比赛功能设计赛一等奖项目。它给出了三种可单独构建的锁，以及原生锁对照示例。决赛演示的 **26.85% 可以从两行表格复算**。同一归档对这两行计量的解释互相冲突，因此这个数字可用于介绍历史工作，不能作为本项目读写锁的验收线，也不能作为本项目已经达到的收益。

## 来源与版本

[官方获奖名录](https://github.com/oscomp/os-competition-info/blob/main/os-funtion-winners.md)列出的队伍为华中科技大学 PriChain，参赛题号 proj62。[2025 题面](https://github.com/oscomp/proj62-linux-lock-priority-inheritance#readme)与[本项目留存的 2026 西北赛区 proj63 题面](../../evidence/proj63/2026-12-06-route-review/official/live-topic.json)分别识别两个赛项。[获奖项目归档](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)固定为 `74f8f597ff8665265832a959b5d7253a46af9684`，Git tree 为 `6b0c1435d7b54be7c7d6101249dae6cc7bc95453`。技术报告[记载](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/proj62-Linux%20%E9%94%81%E4%BC%98%E5%85%88%E7%BA%A7%E4%BC%A0%E9%80%92.md#L451-L459)换用 Linux 4.19.325。本项目这几阶段的客体为 Linux 6.18，两者未在相同机器、内核、配置和负载上复跑。

## 三个宏各打开什么

| 归档中的配置 | 被纳入构建的目录 | 可从归档验证的作用 |
| --- | --- | --- |
| [`CONFIG_RB_MUTEX`](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_mutex/Kconfig) | `rb_mutex/` | 自定义互斥锁，单独导出 `rb_mutex_*`。 |
| [`CONFIG_RB_RWSEM`](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwsem/Kconfig) | `rb_rwsem/` | 自定义读写信号量，测试使用对应入口。 |
| [`CONFIG_RB_RWMUTEX`](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwmutex/Kconfig) | `rb_rwmutex/` | 自定义读写互斥锁，对外接口使用 `struct rb_rwmutex *`。 |

三个 Kconfig 项均为 `tristate`，都写有 `depends on MODULES`。[驱动目录的 Kbuild](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/Makefile#L3-L6)按上述配置选入相应实现。读写互斥锁的 [头文件](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/include/linux/rb_rwmutex.h#L4-L16)和[导出函数](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwmutex/rb_rwmutex.c#L39-L62)均使用新的类型和函数名。归档没有显示既有 `rwlock_t`、IRQ 或 BH 临界区在开宏后自动切换实现。自定义读写互斥锁调用 `rb_mutex_*`，其 Kconfig 本身未声明 `depends on RB_MUTEX`。核对了源码关系，没有实编所有三态组合。

**可用语义的边界。** [读写互斥锁](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwmutex/rb_rwmutex.c#L10-L43)用一把 `rb_mutex` 保护计数，首个读者取得另一把 `wr_lock`，末个退出的读者释放它。后端[只允许当前 owner 解锁](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_mutex/rb_mutex.c#L606-L619)。据此有一个可复核的交错：两个任务 R1、R2 按此顺序获读权，R1 先退，R2 最后退出并尝试解锁。后端在 owner 校验处返回，`readers` 已归零，`wr_lock` 仍属于 R1，后来的写者可能无法前进。这是静态源码审查，未在原队客体复现。只要读计数仍为正，新读者也可加入，归档路径未给等待写者设等待上界。后端[会改变任务调度策略并恢复](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_mutex/rb_mutex.c#L187-L235)。上述记录没有证明同时给全部共享持有者捐赠，也没有证明与非 RT 原生自旋读写锁在原子、硬中断等上下文等价。

## 26.85% 如何得到

[决赛 PDF 第 25–26 页](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/Prichain%2B%20%E5%8D%8E%E4%B8%AD%E7%A7%91%E6%8A%80%E5%A4%A7%E5%AD%A6.pdf#page=25)把如下两行标为原生与候选的读锁等待时间。PDF 的 SHA-256 为 `eaf1ee090d64640fc8981fb8b3f4eff78c75a8854d93ab3af79536fe77257302`。

| 读者 | 演示中的原生值 | 演示中的候选值 | 由整数毫秒算得的降幅 |
| --- | ---: | ---: | ---: |
| R1 | 145 ms | 96 ms | 33.7931% |
| R2 | 231 ms | 185 ms | 19.9134% |

两项相对降幅等权平均为 **26.8533%**，恰好能复现[项目摘要](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/README.md#L24-L30)的舍入值。沿用 PDF 更细的 145.30、230.50、96.16、184.72 ms，两项相对降幅等权平均为 26.8404%。将这四个值先汇总再求等待时间降幅得到 25.2581%。两个读者的观测不能用来估计 p99、独立启动之间的变异或任一应用的吞吐提升。

[技术报告同一节](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/proj62-Linux%20%E9%94%81%E4%BC%98%E5%85%88%E7%BA%A7%E4%BC%A0%E9%80%92.md#L1212-L1308)把原生 R1、R2 的获取列为约 1.45、2.31 ms，把 145、231 ms 列作候选的读锁获取，96、185 ms 列作候选的释放。后两组列出的时间标签还出现结束早于开始。夹具也有实质差异。[原生夹具](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/tests/rwlock/rwlock_test.c#L12-L96)启动两读一写，持锁忙等，多个线程共用起止时间变量。[候选夹具](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/tests/rb_rwmutex/rb_rwmutex_test.c#L28-L155)启动两名低优先级读者、一个写者和一名额外高优先级读者，临界区含多次 20 ms 睡眠。两边均有计时窗口中的日志。因此可以核对演示的算术，无法据此认定这是两个同负载、同一获取延迟指标的可重复估计。

## 许可证与复用范围

[2025 题面](https://github.com/oscomp/proj62-linux-lock-priority-inheritance#license)标 GPL-2.0。获奖仓库此版本的顶层树没有 LICENSE 或 COPYING，三个实现文件各写有 `MODULE_LICENSE("GPL")`，例如[读写互斥锁](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/drivers/PriChain_codes/rb_rwmutex/rb_rwmutex.c#L1-L8)。内核[许可说明](https://docs.kernel.org/process/license-rules.html#module-license)区分模块加载器标志和源文件的精确许可。以上记录不足以替每个源文件、图稿或演示材料确认具体再分发条件。本次只引用归档、对照设计和复算已公开的小表，没有移植第三方代码或转存其演示材料。

本项目仍应按实际接口和本机数据验收。阶段二用真实数据库事务报告服务表现，阶段三在已选普通读写信号量上辨别读者顺序捐赠、写 owner 和恢复，阶段四把显式可睡眠读写锁与保持原行为的原生 IRQ/BH 路径分栏。任何与 PriChain 的横向性能结论均需要另做相同负载、相同统计口径的对测。
