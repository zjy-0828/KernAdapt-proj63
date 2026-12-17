[![新疆大学校徽与中英文校名 · Xinjiang University](img/xinjiang-university.png)](img/xinjiang-university.svg)

# proj63-Linux 锁优先级传递

- **赛题**　`Linux 锁优先级传递`
- **队名**　`-xju-`
- **成员**　`周璟逸`、`李睿林`、`程杨旭辉`
- **学校**　`新疆大学`

## 1. 目录

| 主题 | 章节 |
| --- | --- |
| 方案 | [02 目标](#sec02) &ensp; [03 背景](#sec03) &ensp; [04 架构](#sec04) &ensp; [05 进展](#sec05) |
| 实现 | [06 mutex](#sec06) &ensp; [07 rwlock](#sec07) &ensp; [08 rwsem](#sec08) |
| 实验 | [09 方法](#sec09) &ensp; [10 配置](#sec10) &ensp; [11 增量](#sec11) &ensp; [12 结果](#sec12) |
| 取证与协作 | [13 终端实测与复算](#sec13) &ensp; [14 问题](#sec14) &ensp; [15 分工](#sec15) &ensp; [16 来源](#sec16) |
| 复核 | [17 结论](#sec17) &ensp; [18 文献](#sec18) &ensp; [19 附录](#sec19) |

<a id="sec02"></a>

## 2. 目标描述与完成情况

一个文件服务线程 H 等待互斥锁，持有者 L1 又在等 L2 释放读写信号量。提高 L1 的优先级只能影响它有资格运行的时刻。如果 L2 仍被中等优先级线程延迟，H 的请求依旧无法完成。更难判断的是 H 取消之后，L2 应当立即回到基础优先级，还是继续继承 L1 的优先级。

本项目基于 [KernAdapt](README.md)，用真实内核锁和可控的线程执行次序回答这两个问题。Linux 锁层负责把等待关系转化为有效优先级，KernAdapt 负责观察、关联和有界调度。本轮覆盖 Linux 6.18、非 PREEMPT_RT、x86_64 QEMU 环境。下文分开列出冻结版冷启动、早期回归与独立原型。

**如何核验本届结果。** 先看第 12 节的六项原生对照和不利结果，再按第 13 节从终端截图回到逐请求时间戳。第 6 至 8 节介绍基础机制及历史验证，第 11 节标出交付版新增的等待与交接策略。各项限制见[题面逐项对照](evidence/proj63/2026-12-16-latency/acceptance/topic.md)。

### 2.1 题面与验证范围

根据[西北赛区题目目录](https://os.xtnl.org.cn/#/sList?TYPE=26OS_XB)与 [proj63 留存原文](evidence/proj63/2026-12-06-route-review/official/live-topic.json)，记录编号为 `6ad97f754ef9b40dae12ba65`。以下分别说明锁继承与宏控制、传递及实时性，以及题面建议的构建运行和原生对照。向社区主线发送补丁为可选项。

| 目标 | 实现与本机证据 | 范围 |
|---|---|---|
| mutex | 普通接口接入 PI 后端。双锁、多个等待者、取消、重用及[剩余捐赠恢复](evidence/proj63/2026-12-16-latency/checks/selected-diag.txt) | 真实等待边决定继承，尚未覆盖每个内核调用者 |
| rwsem | 为写者及选定实例的两名登记读者提供继承，验证写降读、读者退出和[信号与唤醒交叉](evidence/proj63/2026-12-16-latency/checks/notify-cancel.txt) | 其他读者仍受物理计数保护，未实现任意数量读者同时继承 |
| rwlock | 显式可睡眠类型支持写者与登记读者，保留[原生自旋语义回归](evidence/proj63/2026-12-16-latency/checks/README.md) | 调用方须显式迁移，仅限允许睡眠的任务。题面对这一范围的认可仍待确认 |
| 内核宏与传递 | 第 10 节的五项 PI 宏控制三个后端和两项读者扩展。链式回归检查撤销顺序、残余捐赠与最终恢复 | 全开和全关分别核验。未遍历所有开关组合 |
| 实时性与进展 | 第 12 节的三类原生实测给出真实等待分布。冻结版 FAIR 6/6、TIERS 4/4 均在两个测量窗内取得进展 | 有不利场景，未证明硬实时上界或无条件无饥饿 |
| 构建运行 | Linux 6.18 纯锁内核已编译链接，诊断和计时镜像均由本机 QEMU/KVM 直接启动 | 未替换或安装到宿主内核，未验证其他平台，未向上游投递 |

以上为本机技术验收。赛区的正式验收环境与最终判定仍以当届要求为准。

### 2.2 三条可直接复核的事实

1. [跨锁取消原始记录](log/mixed/docker-11/container-boot/01-11.serial.txt)中，H 确认取消后，L2 的有效优先级从 19 变为 59。直到内锁完成交接才恢复为 89。
2. [双读者 C 组](log/rwlock/round-1-C/guest.serial)中，第一名读者恢复后第二名获得捐赠。三读者场景中，两名登记读者都离开后，写者还在等第三名读者。
3. [历史协同 C 组的事件窗口](log/cooperation/current-c-workload.json)显示，第一次 500,000 ns 加片发生在 PI 生效之前。四个实测捐赠窗口内未观察到重复加片。

### 2.3 T1–T10 评审对照

下表是项目评审索引，不是赛方评分表，也不将历史数据充作当前候选验收。

| 项 | 已有证据 | 边界与待验 |
|---|---|---|
| T1 普通 mutex | 第 6 节宏开关、双锁传递、等待取消及逐级恢复 | 完整候选的配置组合和 ww_mutex 回退仍待单验 |
| T2 rwsem | 第 8 节写者、选择性启用 reader bank；定向 6/6 | 第 11 节给出冻结版的取消与进展回归。任意写压下公平性仍无保证 |
| T3 rwlock | 第 7 节显式可睡眠线程态 API，另有原生路径兼容对照 | 不是透明原生 rwlock_t PI；赛题能否接受显式迁移未确认 |
| T4 内核配置 | 第 10 节区分 PI 开关、观察开关与夹具开关 | 不能用一次开启构建替代逐个关闭和调试组合 |
| T5 算法 | 第 6–8 节及第 11 节记录等待、捐赠、撤销和交接 | 语义流程不代表原生锁全部并发路径已覆盖 |
| T6 重建 | 第 19 节区分旧记录回放、同云端编译与启动、异机按文档编译/安装依赖/运行 | 本机已完成冻结版纯锁构建和客体实测。尚缺独立异机矩阵 |
| T7 时延对照 | 第 12 节给出三类锁相对原生的六项达标对照、接手版差异及完整矩阵 | 五宏全关只验兼容性，历史宏关与应用实验另列。未通过门槛的结果仅作描述 |
| T8 社区反馈 | 尚无正式投递记录 | 不把计划当成已投递 |
| T9 多跳 | 第 11 节历史 Mixed 11 双向传递和一方向取消 | 不外推到新锁类型任意组合或任意链长 |
| T10 实时性 | 第 12 节列尾时延、CPU 成本和后台进展 | 不宣称硬实时上界，也不宣称所有场景更快 |

<a id="sec03"></a>

## 3. 背景调研

### 3.1 优先级反转与继承

设 L、M、H 是三名同核竞争的任务。L 取得互斥锁，H 随后请求同一把锁并阻塞。此时 M 无须访问这把锁，也可能抢占 L，间接延迟 H。优先级继承使 L 暂时获得来自 H 的执行优先级。L 释放资源后，调度器依据剩余需求重新计算 L 的有效优先级。

在本项目的 FIFO 实验中，较小的内核 `prio` 数值表示较高的调度优先级。例如 H 的有效值为 19。基础值 `normal_prio` 与有效值 `prio` 分开记录。对于实验中的固定优先级任务，可以把持有者当前数值理解为其基础值与各把锁有效捐赠数值中的最小值。这个表达只解释当前实验，不能替代 Linux 对调度类、截止期和继承链的全部处理。

### 3.2 为什么复用 Linux rtmutex

Linux 的 rtmutex 以锁为单位维护等待者，以持有任务为单位维护各锁贡献的高优先级等待者。任务阻塞于另一把锁时，`pi_blocked_on` 提供继续沿依赖链查找的依据。等待者退出和持有权交接都会改变有效捐赠集合。详见 [Linux rtmutex 设计](https://docs.kernel.org/locking/rt-mutex-design.html)。

[往届 PriChain 作品](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)将锁类型、编译开关、测试和原始输出对应起来。本项目借鉴其工程组织。内核层复用 Linux 既有的等待者排序、优先级调整和链遍历，扩展工作集中在普通锁接入、共享读者身份与调度观测。没有引入往届作品的锁实现，也没有沿用其性能数字。

**与相关机制的区别。** 在 Linux 6.18 源码中，`init/Kconfig` 定义的是 `RT_MUTEXES`，未找到 `RT_MUTEX_FULL` 配置项。`kernel/locking/rtmutex_common.h` 中的 `RT_MUTEX_FULL_CHAINWALK` 是链遍历枚举，不是配置开关。代理执行让持锁者借用等待者的调度上下文；该版本 `SCHED_PROXY_EXEC` 要求 `!PREEMPT_RT`、`!SCHED_CLASS_EXT` 和 `EXPERT`，不能用它替代这里与 sched_ext 同开的路径。`FUTEX_PI` 面向用户地址，见 `kernel/futex/pi.c:futex_lock_pi`。用户态应用延迟不能单独证明内核 mutex 的传递。往届作品公开的 [rb_* 接口对照](docs/proj63/PriChain对照与指标核验.md)也不等于本项目的普通 mutex、rwsem 接入或显式迁移接口。

### 3.3 为什么还需要 KernAdapt

持锁线程获得 PI 后，仍可能在等待一个普通服务线程完成文件读取。若服务线程并未持有持锁线程所等待的 PI 锁，这段依赖对 rtmutex 不可见。LockCoop 可以利用额外的请求身份和服务进度来识别这类情况。第 12 节分别报告尾延迟和背景工作的代价，避免把缩短一个请求的等待直接等同于系统整体改善。

<a id="sec04"></a>

## 4. 方案设计与分析

### 4.1 数据路径

~~~mermaid
flowchart TB
  H["等待者 H"] --> Q["请求公开锁"]
  Q --> X["独占持有者"]
  Q --> G["已登记的共享读者"]
  X --> PI["Linux rtmutex 依赖与有效优先级"]
  G --> PI
  PI --> R["调度类调整 / 撤销 / 恢复"]
  Q -. "公开对象与调用结果" .-> O["LockCoop 观测"]
  PI -. "后端地址、持有者和等待者" .-> O
  O --> B["LockBoost：判断是否需要加片"]
  O --> N["LockNest：判断可放置的 CPU"]
  B --> E["具有调度资格的 EXT 任务"]
  N --> E
~~~

Linux 在锁路径中维护真实阻塞关系。BPF 读取这条关系并观察调度动作，不能靠写入日志完成捐赠。LockBoost 延长已符合条件的任务的运行片额，LockNest 参与 CPU 选择。FlowCausal 及资源控制面继续提供原有能力，本轮的锁正确性不依赖它们在线。

### 4.2 关键对象与约束

| 对象 | 要回答的问题 | 必须保留的约束 |
|---|---|---|
| 公开 mutex、rwsem 或线程态 rwlock | 调用者请求了哪把锁 | 一把对象用一套配对 API。公开地址与内部 guard 不能混用 |
| 持有任务与等待任务 | 谁实际持有，谁已进入等待 | 对应 TID、任务生命周期、锁和当前的等待边。调用入口本身只能证明发起请求 |
| 写者准入与物理读计数 | 写者是否已独占资源 | 拿到准入锁后仍须排空已有读者 |
| 读者槽 | 写者下一次能向哪位读者捐赠 | 每个槽对应真实 guard 与持有任务。登记容量不能决定排他语义 |
| 加片及放置记录 | 谁实际获得调度资源 | 区分动作申请、实际写入和任务实际运行，逐一核对时间与线程 |

### 4.3 同一轮该如何判读

先检查串口中的持有、等待和返回值，再用 BPF 的对象地址、读者 guard 与任务身份匹配事件。最后核实调度器从启用到主动注销的状态及事件丢失计数。任何一个阶段缺证据，只能缩小结论范围。

例如，本轮曾出现 QEMU 进程退出码为零、客体却报告 `Failed to attach skel` 的情况。若只检查宿主程序，就会把一次没有调度器参与的实验标成联调成功。[失败串口](log/cooperation/original-clean-c.serial)保留为反例。

<a id="sec05"></a>

## 5. 开发计划与工作进展

| 阶段 | 交付 | 本文采用的证据 |
|---|---|---|
| 普通 mutex | 开关对照、双锁传递、取消和剩余捐赠 | [历史 20 对](evidence/proj63/2026-12-06-mutex-chain/)及[本轮复跑](log/mutex/cold-off-on/) |
| 读写类与跨锁 | 写者后端、读者槽、线程态读写锁、Mixed 11 | [V5 配置](kernel/locking/rwlock/)及[混合锁原件](log/mixed/docker-11/) |
| 在线协同 | 重建适配严格调试内核的加载器，核验实际捐赠窗口 | [调度联调](tests/cooperation/README.md) |
| 性能与边界 | 固定负载、历史应用复算、时钟与亲和性校验 | [历史实验](log/performance/README.md)及[不利样本](log/negative/README.md) |
| 构建与交付 | 三层复现入口、原件校验、干净目录导出 | [操作步骤](docs/环境配置与复现.md) |
| 时延专项交付 | 同核干扰、双读者、链式传递、混合准入和分档原生对照 | [冻结与版本选择](evidence/proj63/2026-12-16-latency/acceptance/freeze.md)、[完整验收](evidence/proj63/2026-12-16-latency/README.md) |

表中历史结果适用于各自的构建。V5 回归、Mixed 11 和取消原型均单独标识。

<a id="sec06"></a>

## 6. 普通 mutex 的实现

### 6.1 接入和撤销

[普通 mutex 差分](patches/proj63/ordinary-mutex-pi.patch)在 `init/Kconfig` 增加编译选项，并同步适配 `include/linux/mutex_types.h`、`include/linux/mutex.h` 及 `kernel/locking/rtmutex_api.c`。调用方继续使用普通 `struct mutex`。宏关闭时保留原等待路径，开启时由 rtmutex 后端负责等待排序、捐赠和交接。

竞争时的关键动作如下。此处为语义说明，实际队列操作及并发保护由内核完成。

~~~text
请求锁
    能取得锁       → 成为真实持有者并返回
    已有持有者     → 建立等待边，更新持有者的有效捐赠
    持有者也在等待 → 向下一把锁传播变化
等待者取消
    撤销该等待边，重新选择剩余等待者
    仅在没有其他有效捐赠时回到基础优先级
持有者解锁
    完成交接，分别检查旧持有者恢复和新持有者取得锁
~~~

### 6.2 两把普通锁的实测

[双锁夹具](tests/proj63/mutex-vm/proj63_fixture.c)的 `chain_l2`、`chain_l1` 和 `chain_h` 建立 H 等 A、L1 持 A 等 B、L2 持 B 的链。控制线程运行于 CPU0，测量线程运行于 CPU1。这里的 L1 基础值为 **79**，与后面跨锁夹具的 59 不同。

| 检查点 | PI 关，L1 / L2 | PI 开，L1 / L2 |
|---|---:|---:|
| L1 在 B 上阻塞，H 尚未请求 | 79 / 89 | 79 / 79 |
| H 在 A 上阻塞 | 79 / 89 | 19 / 19 |
| 正常交接 B，H 仍等待 A | 79 / 89 | 19 / 89 |
| 另一实验中 H 先取消，L1 仍在等 B | 79 / 89 | 79 / 79 |
| 取消实验继续交接 B | 79 / 89 | 79 / 89 |

[关宏原始记录](evidence/proj63/2026-12-06-mutex-chain/01-off.chain.log) · [开宏原始记录](evidence/proj63/2026-12-06-mutex-chain/01-on.chain.log) · [逐轮判据](tests/proj63/mutex-vm/chain_checks.py)

### 6.3 同线程取消后再次获取

同一 TID 第二次请求同一把锁，光比较地址和线程号会错误复用第一次等待。重试场景按调用次序验证第一次返回 `-EINTR`、旧等待已撤销、第二次再次阻塞、成功成为持有者并正常释放。四模式功能回归包含 `chain_retry`，使用**历史普通 mutex 镜像与本轮重新编译的加载器**。每种模式各一次冷启动、八个场景，共 [32 个场景](log/cooperation-legacy-matrix/audit.json)。这与 V5 读者实验分别统计。

<a id="sec07"></a>

## 7. 线程态 rwlock 的实现

### 7.1 自旋与可睡眠的边界

非 PREEMPT_RT 内核的原生 `rwlock_t` 能用于不能睡眠的路径。若在这些上下文中无条件引入会调度睡眠的等待，会改变调用方依赖的语义。因此保留原生自旋接口，并提供显式类型迁移。只允许具备任务身份、允许睡眠且按同一对象配对调用的线程采用新接口。可睡眠指允许在获取锁时等待；V5 迁移接口为兼容自旋对照要求临界区有界并且不睡眠，不支持递归、嵌套或非持有者释放。对应契约见 V5 差分中的 `include/linux/proj63_thread_rwlock_reader.h`。

旧类型 `struct proj63_thread_rwlock` 保留原有读写接口。新类型 `struct proj63_thread_rwlock_reader` 用 `proj63_thread_rwlock_reader_init` 初始化，读侧和写侧分别通过 `proj63_thread_reader_read_lock` 与 `proj63_thread_reader_write_lock` 进入。对应解锁也必须走同一类型的接口。

### 7.2 用三个配置分离两个问题

| 配置 | 后端 | 读者处理 | 用途 |
|---|---|---|---|
| A | 原生 rwlock_t | 不提供任务级读者捐赠 | 自旋语义对照 |
| B | rw_semaphore | 保留进展控制，关闭读者 PI | 相对 A 同时改变后端与进展控制，不能拆开归因 |
| C | 与 B 相同 | 启用两个登记槽 | 检查读者 PI 的增量 |

`CONFIG_PROJ63_RWLOCK_READER_PI` 在 [A](kernel/locking/rwlock/A.config) 中没有生成配置行，在 [B](kernel/locking/rwlock/B.config) 中为未启用，在 [C](kernel/locking/rwlock/C.config) 中为 y。三组均启用 `CONFIG_PROJ63_RWSEM_READER_PI`，A 不是整机未打补丁的内核。V5 复用同一份源代码与测试夹具。每组启动两次，每次分别测试两读者和三读者。另有旧类型写者竞争与普通 rwsem 回归，各对 A、B、C 启动一次。[重建步骤](kernel/locking/rwlock/README.md)和[完整性判定](tests/rwlock/replay.py)同时核对内核、配置、夹具身份及串口。

### 7.3 一条真实的读者交接链

[首轮 C 串口](log/rwlock/round-1-C/guest.serial)中，线程 90 和 91 分别登记在槽 0、1，线程 92 是写者。两个槽的 guard 地址结尾分别为 `c820` 和 `c888`。表内数值来自这一轮，地址后缀仅用来辅助读图。

| 写者正在等待 | 读者 90 | 读者 91 | 写者是否进入 |
|---|---:|---:|---|
| 槽 0 的 guard | 19 | 120 | 否 |
| 槽 1 的 guard | 120，已释放 | 19 | 否 |
| 两名读者均已退出 | 120 | 120 | 成功进入，随后能再次取锁 |

[首轮 B 串口](log/rwlock/round-1-B/guest.serial)的对应读者有效值仍为 120。C 组三读者用例使用线程 93、94、95 和写者 96。第三阶段出现 `left=1`、`backend_count=1`、`entered=0`，最后一名匿名读者退出前写者未越过排他条件。读者全部释放后记录 `restored=3` 和 `reacquire=1`。

软中断对照实际使用原生 `rwlock_t`，硬中断对照使用 `raw_spinlock_t`。[历史硬中断失败](log/rwlock/historical-negative/)单独保留。本试验不能证明任意中断上下文中的原生读写锁都支持 PI。

<a id="sec08"></a>

## 8. rwsem 的实现

### 8.1 写持有者与读者槽

[写者增量](patches/proj63/ordinary-rwsem-pi.patch)使独占写者具备可识别的持有关系。共享读者可能同时有多个任务。对选定实例，[读者扩展](patches/proj63/rwsem-reader-pi.patch)在初始化时绑定私有 reader bank。普通读者仍调用 `down_read`、`up_read`，无须自行上报 TID。自动登记的前提是该实例已经启用读者支持。

V5 中 `proj63_reader_acquired` 在成功取得读权之后查找本任务已有的槽或尝试领取空槽。槽记录 `task`、`depth` 和真实 `rt_mutex_base guard`。如果读者已经计入后端但未取得槽，它仍持有物理读权。

### 8.2 写者排空与读者退出

1. 写者先控制新的读者准入。持有准入锁不能证明它已经可以写数据。
2. `proj63_drain_readers` 依次访问 guard。写者真正阻塞在哪个 guard 上，优先级就沿该等待边传给对应读者。
3. `proj63_reader_releasing` 在最后一次配对退出时清理任务和 guard。V5 对可能提前导致优先级恢复的慢释放路径安排了抢占保护，避免 guard 释放与实际读计数减少之间出现不必要的调度间隙。
4. 全部 guard 处理后仍核对后端读计数，包括槽满及竞争登记时未获得槽的读者。只有读者真正排空才允许写者独占。

### 8.3 信号取消和正常成功的互证

[原诊断客体](log/cooperation/cancel/diagnostic/FINDINGS.md)中，持锁读者休眠时写者能取消，持锁读者持续运行时出现过五秒超时。派生的 [v2 等待原型](tests/cooperation/cancel/opt-in-killable-guard.patch)只在私有读者组显式选择且写者以 `TASK_KILLABLE` 等待时生效。保留实际 guard 和 PI 排队，竞争后允许等待线程离开 CPU，醒来先尝试取得锁，再检查致命信号。

[在线原型记录](log/cooperation-cancel-v2/README.md)中两种持锁状态共四次取消成功。写者返回 -4、未进入临界区，读者仍持锁时等待边已清除。另两次不发信号，写者获得锁，释放后成功重取。原型依赖 Linux 6.18 私有接口并改变槽布局，未代替 V5 默认实现。信号与解锁竞争以及复用同一组槽仍需更多验证。

<a id="sec09"></a>

## 9. 测试程序与使用方法

### 9.1 一次争用如何产生

[内核夹具](tests/proj63/latency16/bench.c)在客体内启动各个角色。CPU0 负责协调，CPU1、2 分别运行低优先级持有者 L0、L1（FIFO10）和相应干扰者 M0、M1（FIFO40）。CPU3 运行高优先级请求者 H（FIFO80），CPU4 运行早到请求者 X（FIFO20）。按场景选择角色，只有启用服务的 L 版本另建 CPU2 FIFO50 线程。L0、L1 是任务名，L 是配置标记。

1. 持有者已取得目标锁且记录持锁时刻。链式场景中 X 先持桥接锁 B，再尝试主锁 A，多等待者场景中 X 先请求同一互斥锁。
2. H 在 [high()](tests/proj63/latency16/bench.c#L216-L244) 记录自身 PID、CPU 和实际目标。它用一次带释放语义的写入公布请求时间，同时允许已到场的持有者和干扰者开始工作。各实现使用相同的入口。
3. 夹具在取得锁后立刻再读单调时钟。其后检查排他、释放、角色进展和最后优先级。每个实际执行者都完成相应工作。所有角色结束后进入下一轮。

~~~c
smp_store_release(&r->attempt, ktime_get_ns());
take(k, read, chain);
r->got = ktime_get_ns();
~~~

每条等待为 `got − attempt`，单位 ns。它包含请求、被抢占、真实依赖、交接和重新运行。队列中的锁等待与其他任务消耗的时间不会再从这个区间扣除。[角色阶段分析](tests/proj63/latency16/phases.py)只用于解释变化。正式窗口内不逐条打印，客体完成后通过 QMP 提取原始数组，每条 57 个 64 位字段。

### 9.2 如何从一组请求得到 P99

- 每个实现在每个场景与工作档先预热 256 次，再测量 1,024 次争用或 10,000 次无争用。保留全部预热标记。把争用等待升序排列，用第 512、973、1,014 个值作为 P50、P95、P99。
- 预先安排 12 个冷启动区组，四种实现每四组在每个位置各出现一次。每个分位数先在区组内按 `100 × (基准 − 待测) / 基准` 配对，再汇总中位数、改善组数、四分位距和最小降幅。时延列直接取 12 次启动各自分位数的中位数。最大值取全部正式请求的最大值。
- 两次同版预检逆序执行，P50 绝对差除以较小值不能超过 5%。六个 CPU 在测量前后各取 512 对读钟间隔，取 6,144 对的最大值 G。每条正式等待 D 必须满足 `D // 100 > G`。另核对时钟源、位置、工作量和原件。未通过的配对保留原始数值并明确标注。
- 早期实验口径单列。第 12.1 节是补丁开关验证。第 12.2 节旧负载从放行信号前计时，含跨 CPU 通知。旧版只有 128 个正样本时，最近秩 P99 取第 127 项，与本轮每靴 1,024 次的竞争分布分开。

### 9.3 三种复验方式

| 拥有的输入 | 仓库根目录命令 | 查看内容 |
|---|---|---|
| 仅 Git 仓库，Python 3.10+ | `python3 -B tests/proj63/latency16/review/from_git.py` | 126 份原始串口、322,560 条记录和展示数据的全部 72 个配对指标 |
| 本地工作区，含完整原件 | `bash tests/proj63/latency16/accept.sh` | 复核镜像、原始数组、恢复与进展，重算完整验收数据 |
| 已配置 Linux 6.18 和 KVM 的干净环境 | `JOBS=20 bash tests/proj63/latency16/accept.sh clean-kvm` | 从源码构建，另起预检和原生对照，独占计时资源 |

[完整环境与复现说明](evidence/proj63/2026-12-16-latency/reproduce.md)列有机器配置、命令、载入方法、脚本依赖和早期构建入口。核对历史 Mixed 11 时可运行 `make replay-mixed`，再从[原始串口](evidence/proj63/2026-12-12-mixed11/01-11.serial.txt)检索 `P63M case=cancel` 的 b2 与 e2。历史 `make verify` 及 `make test-all` 测试使用原有样本和负例。

<a id="sec10"></a>

## 10. 内核宏与构建输入

下列宏分属不同构建目标。运行期加载器的观测选项不能替代内核宏。

| 开关 | 控制范围 | 编译条件或使用方式 |
|---|---|---|
| `CONFIG_PROJ63_MUTEX_PI` | 普通 mutex 的 PI 后端 | 本补丁排除 PREEMPT_RT 和 SCHED_PROXY_EXEC |
| `CONFIG_PROJ63_RWSEM_PI` | 读写信号量的 PI 后端 | 非 PREEMPT_RT |
| `CONFIG_PROJ63_RWSEM_READER_PI` | 选定 rwsem 实例的共享读者支持 | 依赖 RWSEM_PI，实例须具备 reader bank |
| `CONFIG_PROJ63_RWLOCK_PI` | 显式线程态读写锁的可睡眠后端 | 依赖 RWSEM_PI |
| `CONFIG_PROJ63_RWLOCK_READER_PI` | 新类型的读者继承 | 同时依赖 RWLOCK_PI 和 RWSEM_READER_PI |
| `CONFIG_PROJ63_RWLOCK_READER_VM_TEST` | 客体双读者与三读者夹具 | 测试入口，不作为继承开关 |
| `LOCKCOOP_LOCKDEP_PROBES` | 严格调试内核的 BPF 入口 | 仅为加载器构建选项 |

冻结版先应用 [P0 五片](kernel/patches/p0-1215/patches.sha256)，再按 [series](kernel/patches/latency16/series) 逐片施加。见[实际生效配置](evidence/proj63/2026-12-16-latency/checks/selected-core.config)和[回归说明](evidence/proj63/2026-12-16-latency/checks/README.md)。下列 V5、Mixed 11 为独立历史构建。

[三组完整配置](kernel/configs/README.md) · [镜像及夹具哈希](kernel/locking/rwlock/validated-build.json) · [补丁顺序](kernel/patches/README.md)

Mixed 11 表示普通 mutex 和 rwsem 写者 PI 两项同时开启。其输入是普通 mutex 差分、普通 rwsem 差分及 Mixed 夹具。V5 在同一原版 Linux 6.18 上单独应用 [V5 完整差分](kernel/locking/rwlock/linux-6.18-v5.patch)一次，逐文件核验 postimage。不能在 V5 前额外叠加历史 rwsem 或旧线程态补丁。

<a id="sec11"></a>

## 11. 主要技术增量

### 交付版沿哪些等待路径改动

[交付清单](tests/proj63/latency16/selection.json)对应 [24 片有序增量](kernel/patches/latency16/series)。P 是原有的 P0 锁层，F 为本次冻结的默认实现，L 为同一核心启用辅助服务。调度联调与早期跨锁测试保留在本节后半部分。

| 症状 | 处理方式 | 验证边界 |
|---|---|---|
| 远端 mutex 持有者已获捐赠，但等待者可能马上睡眠 | [检查持有者运行状态](kernel/patches/latency16/01-remote-owner.patch)，普通等待在真实 PI 关系建立后至多观察 2,048 轮，检查 32 µs 期限。[链重排时只额外检查一次](kernel/patches/latency16/25-recheck-chain.patch) | 交接和撤销仍由 rtmutex 处理。中断或调度可越过观察期限。第 12 节保留相对 P 较慢的场景 |
| rwsem 写者或最后一个登记读者释放时出现多余的唤醒与重查 | [复用写门的 wait_lock](kernel/patches/latency16/04-reuse-wait-lock.patch)，分别识别[计数归零](kernel/patches/latency16/22-count-wakeup.patch)与[读者 guard 的等待者](kernel/patches/latency16/36-defer-guard-wake.patch) | [信号回归](evidence/proj63/2026-12-16-latency/checks/notify-cancel.txt)同时检查唤醒待发时取消与正常取得的两种顺序，均排空并恢复 |
| 两个受压写者中一方可能长时间没有进展 | 动态启用进展控制的对象保留[两个预约槽](kernel/patches/latency16/30-two-reservations.patch)，优先[试用空槽](kernel/patches/latency16/32-vacant-slot.patch)。满足条件的唯一未获授读者最多让行一次 | 2 ms 是准入判据，无法保证 2 ms 内获锁。FAIR 和 TIERS 只验证给定窗口 |
| 写者一次只能在一个 guard 上阻塞，另一读者仍可能受干扰 | 默认 F 依次处理真实持有关系。可选 L 另启服务线程等待第二个 guard，再通过汇合锁接续传递 | [服务回归](evidence/proj63/2026-12-16-latency/checks/README.md)记录并行阶段读者优先级 19 和 49，汇合后为 19 和 19，最终均恢复 89。第二条初始捐赠来自服务线程 |

**撤销后还有谁在等。** [本次诊断](evidence/proj63/2026-12-16-latency/checks/selected-diag.txt)的 mutex 和 rwsem 都记录到 `120 → 59 → 24 → 59 → 120`。数值越小，有效优先级越高。最高请求者取消后，剩余等待者仍使持有者保持 59。只有后者也离开，持有者才能恢复 120。链式用例还同时检查桥接者和最终持有者，排除只提升其中一方的情况。

![客体串口实测的原生自旋路径、取消轨迹和链式回归](evidence/proj63/2026-12-16-latency/checks/recovery.png)

[持续竞争的两个观测窗](evidence/proj63/2026-12-16-latency/checks/progress-summary.png)另列低优先级和中优先级写者的获取次数。[回归记录](evidence/proj63/2026-12-16-latency/checks/README.md)提供对应完整串口与筛选命令。

### 11.1 跨锁传递与剩余捐赠

[Mixed 11 夹具](tests/proj63/mixed-vm/fixture.c)的 `run_case` 交换外锁和内锁类型。正向为 L1 持 mutex、等待 L2 的 rwsem 写权，H 请求同一 mutex。逆向为 L1 持 rwsem 写权、等待 L2 的 mutex，H 请求读权。取消用例在正向场景中向调用 `mutex_lock_interruptible` 的 H 送达 SIGUSR1。

![由 Mixed 11 取消案例的原始快照生成](img/mechanism/mixed-cancel.svg)

| 原始阶段 | L2 有效值 | L1 有效值 | 真正改变的依赖 |
|---|---:|---:|---|
| base | 89 | 59 | L2 已持内锁，L1 已持外锁 |
| middle | 59 | 59 | L1 等待内锁 |
| chain | 19 | 19 | H 等待外锁，两跳都生效 |
| cancelled | 59 | 59 | H 以 -EINTR 退出，L1 仍在等内锁 |
| transfer | 89 | 59 | 内锁已交接给 L1，L2 不再承接这条链 |

[同一客体的快照](log/mixed/docker-11/container-boot/snapshots.csv)与[动作序列](log/mixed/docker-11/container-boot/actions.csv)均使用 L2、L1、H 的 TID 42、43、44。第 254 行事件确认 H 返回 -4，第 255 行保留 L1 的等待，第 259 行内锁所有者已转为 43。若取消时直接恢复到 89，会错误撤销 L1 仍有效的捐赠。

### 11.2 观察器如何避免误判重复提升

观察器需要区分公开锁、后端 guard 和任务。以[新 C 负载](log/cooperation/current-c-workload.serial)的第一个读者为例，记录属于同一 `sem` 和同一持有者 181，等待者为 183。

| 时间戳 ns | 事件 | 判读 |
|---:|---|---|
| 15,488,539,367 | 片额 4,050,938 → 4,550,938 | 实际增加 500,000 ns，此刻 PI 尚未生效 |
| 15,490,187,157 | 持有者 120 → 19 | PI 窗口起点 |
| 15,494,701,037 | 持有者 19 → 120 | 当前捐赠解除 |

提前发生的加片不能算成 PI 期间的重复动作。相反，只要在同一对象、同一持有者的有效窗口里发现额外加片，就必须拒绝该次通过结论。[校验器](tests/cooperation/validate-reader-workload.py)匹配四个窗口，[定向负例](tests/regression/coop_witness.py)验证窗口内加片和丢事件均能被识别。原始汇总中 donated、restored 各 4，lost、failed、pressure_fault 均为 0。

### 11.3 保留 LockBoost 和 LockNest 的分工

在 [scx_lockcoop.bpf.c](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) 中，`apply_owner_boost_budget` 管理预算写入，`lockcoop_tick` 是实际决策入口之一。持有者进入实时调度类后，应当先核对它是否还受 EXT 调度。LockNest 的 `lockcoop_select_cpu` 还受任务允许 CPU 和锚点有效期约束。验证放置收益需要实际落核、迁移和等待数据。本轮的窗口检查只能支持“未观察到重复加片”，不能据此外推 LockNest 已提高性能。

<a id="sec12"></a>

## 12. 测试结果与分析

### 六项原生锁对照

| 锁与场景 | 持有者递推 | 原生 P99（µs） | 交付配置 P99（µs） | 相对原生降幅 |
|---|---:|---:|---:|---:|
| mutex 经典优先级翻转 | 480 万 | 14,677.31 | F　4,287.57 | **70.68%** |
| mutex 多等待者 | 480 万 | 8,272.94 | F　4,181.07 | **49.54%** |
| mutex 链式传递加干扰 | 160 万 | 6,669.21 | F　3,306.94 | **50.43%** |
| rwsem 写等写加干扰 | 480 万 | 14,666.53 | F　4,211.04 | **71.49%** |
| rwsem 双读者双干扰 | 480 万 | 14,700.49 | F　8,315.53 | **43.72%** |
| 线程态 rwlock 读写混合 | 160 万 | 3,172.04 | L　1,841.32 | **41.87%** |

![原生与交付配置的等待分布、12 组配对降幅](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

本节使用同机 x86-64 Linux 6.18 非 RT、6 vCPU QEMU/KVM。N 为原生锁加必要计时夹具，P 为接手时 `1ffef4f` 的 P0。F 在 P 上按顺序应用[冻结的 24 片补丁](kernel/patches/latency16/series)，L 在 F 同一锁层上另启 CPU2 FIFO50 线程。每个版本每区组一次冷启动。以 H 真正获取锁后的单调时钟读数减尝试前读数，完整保留等待、抢占与交接。每场景每靴预热 256 次，另计 1,024 次争用。

先将每靴的 1,024 个实测值排序，取第 1,014 个为 P99。表中时延是 12 次启动各自 P99 的中位数。每个区组内计算 `100 × (原生 P99 − 目标 P99) / 原生 P99`，降幅列为这 12 个数的中位数。六项相对原生均满足同镜像预检差距不超过 5% 及逐次读钟门槛，均为 12/12 组改善。这六项为实验后选择的代表性场景。[全部分位数、最大值、四分位距和最坏组](evidence/proj63/2026-12-16-latency/acceptance/showcase.md)同时给出各版对照和两臂中位数直比。

**互斥锁。** 在 [stress](evidence/proj63/2026-12-16-latency/stress/README.md) 中，持有者执行 480 万次递推，客体使用 `idle=poll`。经典翻转下，中优先级任务在持有者同核执行 1,200 万次递推。多等待者场景没有中优干扰，X 早于 H 请求并执行与持有者等量的工作。N 组先服务 X，P 和 F 组先服务 H。相对接手版，F 的 P99 在两项中分别增加 2.23% 和降低 0.20%。主要收益来自接手时已有的继承与排序。

[extra](evidence/proj63/2026-12-16-latency/extra/README.md) 的链式场景改用默认空闲策略，X 持 B 等 A，H 等 B。A 的持有者和 X 各执行 160 万次递推，M0 在 A 持有者同核执行 400 万次。X 获得 A 并完成工作后 H 才能获得 B。N→F 的降幅为 50.43%。P 端一次预检的最大读钟间隔为 34,555 ns，最短等待为 2,506,717 ns，未通过百倍条件。P→F 增加 0.24% 仅作描述。

**读写信号量。** stress 的写等写和双读者双干扰与经典翻转同档，干扰者分别为一人和两人，每人执行 1,200 万次。默认 F 保留真实写门和读者等待关系，本轮相对 P 的 P99 降幅为 0.50%、0.84%。同一双干扰实验若另启 L，P99 比 F 降低 48.69%，比 N 降低 71.15%。L 是独立增强配置，需要额外的实时任务，默认版成绩仍为 43.72%。

**显式线程态读写锁。** [backend](evidence/proj63/2026-12-16-latency/backend/README.md) 的混合场景由低优先级写者持锁，读者 X 先请求，写者 H 随后到达。持有者与 X 各执行 160 万次递推，默认空闲，无中优干扰。N、P 中 X 全部先取得锁，L 有 12,255/12,288 次由 H 先获得。L 较 P 的等待 P99 降低 49.02%，较 N 降低 41.87%。L 的[两次预检和十二次正式启动](evidence/proj63/2026-12-16-latency/acceptance/six/six-jobs.csv)都记录到服务已启用，实际派发次数为零。结果与准入顺序变化相符，不能单独归因于服务派发或当作默认 F 的成绩。相对 N，X 等待 P99 增加 1.09%，从 H 请求至全员完成的 P99 增加 13.83%。

### 适用边界与不利结果

- 原生非 RT `rwlock_t` 仍然禁抢占并保留 IRQ/BH 约束。项目显式接口只适用于允许睡眠的任务。默认 F 只能依次等待两个已登记的 guard，额外匿名读者仍参与排他计数。
- [320 万次工作档](evidence/proj63/2026-12-16-latency/readerorder/README.md)每名干扰者另做 800 万次。线程锁双读者双干扰的 P99 从 3,032.56 升至 5,687.82 µs，配对增加 87.95%。原生的两个工作窗口每次都重叠，F 从未重叠。无干扰的 rwsem 双读者 P99 增加 4.55%。三类锁的时延收益不能外推到所有竞争形式。
- 长档中发生供电切换和单次读钟异常。所有原值都进入各自批次的统计，资格逐项判定。短临界区、无竞争、失败方案及未通过的对照均列于[完整验收附录](evidence/proj63/2026-12-16-latency/acceptance/sources.md)。
- 以下 12.1 至 12.3 保留较早版本、其他配置和应用的实测记录，单独解释其环境。

### 12.1 普通 mutex 的补丁宏关与宏开对照

[历史 20 对同源冷启动](evidence/proj63/2026-12-06-mutex-chain/summary.csv)中，关闭和开启 PI 都调用普通锁接口。两个配置各 20 次启动，40 次启动的 280 个功能场景均有效。下图按相同场景比较 H 的公开请求等待中位数，每行独立刻度。

![普通 mutex 三个场景的宏关和宏开时延](img/experiment/mutex-wait.svg)

| 场景 | 关闭 PI 中位数 | 开启 PI 中位数 | 关闭 PI 的 P95 | 开启 PI 的 P95 |
|---|---:|---:|---:|---:|
| 优先级反转 | 14.609 ms | 1.403 ms | 19.505 ms | 2.107 ms |
| 多等待者 | 2.062 ms | 1.508 ms | 3.875 ms | 2.318 ms |
| 无竞争对照 | 0.135 ms | 0.148 ms | 0.319 ms | 0.325 ms |

反转场景中，等待时间缩短，符合使低优先级持有者先推进临界区的预期。无竞争用例中等待中位数上升。时间包含夹具路径，不能解释成一条加锁指令的成本。[本轮现场复跑](log/mutex/cold-off-on/summary.csv)仅一对、14 个功能场景，不加入以上历史统计。

### 12.2 读写锁的边界与代价

| 历史试验 | 对照结果 | 能支持的结论 |
|---|---|---|
| [rwsem 三臂](evidence/proj63/2026-12-07-route-stage3/metrics.csv) | 原生、写者 PI、再开读者 PI 的各臂写等待 P99 中位数依次为 937.820、955.420、934.445 µs | 六区组内读者 PI 相对原生的配对变化为 +1.03%。不能用各臂中位数相除替代配对 |
| [饱和写压](docs/proj63/路线C阶段三-普通rwsem独立审查.md) | 写者 PI 和读者 PI 下，最低优先级写者分别有 4/6 个 250 ms 窗口没有获锁。原生为 0/6 | 停压后能获得锁，不代表持续压力下有服务保证。相对仅写者 PI，加入读者 PI 的单读吞吐下降 21.86% |
| [旧版线程态 rwlock](docs/proj63/路线C阶段四-线程态rwlock独立审查.md) | 直接自旋、封装自旋、睡眠型后端的 H 等两读者 P99 中位数为 660.405、706.130、881.340 µs | 这批读者没有被捐赠。新 V5 已补充读者功能测试，仍需要同条件计时，不能用旧结果给 V5 定性 |

另一批[旧版独立微负载](docs/proj63/三类锁兼容公平性与性能独立复验.md)有 10 个配对区组，显式线程态 rwlock 写锁的争用 P99 变化中位数为 +37.7%，单线程吞吐变化中位数为 −58.2%。两个指标使用不同负载，不能合并成一个分数，也不代表 V5。

### 12.3 持锁任务依赖普通服务线程时的等待

历史 256 KiB 暖文件试验比较原生 PI 组 E 与应用依赖辅助调度组 U。额外服务依赖由应用协议提供，区别于第 11 节的内核锁链。每组每靴 128 个正例与 8 个负例，六对交替顺序，合计 1,632 个请求。原始输入、时钟和执行顺序见[预登记计划](log/performance/warm256/raw/plan.json)。

![历史暖文件六对等待时间与代价](img/experiment/warm256.svg)

| 指标 | U / E 配对中位数 | 解读 |
|---|---:|---|
| H 正例等待 P99 | 0.169203 | 六对均降低，降幅中位数约 83.08% |
| H 正例等待中位数 | 0.996461 | 三对升、三对降，典型请求差异很小 |
| 正例 CPU / 请求 | 0.942873 | 该窗口进程组成本，不能当作 BPF 自身开销 |
| 正例较慢后台线程速率 | 0.983074 | 需要结合逐间隔进度核实 |
| 负例较慢后台线程速率 | 0.755412 | 六对均降低 |
| BG1 原始最大进展间隔字段 | 7.141513 | 区间可能跨过负例窗口边界，不能解读成窗内停顿倍数 |

[逐对结果](log/performance/warm256/paired-comparison.csv)中三靴动作族计数不相等。该方案在本负载下有尾延迟收益，尚不能主张整体性能优于原生 PI。16 KiB 两批诊断均提前停止，有效配对为零，未计算 P99。历史 MariaDB 双开配置 TPS 下降 14.06%，P99 增加 16.66%。[失败与负面结果](log/negative/README.md)同时保留。

<a id="sec13"></a>

## 13. 从真实终端复核三类锁的等待

以下图片截自 XTerm 执行核验命令的窗口。数据来自已完成的真实 KVM 测试。客体按边界写串口，逐请求数据在测量结束后从内存导出。图中的 `01-N`、`01-P` 和 `01-F` 或 `01-L` 是第一区组的不同冷启动，时钟彼此独立。每张图先取各启动 `seq=256` 的首个正式请求，再显示当次启动的分位数和全部 12 组的配对结果。

从仓库根目录执行下列命令。只需要 Python 3.10+，无需本地虚拟机或内核源码。六个用例均可按[场景编号](evidence/proj63/2026-12-16-latency/acceptance/portable/README.md)展开。

~~~bash
t=tests/proj63/latency16/review
python3 -B "$t/from_git.py" --case 1
python3 -B "$t/from_git.py" --case 12
python3 -B "$t/from_git.py" --case 18
~~~

### 13.1 mutex 经典翻转

![mutex 第一区组的请求、单次启动 P99 和 12 个区组的配对降幅](evidence/proj63/2026-12-16-latency/acceptance/case-1.png)

01-F 中 H 在 CPU3 请求 `0xffffffff819a1a40`。等待等于 `19,062,273,432 − 19,058,147,920 = 4,125,512 ns`。相同场景 01-N 的首条实测等待为 13,827,143 ns。两个单次请求只用于核对计时边界。01-F 的 1,024 条计时请求中，第 1,014 项为 4,589,150 ns。与 01-N 的 14,235,105 ns 配对，首组 P99 降幅为 67.76%。汇总 12 组得到 **70.68%**。对照接手版时，12 组中只有 5 组改善，配对中位数为 −2.23%。

[同一请求的持有者、校验和与分位数](evidence/proj63/2026-12-16-latency/acceptance/six-sample.png) · [多等待者的实测分布](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) · [链式传递及 P 预检未达标标记](evidence/proj63/2026-12-16-latency/acceptance/case-3.png)

### 13.2 rwsem 写者等待两名读者

![rwsem 双读者双干扰下的单条等待、单次启动分布和跨区组结果](evidence/proj63/2026-12-16-latency/acceptance/case-12.png)

01-F 的首条等待为 `138,912,860,800 − 138,904,893,453 = 7,967,347 ns`。同一启动 P99 为 8,479,938 ns。对比全部 12 组，N→F 降低 **43.72%**，P→F 降低 0.84%。两名读者都已取得读权，与两段实际工作是否重叠需要分别核对。在这一档 F 中，两段工作没有重叠。启用服务后的实验单列于[辅助服务对照](evidence/proj63/2026-12-16-latency/acceptance/service.md)。

[写等写加干扰的同口径复算](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) · [两名读者的工作窗口和末段交接](evidence/proj63/2026-12-16-latency/stress/readers-levels.csv)

### 13.3 显式线程态 rwlock 读写混合

![线程态 rwlock 的同场 N、P、L 三种实现复算](evidence/proj63/2026-12-16-latency/acceptance/case-18.png)

01-L 的首条等待为 `25,536,427,765 − 25,535,150,407 = 1,277,358 ns`。H 为 PID 56，启动内 P99 为 1,842,458 ns。12 组中 N→L 降低 **41.87%**。下图在[同一冷启动的原始串口](evidence/proj63/2026-12-16-latency/acceptance/portable/serial.jsonl.gz)中检索参数、线程位置、两档采样边界和服务计数。`role=5 pid=56 cpu=3 fifo=80` 与上图 H 一致。`P63JOBS id=18 cpu=2 fifo=50 stopped=1 jobs=0` 表明启用了服务，但这项混合竞争没有派发任务。其他 13 次 L 启动也均为零。

![原始串口的 CPU 放置、PI 配置、场景边界和服务工作次数](evidence/proj63/2026-12-16-latency/acceptance/six-serial.png)

[从仓库还原同一份串口](evidence/proj63/2026-12-16-latency/acceptance/portable/README.md) · [14 次服务计数](evidence/proj63/2026-12-16-latency/acceptance/six/six-jobs.csv) · [读写混合时 H 和 X 的获锁顺序](evidence/proj63/2026-12-16-latency/backend/README.md)

### 13.4 复算程序检查了什么

![本地执行 accept.sh six 后，从原始二进制、镜像和串口逐项核对](evidence/proj63/2026-12-16-latency/acceptance/six-replay.png)

在保留完整原件的本地工作区，`bash tests/proj63/latency16/accept.sh six` 调用[独立核验程序](tests/proj63/latency16/review/six.py)，重新读取启动身份、镜像、工作量、时钟间隔和逐角色时间戳。126 次启动对应 252 个场景与启动组合。[5,454 项结果核对](evidence/proj63/2026-12-16-latency/acceptance/six/six-review.txt)差异为 0。这说明复算与留存数据一致。链式场景 P 的两项相关配对仍标为未达标，详见[资格表](evidence/proj63/2026-12-16-latency/acceptance/six/six-timing.csv)。

<a id="sec14"></a>

## 14. 开发中遇到的问题与处理

| 现象 | 定位及处理 | 复核 |
|---|---|---|
| 严格调试 C 报 -ENOENT | 普通 mutex_lock 符号不可按原方式附着。使用专用编译入口挂载 mutex_lock_nested 的 fentry/fexit，按 contention_begin 的精确标志识别睡眠等待。挂载 tracefs 并补齐同步库 | [原失败](log/cooperation/original-clean-c.serial) · [生命周期](log/cooperation/current-c-lifecycle.json) · [真实负载](log/cooperation/current-c-workload.json) |
| 触发器运行结束却看不到读者捐赠 | 旧线程态接口的观测不能覆盖新接口下沉的 rwsem。改用真实后端及持有者身份进行关联 | [零观测样本](log/cooperation/workload-typed-only.serial) · [匹配条件](tests/cooperation/validate-reader-workload.py) |
| 多线程 TCG 期间发生 panic | 将并发异常原样归档。当前功能成功范围限定为六个客体 vCPU、单线程 TCG 的 LockCoop 联调 | [异常串口](log/cooperation/workload-rwsem-mttcg.serial) |
| 同一取消夹具出现五秒超时 | 写者已有待决信号但仍在核上，等待边保持不变。与持续检查运行中持有者的路径一致，未取得逐指令取样。单独构建可睡眠等待原型 | [诊断对照](log/cooperation/cancel/diagnostic/FINDINGS.md) · [复验范围](log/cooperation-cancel-v2/README.md) |
| SQLite 把 BG=2,3 当作 BG=2 | 比较完整 CPU 集合。按实测集合复核 8 次启动，一组对照时钟源不一致 | [放置检查](tests/proj63/pi-completion/rq-sqlite-audit.py) · [留存批次](log/negative/sqlite-affinity/) |
| 工具链漂移与归档缺口 | V5 重新以统一的 GCC 11.4 Ubuntu .4 编译，Mixed 11 单独固定 .3。Phase 3 缺失的三份日志只用原清单哈希相同的副本恢复 | [旧混合工具链批次](log/negative/reader-mixed-toolchain/) · [原清单](evidence/proj63/2026-12-07-phase3-four-mode/SHA256SUMS) |

<a id="sec15"></a>

## 15. 分工与协作

### 15.1 项目分工

| 成员 | 责任范围 | 交叉验收任务 |
|---|---|---|
| 周璟逸 | 总体方案、内核 PI 与 LockCoop 协同边界、Mixed 11 集成及版本交付 | 结合跨锁串口说明 H 取消后 L2 保留哪一份捐赠，核对镜像和补丁来源 |
| 李睿林 | 三类锁的内核实现复核、读者槽管理、取消和正常交接的对照 | 对照 B/C 的 guard 与线程身份，验证第三匿名读者退出前写者不能进入，复查释放与取消竞态 |
| 程杨旭辉 | QEMU 与 Docker 复现、调度观测、负载统计和公平性验证 | 从同批串口复算等待分位数，核查 CPU 集合和时钟源，检查捐赠窗口内的加片记录 |

### 15.2 可核验的贡献记录

项目分工用于协作和交叉验收。仓库中可直接核对的 `Zhoujingyi` 署名提交 [2f27f501](https://github.com/zjy-0828/KernAdapt-proj63/commit/2f27f501065f380720a4fd149a6f105350f85783)纳入 Mixed 11 的容器配方、操作手册、来源说明和实验记录。该提交说明交付内容，不单独证明全部补丁的作者身份。李睿林和程杨旭辉的个人完成项以各自代码差异、实验原件和审阅记录为准，当前版本不填报无法核实的完成量或贡献比例。

<a id="sec16"></a>

## 16. 增量开发与来源说明

本次时延专项中，Codex 及并行代理参与算法实现、实验编排、独立复算、报告与演示素材制作。原有项目、Linux 和各阶段实现的来源保持分列。参赛前仍需团队本人核查工作归属、许可和 AI 使用披露。

[代码和数据来源清单](ATTRIBUTION-PROJ63.md)列出了不同版本的归属和核查依据。

- **KernAdapt 原作**　保留 LockCoop、LockBoost、LockNest、FlowCausal、资源控制面及实验体系。对照基线为 `c69ae749`。[原作与本届增量](docs/原作与本届增量说明.md)区分原作、此前开发与本轮修改。
- **Linux**　沿用 rtmutex、rwbase、调度器及其现有优先级传播机制。本项目增加编译开关、普通锁接入、读者登记、观测适配和相应实验。涉及不同许可证的部分按各自文件核实，见[第三方来源](docs/第三方来源与许可证.md)。
- **AI 辅助**　Codex 参与过代码实现、夹具和验证器开发、运行与复算。本设计文档由 AI 根据源码和实测记录起草，需由队员根据实际工作审阅、补充和修订。[参与范围](docs/AI辅助开发说明.md)与[原始署名](NOTICE.md)独立保留。

<a id="sec17"></a>

## 17. 结论

在本机 Linux 6.18 的受控翻转下，mutex、rwsem 写者等待的 P99 相对原生分别降低 70.68% 和 71.49%。接手版已具备大部分改善。线程态 rwlock 的混合场景从接手版比原生慢 14.77%，变为 L 比原生快 41.87%。这是整个实现的获锁先后次序变化，服务在该场景中没有实际派发。未启用辅助服务的双读者双干扰场景仍可能大幅退化。

正确性方面，取消只能撤销已经消失的等待，剩余捐赠须继续生效。登记槽数量有限，后端物理读计数始终负责排他。项目的线程态接口只适用于能够显式迁移、允许等待且满足临界区约束的对象。已测进展只覆盖指定压力和窗口，不能据此推导硬实时边界。

<a id="sec18"></a>

## 18. 参考资料

1. [2026 年西北赛区功能挑战题目目录](https://os.educg.net/#/sList?TYPE=26OS_XB)，检索 proj63。
2. [KernAdapt 源码与原作](https://gitcode.com/qq_51183872/KernAdapt)及[引用信息](CITATION.cff)。
3. [Linux 6.18 源码包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)与 [rtmutex 设计说明](https://docs.kernel.org/locking/rt-mutex-design.html)。
4. [Linux 锁类型与上下文约束](https://docs.kernel.org/locking/locktypes.html)。
5. [PriChain 参考仓库](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)，参考其[技术文档](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/proj62-Linux%20%E9%94%81%E4%BC%98%E5%85%88%E7%BA%A7%E4%BC%A0%E9%80%92.md)分锁呈现实测和取证的组织方式。[公开值独立复算与负载差异](tests/proj63/latency16/prichain.md)单列。本届图表全部取自本项目实测。

<a id="sec19"></a>

## 19. 附录 · 复验入口

### 时延专项原始数据与适用范围

仅检出 Git 仓库时，按第 13 节复算六项及接手版本。[全部启动分位数](evidence/proj63/2026-12-16-latency/acceptance/six/six-boots.csv)和[各区组的四指标配对](evidence/proj63/2026-12-16-latency/acceptance/six/six-paired.csv)均可逐项核对。

在保留本机原件的仓库根目录执行以下两条命令。第一条复算六项展示结果，第二条核对完整验收矩阵、宏关兼容和诊断证据。

~~~bash
bash tests/proj63/latency16/accept.sh six
bash tests/proj63/latency16/accept.sh
~~~

[验收报告](evidence/proj63/2026-12-16-latency/README.md) · [逐项对照官方题面](evidence/proj63/2026-12-16-latency/acceptance/topic.md) · [分场景资格](evidence/proj63/2026-12-16-latency/acceptance/qualified.md) · [所有配对及失败原因](evidence/proj63/2026-12-16-latency/acceptance/effects.csv) · [逐次时间戳、日志和淘汰方案](evidence/proj63/2026-12-16-latency/acceptance/sources.md)

### 19.1 审查原始实验

~~~bash
sha256sum --quiet --strict -c log/SHA256SUMS
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
python3 -B tests/performance/replay-warm256.py
bash tests/performance/replay-placement.sh
make test-all
~~~

`make test-all` 含故意破坏记录的负例。拒绝负例是预期行为，需结合目标退出码及具体报错判断。若发现有效启动被拒绝，应对照内核镜像 SHA、启动 ID 及配置，不得删除失败轮次。

### 19.2 现场实验与独立重建

**候选五补丁复验补记（2026-12-15）。** 测试源基于 Git 提交 `2b35893a962987959c99762af96886c0fe455393` 提供的部分补丁与 Linux 6.18 原版源码，叠加候选差分；不要用基线提交替代候选镜像。已在同一台云端主机以空构建目录生成新镜像，并绑定核对了 2/4/6 vCPU 三份新串口。实际通过 6 个 rwsem、3 个显式线程态读写锁、2 个双槽读者用例；本批未在线开启 LockCoop，未计时。仓内[五补丁入口](docs/交接/Dot本地集成.md)保留了构建工具与来源清单。未附预编译内核，尚未在第二台机器原样运行。它不能替代评测环境、双主机兼容矩阵或正式比赛构建。

| 队内证据 | SHA-256 或索引 |
|---|---|
| P0 功能复现包内 `SHA256SUMS` | `6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb` |
| 本次启动使用的云端镜像 | `3d26942176f26bd1905b2645a33a847a2e1d33a132b79e0bac975d6a04088f68` |
| 生效配置 | `4ec05c985c44f00b3c52ac8dfcd01ec1273e843da4eddf218e1ea75bb436c1e3` |
| 云端三靴原始证据目录的清单 | `6a56462803e14285669a1a7e9dd5eb0988b61c968717f16814a69e544e0ec623`；2/4/6 vCPU 串口分别以 `da9abac8`、`418c01bd`、`9eca5f22` 开头 |

[云端三次启动原件](evidence/proj63/2026-12-15-p0/guest/evidence/)用 `make replay-p0` 回放。[独立普通 rwsem 对照](evidence/proj63/2026-12-15-p0/abba/rwsem-abba-once/evidence/)用 `make replay-rwsem-abba` 检查。两批均未在本地重新开机。`make demo-p0` 仅接受明确指定的构建目录、输出目录与镜像摘要。以下五个旧入口仍各用自己的构建输入。

从[环境配置与复现](docs/环境配置与复现.md)获得依赖、源码哈希和环境变量。运行 `make demo-mutex`、`make demo-rwsem`、`make demo-rwlock`、`make demo-mixed` 和 `make demo-cooperation`，每轮保存新目录。核对 [V5 内核](kernel/locking/rwlock/validated-build.json)与 [Mixed 11 产物](log/mixed/docker-11/artifacts.sha256)时须选对对应清单。

复验时，先按[验收标准](docs/测试与验收说明.md)判读结果，再对照[适用范围](docs/已知问题与适用范围.md)记录未覆盖的条件。最终复核见[独立审查清单](docs/交接/评审清单.md)。
