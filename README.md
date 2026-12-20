# KernAdapt · Linux 锁优先级传递与协同调度

**2026 年全国大学生计算机系统能力大赛操作系统设计赛 · 西北区域赛功能挑战 · proj63**

新疆大学　·　-xju-　·　周璟逸、李睿林、程杨旭辉

[评审速查](docs/proj63/JUDGE_QUICKSTART.zh.md)　[技术文档](proj63-Linux锁优先级传递.md)　[赛题与实现](evidence/proj63/2026-12-16-latency/acceptance/topic.md)　[锁时延报告](evidence/proj63/2026-12-16-latency/README.md)　[调度协同报告](docs/proj63/kernadapt-cooperation/README.md)　[实验复现](tests/proj63/kernadapt-cooperation/README.md)　[来源与贡献](docs/原作与本届增量说明.md)

**[Q 最终技术验收](docs/proj63/stage3/final.md)**　[无探针构建](kernel/patches/stage3/Q.md)　[同期四臂结果](evidence/proj63/2026-12-20-final/Q.md)

Q 的 128 个压力窗口均有低优写者获锁，最长完整等待 7.524 ms。相对同期 R，短窗高优等待 P99 上升 10.87%，H0 后台完成 P99 上升 8.98%。同期 R 有 39/128 个窗口无服务。Q 有 107/128 个窗口在截止时仍有未决请求，随后全部排空。2 秒窗中，R 已有服务的 7 对窗口里，Q 的低优写者服务频率配对中位下降 49.74%。同一次启动内的窗口相关，宿主两种时钟的跨度也有差异。结果仅供工程筛选。以下双槽数据按原 R 版本保留。

**[第三阶段 R 历史验收](docs/proj63/stage3/acceptance.md)**　[技术原理](docs/proj63/stage3/validation.md)　[构建与回退](kernel/patches/stage3/README.md) · [适用范围与 T1–T10](tests/proj63/stage3-lab/team6/design.md) · [压力原表](docs/proj63/stage3/pressure-results.md)

原作的 MariaDB 5.30× / 4.14× 是原平台吞吐结果。本届增加三锁 PI、撤销及受控 UDF 适配。正式双槽至多登记两人，匿名读者仍挡写。阶段三 KVM 的普通 rwsem 单干扰场景，双槽相对仅写者 PI 的高优等待 P99 下降 68.69%，后台完成 P99 上升 9.44%，单读吞吐下降 33.05%。混合饱和 2 秒窗口中，低优写者有 4/12 次未获锁。当前无通用公平性或实时上界保证。详见 [原作来源与本届区别](docs/原作与本届增量说明.md)。

**KernAdapt 在 Linux 6.18 上为 mutex、rwsem 和显式线程态 rwlock 实现优先级继承。** 高优先级线程因锁阻塞时，内核沿真实等待链提升持锁者的有效优先级。释放锁或取消请求后，内核逐级重算并保留仍然有效的捐赠。

如果高优先级任务 H 取消请求，普通任务 X 可能还在等 L 放锁。LockCoop 核对锁对象、持锁者和等待者身份后，可为已恢复普通调度资格的 L 增加有限时间片，或为 X 选择允许的 CPU。控制面根据负载决定下一批是否开启这些动作。

![KernAdapt 系统架构。Linux 维护真实优先级继承，LockCoop 在同锁校验后提供有界服务和选核，宿主控制面按批次配置](img/architecture/proj63.svg)

图中 H 等待 X 持有的 B，X 等待 L 持有的 A。实线表示依赖与动作，虚线表示观测与配置。[放大架构图](img/architecture/proj63.svg) · [实测时序](docs/proj63/kernadapt-cooperation/qualification.md) · [模块分工](docs/proj63/kernadapt-cooperation/architecture.md)

以下六项 P99 沿用 881153f 的历史时延批次，不能归为 Q 的实测收益。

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

上面的六项原生锁对照关闭了 `CONFIG_SCHED_CLASS_EXT`。本节使用独立的六 vCPU QEMU/KVM 客体，在相同的 PI 锁实现上比较调度策略。**单独给持锁者加片可以缩短特定等待，把后继也放到同一核却可能抵消这项收益。**

