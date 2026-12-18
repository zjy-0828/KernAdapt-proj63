# KernAdapt · Linux 锁优先级传递与协同调度

**2026 年全国大学生计算机系统能力大赛操作系统设计赛 · 西北区域赛功能挑战 · proj63**

新疆大学　·　-xju-　·　周璟逸、李睿林、程杨旭辉

[评审速查](docs/proj63/JUDGE_QUICKSTART.zh.md)　[技术文档](proj63-Linux锁优先级传递.md)　[赛题与实现](evidence/proj63/2026-12-16-latency/acceptance/topic.md)　[锁时延报告](evidence/proj63/2026-12-16-latency/README.md)　[调度协同报告](docs/proj63/kernadapt-cooperation/README.md)　[实验复现](tests/proj63/kernadapt-cooperation/README.md)　[来源与贡献](docs/原作与本届增量说明.md)

**KernAdapt 是面向 Linux 锁优先级传递的依赖感知协同调度系统。** 在 Linux 6.18 上，mutex、rwsem 和显式线程态 rwlock 依据真实等待关系传递优先级。持锁者释放锁或等待者取消请求时，内核保留仍然有效的捐赠，逐级恢复优先级。

如果高优先级任务 H 取消请求，普通任务 X 可能还在等 L 放锁。此时 LockCoop 核对同一把锁和同一批任务，为仍有调度资格的 L 增加有限时间片，或为 X 选择允许的 CPU。控制面根据负载决定下一批是否开启这些动作。

![KernAdapt 系统架构。Linux 维护真实优先级继承，LockCoop 在同锁校验后提供有界服务和选核，宿主控制面按批次配置](img/architecture/proj63.svg)

图中 H 等待 X 持有的 B，X 等待 L 持有的 A。实线表示依赖与动作，虚线表示观测与配置。[查看实测时序](docs/proj63/kernadapt-cooperation/qualification.md)　·　[架构与模块分工](docs/proj63/kernadapt-cooperation/architecture.md)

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

[一次跨锁取消](img/mechanism/mixed-cancel.svg)中，H 取消后 L1 仍在等待 L2 持有的 rwsem。L2 的内核优先级从 19 变为 59，直到释放写锁才回到 89。见[原始串口](log/mixed/docker-11/container-boot/01-11.serial.txt)和[逐阶段快照](log/mixed/docker-11/container-boot/snapshots.csv)。

## 优先级继承之后的调度协同

上表的六项原生锁对照关闭了 `CONFIG_SCHED_CLASS_EXT`。以下机制在独立的六 vCPU QEMU/KVM 客体中验证。K1 到 K5 共用一份调度器和 BPF 对象，分别改变加片、放置和 PI 补充依据。K0 只使用默认锁层。

|机制|实际作用|如何核验|
|---|---|---|
|[同锁 PI 适配](docs/proj63/kernadapt-cooperation/same-lock.md)|普通任务实际阻塞后核对锁对象、rtmutex、持有者及等待者代际。可补足 trylock 持有者信息|比较双开 K4 与关闭 PI 补充依据的 K5，另用普通获锁验证原作候选仍可用|
|[LockBoost 与 LockNest](docs/proj63/kernadapt-cooperation/qualification.md)|前者为持锁者增加有上限的时间片，后者引导后继回到近期持锁 CPU|分别记录写入、预算拒绝、目标 CPU、首次运行和实际获锁。放置成功后仍可能有后台任务先运行|
|[共享读者协同](docs/proj63/kernadapt-cooperation/readers.md)|写者向一名登记读者捐赠时，为另一名仍受普通竞争影响的 EXT 读者提供有限服务|分开比较默认、仅观测、读者加片与原 FIFO50 辅助服务。额外时间片不会产生第二条 PI 捐赠|
|[自适应控制面](docs/proj63/kernadapt-cooperation/policy.md)|从被动观测中选择已验证配置，检查权限后在新客体执行，测量并确认保留或恢复|将默认、固定增强与按负载选择放在同一个平衡区组，单列额外启动、辅助线程和后台进展|

## 数据复验

下列复算命令都在仓库根目录执行，无需启动虚拟机。使用 Linux 或 WSL，保留 LF 换行符。仅查看六项原生锁时延需要 Python 3.10 以上标准库。

~~~bash
python3 -B tests/proj63/latency16/review/from_git.py

# 完整 Git 检出，含历史提交
make verify-coop-quick   # 先查摘要、构建身份、资格与先导
make verify-coop         # 完整重放、独立复算与历史回归

# 只有源码 ZIP 时，解压后用这条命令检查修订版数据
make verify-coop-data
~~~

- **原生锁对照**　[真实终端截图](evidence/proj63/2026-12-16-latency/acceptance/six-git.png) · [126 份串口和 322,560 条请求](evidence/proj63/2026-12-16-latency/acceptance/portable/README.md) · [固定工作量和退化场景](evidence/proj63/2026-12-16-latency/acceptance/fixed/README.md) · [重新实测](evidence/proj63/2026-12-16-latency/reproduce.md)
- **协同实验**　[诊断截图](evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.png) · [原始记录与停批说明](evidence/proj63/2026-12-18-kernadapt-cooperation/README.md) · [复算方法](docs/proj63/kernadapt-cooperation/replay.md) · [KVM 构建与复测](docs/proj63/kernadapt-cooperation/physical.md)

源码 ZIP 缺少 Git 历史，无法核验版本祖先及首轮历史解析器。若要**重新实测**，在[准备 Linux 6.18 源码包和 KVM](tests/proj63/kernadapt-cooperation/README.md)后依次运行 `make check-coop` 和 `make smoke-coop`。完整实验使用 `make retest-coop`，耗时数小时，写入新目录。

## 代码与文档

|入口|内容|
|---|---|
|[内核补丁](kernel/patches/latency16/README.md) · [锁接口](kernel/locking/)|Linux 6.18 的补丁次序、配置、三类锁接入和跨锁验证|
|[LockCoop](src/lockcoop/src/sched_ext/) · [控制面](src/agent/lock_batch.py) · [策略卡](src/skills/proj63_lock_cards.json)|调度动作、同锁状态、资源约束、策略选择和恢复|
|[原作融合审计](docs/proj63/kernadapt-cooperation/audit.md) · [历史验证](docs/测试与验收说明.md) · [已知边界](docs/已知问题与适用范围.md)|原作者孙健康的 KernAdapt、Linux、已有工作和本次扩展的对应关系。独立的 [FlowCausal](src/flowcausal/README.md) 保留原有工作流调度能力|

## 来源与说明

内核、调度模块和第三方组件的代码来源、贡献与许可分别列于以下文件。

[模块来源与项目贡献](docs/原作与本届增量说明.md)　[作者署名](NOTICE.md)　[代码与数据来源](ATTRIBUTION-PROJ63.md)　[第三方许可](docs/第三方来源与许可证.md)　[AI 辅助说明](docs/AI辅助开发说明.md)
