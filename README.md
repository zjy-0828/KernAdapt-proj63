# KernAdapt · Linux 锁优先级传递

**2026 年全国大学生计算机系统能力大赛操作系统设计赛 · 西北区域赛功能挑战 · proj63**

新疆大学　·　-xju-　·　周璟逸、李睿林、程杨旭辉

[技术文档](proj63-Linux锁优先级传递.md)　[赛题要求与实现](evidence/proj63/2026-12-16-latency/acceptance/topic.md)　[实验报告](evidence/proj63/2026-12-16-latency/README.md)　[数据与复现](evidence/proj63/2026-12-16-latency/reproduce.md)

## 项目简介

当低优先级线程持有锁时，中优先级线程可能抢占它，使正在等锁的高优先级线程迟迟无法运行。这种现象称为**优先级反转**。

我们在 Linux 6.18 上为 **mutex、rwsem 和显式线程态 rwlock** 实现了优先级继承。高优先级线程阻塞后，内核沿等待链提升持锁者的有效优先级。锁释放或请求取消时，内核保留仍然有效的捐赠，逐级恢复优先级。

KernAdapt 还支持锁竞争下的协同调度（LockCoop，含 LockBoost 和 LockNest）、工作流调度（FlowCausal）和资源控制。

## 与 Linux 原生锁的时延对比

测量高优先级线程从**发起请求到获得锁**的完整等待时间。下表列出六个代表性竞争场景的 P99。以第一行为例，使用普通 mutex 时，等待时延的 P99 为 14.68 ms，启用 KernAdapt 后为 4.29 ms。