|场景|12 个区组中的实测结果|代价与适用条件|
|---|---|---|
|[双锁链，H 取消后 X 仍在等](docs/proj63/kernadapt-cooperation/chain.md)|仅开启 LockBoost 后，X 等待 P50 比仅观测缩短 **18.95%**，比默认 PI 缩短 **18.64%**|对默认 PI，后台 M 完成 P50 增加 **227.84%**。再开启 LockNest，M 经常先于 X 运行|
|[没有后台竞争的单锁交接](docs/proj63/kernadapt-cooperation/quiet.md)|LockNest 使 X 在目标 vCPU 首跑并获锁的次数由 1 提高至 **12,288 / 12,288**|所比较的等待计时未过完整检验，同核交接也不能证明物理缓存命中增加|
|[普通任务与周期性高优先级请求](docs/proj63/kernadapt-cooperation/stream.md)|双开时，无后台的热锁组普通吞吐比默认提高 **1.73%**，有后台的周期组下降 **48.25%**|两组输入不同，各自按 30 秒窗口计数。周期组仅接管与观测已下降 45.63%|
|[双登记读者，双侧普通竞争](docs/proj63/kernadapt-cooperation/shared.md)|为另一名读者增加有限片额，相比仅观测，rwsem 和线程态 rwlock 写者等待 P50 分别缩短 **7.72%** 和 **7.35%**|两组各有 12 对改善，但第二名读者同核的后台任务最长无进展间隔也都变长。该服务不构成第二条捐赠|

[同锁适配](docs/proj63/kernadapt-cooperation/same-lock.md)补足原探针无法识别的 `trylock` 持锁者。只对核验通过的真实依赖提供服务，写入前复核预算、等待关系与调度资格。原有 FIFO50 辅助服务另行比较。[完整配置与代价](docs/proj63/kernadapt-cooperation/tables/README.md)保留全部退化结果和计时未通过的样本。

**哪些时候值得开启增强？** [历史分段测量的 84 个正式区组](docs/proj63/kernadapt-cooperation/holdout.md)中，控制器直接选择默认 49 次、保留增强 25 次、回退 10 次。与固定增强相比，辅助服务启动从 36 次降到 12 次，零派工启动从 14 次降到 0 次。10 次回退都发生在长读段，后台任务完成过慢。每次选择都要承担观察和确认开销。实验跨两次 WSL 启动，时间与成本分段报告。

同一宿主启动周期下的[98 组控制面连续重测](docs/proj63/kernadapt-cooperation/continuous.md)单独统计。运行 `make verify-control-continuous` 可核对[各负载的时延、后台代价和回退](docs/proj63/kernadapt-cooperation/continuous-tables.md)。

## 数据复验

在 Linux 或 WSL 中，从仓库根目录运行 `make verify-proj63`。需要 GNU Make、Python 3.10 及以上版本的标准库和约 2 GiB 临时空间。无需网络、管理员权限或 KVM。使用 Git 检出或包含原始归档的源码 ZIP，保留 LF 换行。

|要核对的问题|只运行这一部分|
|---|---|
|取消后是否保留其余捐赠，六项 P99 和退化对照能否复算| `make verify-proj63-locks` |
|八组协同消融中，前台改善时后台付出了什么代价| `make verify-proj63-coop` |

复核**原分段控制面与独立重建**时，在完整 Git 检出执行 `make verify-coop`，只有源码 ZIP 时执行 `make verify-coop-data`。两者都会重放原始数据与恢复记录。详见[逐项验收](docs/proj63/kernadapt-cooperation/acceptance.md)与[命令范围](tests/proj63/kernadapt-cooperation/README.md)。

- **原生锁对照**　[真实终端截图](evidence/proj63/2026-12-16-latency/acceptance/six-git.png) · [126 份串口和 322,560 条请求](evidence/proj63/2026-12-16-latency/acceptance/portable/README.md) · [固定工作量和退化场景](evidence/proj63/2026-12-16-latency/acceptance/fixed/README.md) · [重新实测](evidence/proj63/2026-12-16-latency/reproduce.md)
- **协同实验**　[五张实验截图及原表](evidence/proj63/2026-12-18-kernadapt-cooperation/screens/README.md) · [原始记录与停批说明](evidence/proj63/2026-12-18-kernadapt-cooperation/README.md) · [复算方法](docs/proj63/kernadapt-cooperation/replay.md) · [KVM 构建与复测](docs/proj63/kernadapt-cooperation/physical.md)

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