| 锁类型 | 竞争场景 | Linux 6.18 P99（µs） | KernAdapt P99（µs） | 等待时延降幅 |
|---|---|---:|---:|---:|
| mutex | [经典优先级反转](evidence/proj63/2026-12-16-latency/acceptance/case-1.png) | 14,677.31 | 4,287.57 | **70.68%** |
| mutex | [多等待者竞争](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) | 8,272.94 | 4,181.07 | **49.54%** |
| mutex | [双锁链式传递，持锁者受干扰](evidence/proj63/2026-12-16-latency/acceptance/case-3.png) | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem | [写者等待另一名受干扰的写者](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem | [写者等待两名各自受干扰的读者](evidence/proj63/2026-12-16-latency/acceptance/case-12.png) | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock | [读写混合竞争，启用辅助服务](evidence/proj63/2026-12-16-latency/acceptance/case-18.png) | 3,172.04 | 1,841.32 | **41.87%** |

每项安排 12 个配对区组。每个实现在每组中独立冷启动，预热 256 次后测量 1,024 次争用。时延列取各次启动 P99 的中位数。降幅列先算每组相对原生锁的降幅，再取中位数。六项均通过计时检验，且每项均有 12 个区组改善。

[时延对照图](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)　[工作量、分位数和最大值](evidence/proj63/2026-12-16-latency/acceptance/showcase.md)　[全部场景及计时检验](evidence/proj63/2026-12-16-latency/acceptance/qualified.md)

**配置与适用范围**　前五项使用默认配置 F。最后一项使用配置 L，在同一锁实现上启用辅助服务。该场景的服务[实际派发次数为零](evidence/proj63/2026-12-16-latency/acceptance/six-serial.png)，高优先级写者大多先于早到的读者获锁。41.87% 反映该配置下写者等待的变化，不能单独归因于辅助服务。所有任务完成时间的 P99 在同一场景中增加了 13.83%。

**适用边界**　[两名读者同时受干扰时](evidence/proj63/2026-12-16-latency/accept/README.md)，每名读者执行 480 万次递推。线程态 rwlock 的 P99 在默认配置下比原生高 95.91%，启用辅助服务后仍高 5.28%。[不同负载下的退化与未达标结果](docs/已知问题与适用范围.md)另列说明。

## 三类锁的核心设计

| 核心模块 | 要解决的问题 | 实现方法 |
|---|---|---|
| [mutex](proj63-Linux锁优先级传递.md#sec06) | 一个请求可能被多把锁间接阻塞，最高优先级的等待者还可能中途取消 | 复用 Linux rtmutex 的等待树，逐级传递有效优先级。取消时重新计算仍然有效的捐赠，按剩余等待关系完成交接 |
| [rwsem](proj63-Linux锁优先级传递.md#sec08) | 写者可能同时被多名读者阻塞，仅知道读者数量无法确定应提升谁 | 在指定实例上登记两名读者，用独立的内部锁建立等待关系。所有读者都计入实际读计数，未登记的读者同样阻止写者提前进入 |
| [线程态 rwlock](proj63-Linux锁优先级传递.md#sec07) | 原生非 RT 自旋锁用于禁止睡眠的上下文，不能直接改成阻塞等待 | 为允许睡眠的线程提供独立接口，支持读者继承与读写准入控制。原生 `rwlock_t` 的禁抢占、IRQ 和 BH 语义保持不变 |

五项 [Kconfig 开关](proj63-Linux锁优先级传递.md#sec10)分别控制三类锁和两种读者扩展。测试覆盖互斥与读写排他、写锁降级、信号取消、优先级恢复和持续竞争下的任务进展。[回归记录](evidence/proj63/2026-12-16-latency/checks/README.md)附有串口原文和判定方法。

### 取消一个请求，为什么不能直接恢复初始优先级？

高优先级线程 H 等待 L1 持有的 mutex，L1 又在等待 L2 持有的 rwsem。H 取消请求后，L1 仍在等待。因此 L2 的内核优先级从 19 变为 59，直到释放写锁才恢复到初始值 89。Linux 内核优先级数值越小，表示优先级越高。

![跨锁取消时的有效优先级变化](img/mechanism/mixed-cancel.svg)

图中三个阶段均取自同一次[跨锁实验](log/mixed/docker-11/container-boot/01-11.serial.txt)，可对照[优先级快照](log/mixed/docker-11/container-boot/snapshots.csv)复核。

## 数据复验

在仓库根目录运行以下命令即可复算六项成绩。只需 Python 3.10 或更新版本的标准库，无需启动虚拟机。

~~~bash
python3 -B tests/proj63/latency16/review/from_git.py
~~~

![从原始串口和逐请求时间戳复算六项锁等待结果的真实终端截图](evidence/proj63/2026-12-16-latency/acceptance/six-git.png)

仓库保存[126 份串口日志与 322,560 条请求记录](evidence/proj63/2026-12-16-latency/acceptance/portable/README.md)，包含预检和预热。命令后加 `--case 12` 可查看双读者场景的首条正式请求、该次启动的 P50、P95、P99、最大值和全部区组的配对降幅。

另可运行 `python3 -B tests/proj63/latency16/review/fixed.py`，从[固定负载和退化样本](evidence/proj63/2026-12-16-latency/acceptance/fixed/README.md)复核两档读写锁实验、辅助服务的实际派发次数，以及未达到计时要求的原始对照。

[逐请求计算过程](proj63-Linux锁优先级传递.md#sec13)　[构建内核](kernel/patches/latency16/README.md)　[在 QEMU/KVM 中重新实测](evidence/proj63/2026-12-16-latency/reproduce.md)

## 扩展设计与协同创新

锁层独立完成优先级传递和恢复。在此基础上，项目将锁的等待关系与 KernAdapt 的调度机制关联起来，研究持锁者已经获得优先级继承时，调度器应如何避免重复干预。

| 模块 | 分工 |
|---|---|
| [LockCoop](scheduler/LockCoop/README.md) | 按锁对象、持有者和等待者关联内核锁事件与调度事件，识别实际发生的捐赠和恢复 |
| [LockBoost](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L3951) | 在预算内延长符合条件的持锁者时间片。与内核 PI 协同时检查已有捐赠，避免同一持锁者重复获得提升 |
| [LockNest](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L3961) | 根据同一把锁近期的运行位置引导后继任务选择 CPU，尊重任务的 CPU 亲和性限制 |
| [FlowCausal](src/flowcausal/README.md) | 跟踪工作流中的实际阻塞与唤醒，在会话预算内优先运行影响工具返回的进程 |
| [资源控制模块](src/agent/README.md) | 根据应用目标选择资源配置，检查权限和作用范围，记录执行结果并支持恢复 |

我们在[调度协同实验](tests/cooperation/README.md)中逐一核对锁对象、持锁线程和优先级变化，检查时间片是否重复分配。该实验独立开展，六项等待时延均来自内核锁测试。

## 源码与实验索引

| 目录 | 内容 |
|---|---|
| [kernel/patches](kernel/patches/README.md) | Linux 6.18 [基础补丁](kernel/patches/p0-1215/patches.sha256)、[项目补丁顺序](kernel/patches/latency16/series)和[构建方法](kernel/patches/latency16/README.md) |
| [kernel/locking](kernel/locking/) | [mutex](kernel/locking/mutex/README.md)、[rwsem](kernel/locking/rwsem/README.md)、[线程态 rwlock](kernel/locking/rwlock/README.md)及[跨锁传递](kernel/locking/mixed/README.md) |
| [tests/proj63/latency16](tests/proj63/latency16/) | [竞争场景与计时程序](tests/proj63/latency16/bench.c)、[独立核验](tests/proj63/latency16/review/six.py)与[一键复现](tests/proj63/latency16/accept.sh) |
| [evidence/proj63](evidence/proj63/) | [实测结果](evidence/proj63/2026-12-16-latency/README.md)、[原始记录索引](evidence/proj63/2026-12-16-latency/acceptance/sources.md)、[计时检验](evidence/proj63/2026-12-16-latency/acceptance/qualified.md)及[未达标实验](log/negative/README.md) |
| [src](src/) | [调度程序](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c)、[加载器](src/lockcoop/src/sched_ext/scx_lockcoop.c)、[工作流调度](src/flowcausal/)与[资源管理](src/agent/) |

<details>
<summary>其他功能实验与历史记录</summary>

- 普通 mutex 的[宏开关回归](log/mutex/cold-off-on/)覆盖 14 个场景。[20 对早期时延实验](evidence/proj63/2026-12-06-mutex-chain/summary.csv)使用同一补丁的宏开关对照，单独统计。
- [rwsem 读写时序](log/rwsem/cold-on/serial.txt)、[写者取消](log/cooperation-cancel-v2/README.md)和[线程态读写锁兼容性](log/rwlock/)分别保留测试环境及原始串口。
- [跨锁实验](log/mixed/docker-11/)验证两个方向的优先级传递和取消后的恢复。[调度协同记录](log/cooperation/current-c-workload.json)可核对有效捐赠期间有无额外时间片写入。
- [早期内核构建与复验](docs/交接/Dot本地集成.md)、[同实现重复性测试](evidence/proj63/2026-12-16-latency/repeatability/version.md)和[测试日志索引](log/README.md)保留版本、输入、失败记录与诊断依据。

以下命令复核早期功能实验。[测试与验收说明](docs/测试与验收说明.md)列出各项测试的覆盖范围，所需依赖见[环境配置与复现](docs/环境配置与复现.md)。

~~~bash
make replay-p0 replay-rwsem-abba
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
~~~

</details>

## 来源与说明

内核、调度模块和第三方组件的代码来源、贡献与许可分别列于以下文件。

[模块来源与项目贡献](docs/原作与本届增量说明.md)　[作者署名](NOTICE.md)　[代码与数据来源](ATTRIBUTION-PROJ63.md)　[第三方许可](docs/第三方来源与许可证.md)　[AI 辅助说明](docs/AI辅助开发说明.md)
