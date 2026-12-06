# 普通 mutex 第一阶段复验

2026-12-06 · 本机 x86_64 客体 · 交付给总体架构负责人

**夹具已复现优先级反转，也能看到 Linux 自带的优先级继承（PI）与恢复。** 同一把锁被低优先级线程 L 持有，高优先级线程 H 在等待，中优先级线程 M 和 L 同时就绪。使用普通 `struct mutex` 时，20/20 轮都是 M 先做完，L 才继续。使用内核自带的 `rt_mutex` 时，20/20 轮都是 L 先运行并释放锁，H 取得锁后 M 才开始工作。队员已确认尚无普通 mutex PI 补丁，本阶段交付的是可直接复用的原生基线和阳性对照。普通 mutex 的新增开关和算法仍待队员实现、实测。

| 反转场景，H 从尝试加锁到成功返回 | 有效轮数 / 尝试 | 中位数 | P95 | 最大值 | L 的有效优先级，持锁 → H 已阻塞 → 解锁返回后 |
| --- | ---: | ---: | ---: | ---: | --- |
| 普通 mutex | 20 / 20 | 12.638 ms | 13.879 ms | 13.931 ms | 79 → 79 → 79 |
| Linux 自带 rt_mutex | 20 / 20 | 1.932 ms | 2.515 ms | 3.004 ms | 79 → 19 → 79 |

**从这里复核**　[逐轮样本](../../evidence/proj63/2026-12-06-stage1/measurement/samples.csv) · [2,360 条原始事件](../../evidence/proj63/2026-12-06-stage1/measurement/events.csv) · [统计表，单位 ns](../../evidence/proj63/2026-12-06-stage1/measurement/summary.csv) · [完整串口与启动参数](../../evidence/proj63/2026-12-06-stage1/measurement/) · [供队员筛选的 Excel 对照表](功能与验收对照.xlsx)。

## 先看一轮发生了什么

线程均使用实时先进先出策略 `SCHED_FIFO`。用户可见的 FIFO 优先级越大越紧急，夹具为 L、M、第二等待者 W、H 分别设置 20、50、60、80。日志按 Linux 内核表示记录基础优先级 `normal_prio` 和有效优先级 `prio`，数越小越紧急，对应 79、49、39、19。L 的基础值在整个反转实验中一直是 79。夹具只在线程启动前设置 FIFO 档位，之后直接读任务的两个字段。

- 普通 mutex 第 1 轮，L（TID 36）持有锁 1。H（38）阻塞后，L 的有效值仍为 79。M（37）在客体时刻 635831112 ns 开始工作、646903630 ns 完成，随后 L 才在 647081677 ns 开始临界区工作。H 从 634815731 ns 等到 647320078 ns，共 **12.504347 ms**。[本轮串口](../../evidence/proj63/2026-12-06-stage1/measurement/01-native.serial.txt)
- rt_mutex 第 1 轮，L（36）持有锁 2。H（38）实际睡眠后，CPU0 在 632338603 ns 读到 L 的基础值 79、有效值 19。L 在释放前仍为 19。H 在 633779481 ns 取得锁，此时距尝试加锁 **2.491999 ms**。M（37）在 633984489 ns 才开始工作。L 在解锁调用返回后的采样值为 79。这一采样要等 L 再获 CPU，时间戳不能精确定位调度器内部降低优先级的瞬间。[本轮串口](../../evidence/proj63/2026-12-06-stage1/measurement/01-rtmutex.serial.txt)
- 同一轮的取消场景中，L（42）持续持锁。W（43）先等，H（44）后等。L 的有效值依次为 **79 → 39 → 19**。H 因信号离开后，L 降至 **39**。W 也离开后，L 回到 **79**，此时 L 还未解锁。这样可以单独验证“保留仍在等待的线程带来的提升”。[原始事件](../../evidence/proj63/2026-12-06-stage1/measurement/events.csv)

## 实验边界与构建来源

| 项 | 本轮实际取值 |
| --- | --- |
| 开发副本 | `/home/zhoujingyi/KernAdapt-proj63-development`，本地分支 `proj63-local`，起点 `03f5bb0f9654134074adbb26fbb2ac8b740de89e`。开始时仅有两个未跟踪的 owner-progress-monitor 二进制，起始状态和散列见[环境记录](../../evidence/proj63/2026-12-06-stage1/environment.txt)。 |
| 宿主 | Ubuntu 22.04.5 / WSL2，`6.18.58.1-microsoft-standard-WSL2-scx`。本轮宿主 `CONFIG_SCHED_CLASS_EXT=y`、`CONFIG_DEBUG_INFO_BTF=y`，sched_ext 状态为 `disabled`。当前用户不能读写 `/dev/kvm`，tracefs 函数列表不可读，默认 headers 缺少 sched_ext/libbpf 完整源码。锁实验在独立 QEMU 客体内直接采样。[宿主预检](../../evidence/proj63/2026-12-06-stage1/host-preflight.txt) |
| 内核来源 | 采用题面建议的社区主线，固定 Linux **v6.18**，提交 `7d0a66e4bb9081d75c82ec4957c50034cb0ea449`。从 kernel.org 获取发行源码，核对 SHA-256 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。原树为实验目录中的 `linux-6.18/`，加入夹具的树为 `src-632a55abab00ed8f2aac/`，构建另用 `build-baseline/`。 [上游标签](https://github.com/torvalds/linux/releases/tag/v6.18) · [标签解析记录](../../evidence/proj63/2026-12-06-stage1/upstream-tag.txt) · [文件散列](../../evidence/proj63/2026-12-06-stage1/source.sha256) |
| 工具与虚拟机 | GCC 11.4.0、GNU ld 2.38、Make 4.3、Python 3.10.12、静态 BusyBox 1.30.1。QEMU 6.2.0 使用 TCG，`pc`、`-cpu max`、2 个 vCPU、384 MiB、无虚拟网卡。独立工作目录 `/home/zhoujingyi/proj63-vm-stage1`。 |
| 两组配置 | 两组使用同一份 bzImage、initramfs 和完整配置，仅将引导参数 `proj63.lock` 取为 `native` 或 `rtmutex` 来选择锁类型。客体 `PREEMPT=y`、`PREEMPT_RT=n`、`RT_MUTEXES=y`、`SCHED_PROXY_EXEC=n`、`HZ=1000`。lockdep、DEBUG_MUTEXES 和 DEBUG_RT_MUTEXES 开启。客体编译及运行记录均显示 sched_ext 关闭，未加载 LockCoop。 [完整 .config](../../evidence/proj63/2026-12-06-stage1/measurement/baseline.config) · [三个镜像输入散列与 QEMU 版本](../../evidence/proj63/2026-12-06-stage1/measurement/run.json) |
| 对上游的改动 | `fixture-build.patch` 在 `kernel/Kconfig.locks` 与 `kernel/locking/Makefile` 接入测试开关 `CONFIG_PROJ63_MUTEX_VM_TEST`，默认关闭。脚本另复制一个 C 夹具。逐文件比较只有这三处差别。原生锁、rt_mutex 和调度器实现来自同一上游版本。当前两组的 `pi_config=0`。`CONFIG_PROJ63_MUTEX_PI` 是为队员补丁预留的接口。 [源码差异](../../evidence/proj63/2026-12-06-stage1/source-differences.txt) · [补丁](../../tests/proj63/mutex-vm/fixture-build.patch) |

## 夹具怎样排除时序误判

1. CPU0 上的控制线程依次启动并等待各工作线程就绪。L、M、H、W 都固定在 CPU1。L 成功获取测试锁、记录自己的 TID 后，在持锁状态下等候放行。日志中的 `lock_id` 标识本次启动内实际使用的静态锁对象，1 对应普通 mutex，2 对应 rt_mutex。TID 也按启动和场景解释。
2. 等待线程先验证对已占用锁的 trylock 失败，再发出就绪信号并进入待测加锁 API。两者之间只做内存记录。控制线程在 L 仍持锁时用 `wait_task_inactive()` 确认等待者以预期状态睡眠并离开运行队列，再在同一同步点依次记录等待者、锁和 L 的优先级。记录中的 CPU 是被采样任务绑定的 CPU。见夹具的 `record`、`waiter_fn` 与 `blocked`。[夹具源码](../../tests/proj63/mutex-vm/proj63_fixture.c)
3. 反转场景中，CPU1 上的同一次 IPI 同时放行 L 和 M。L 做 250,000 次、M 做 12,000,000 次固定整数运算并校验结果。用 `ktime_get_ns()` 保存事件，所有工作结束后才逐条打印。分析使用事件内的 `ns`，串口行首的时间是打印时间。[运行与校验脚本](../../tests/proj63/mutex-vm/)
4. 每次冷启动跑五种场景。按普通、rt、普通、rt 的固定次序交替 20 对。客体同步点超时 5 秒，每次 QEMU 另有 60 秒宿主看门狗。每一次尝试保留命令、退出码、耗时和串口散列。分析按预定轮次统计，缺失、超时、顺序错误、优先级错误或互斥检查失败均保留并计为失败。[逐次启动状态](../../evidence/proj63/2026-12-06-stage1/measurement/boots.csv)

| 场景 | 本机实际断言 | 普通 / rt 有效数 |
| --- | --- | ---: |
| 无竞争 | 获取、释放、再次 trylock 成功。基础与有效优先级一致，最终占用计数为零。L 从尝试到持有的中位数分别为 0.110 与 0.226 ms，含夹具采样、计数和运行环境开销。 | 20 / 20 |
| L–H–M 反转 | 核对 H 阻塞、L 的提升及释放后恢复，并分别要求 M 完成早于 L 工作、H 取得锁早于 M 工作。 | 20 / 20 |
| 两名等待者 | H 先等，较低优先级的 W 后等。在 rt 组，L 保持 19，两人最终都取得锁。普通组 L 保持 79。 | 20 / 20 |
| 可中断等待取消 | W 先等、H 后等。依次给 H、W 发 SIGUSR1。两人都返回 `-EINTR` 并退出，检查 L 仍持锁时的两次重算。 | 20 / 20 |
| 致命信号取消 | H 在 `*_lock_killable` 内阻塞，收到 SIGKILL，返回 `-EINTR` 并退出。rt 组中 L 在自己解锁前已从 19 回到 79。 | 20 / 20 |

正式批次 **40/40 次启动、200/200 个场景有效**，没有超时、互斥计数异常或脚本识别的 lockdep / kernel 告警。H 等锁时间从调用加锁前到成功返回后，包含控制线程确认睡眠和放行的时间。单看放行至 H 取得锁，普通组中位数/P95/最大值为 **11.747 / 12.856 / 13.153 ms**，rt 组为 **0.924 / 1.417 / 1.475 ms**。中位数取中间两值的平均，P95 取升序第 19 个值（20 个样本）。独立启动数低于 100，省略 P99。无竞争与多个等待者的详细分位数见统计表。取消场景没有成功获取时延。[统计结果](../../evidence/proj63/2026-12-06-stage1/measurement/summary.csv)

这些毫秒数反映本机 TCG、启用调试锁、固定工作量下的行为，包含模拟器和宿主调度开销。适合复验机制、工作顺序和同机对照。目标硬件时延及大赛平台成绩需用目标镜像重新测量。WSL 可继续作编辑、编译和启动客体的宿主，正式构建的架构、托管仓库、Docker 配置和基准以赛区对 proj63 的确认为准。当前证据只覆盖 x86_64。[此前题面核对](赛题对照与评估.md)

## 队员接手的核心文件与验收条件

下列行号均针对指定的 Linux v6.18 源码。**建议优先评审复用现有 rt_mutex PI 引擎。** 它已经维护每把锁的等待者、持锁任务的最高捐赠者以及调度器的有效优先级。在 PREEMPT_RT 下，普通 mutex 已有相应的 API 包装，可用于逐项比较。队员需决定非 RT 普通 mutex 的表示、初始化、与现有调用者的契约及锁顺序。只在几处手工改 `p->prio` 会漏掉调度队列、其他捐赠和引用生命周期。[上游 PI 设计](https://docs.kernel.org/6.18/locking/rt-mutex-design.html) · [上游普通 mutex 语义](https://docs.kernel.org/6.18/locking/mutex-design.html)

| 队员工作 | 应读或可能改动的文件、入口 | 验收条件 |
| --- | --- | --- |
| 默认关闭的普通 mutex PI 配置与表示 | `kernel/Kconfig.locks`。`include/linux/mutex_types.h:41,63`。`include/linux/mutex.h:78,114`。`kernel/locking/mutex.c:47`。PREEMPT_RT 包装见 `kernel/locking/rtmutex_api.c:518–643`。同时核对静态 `DEFINE_MUTEX`、动态初始化、lockdep 和销毁。 | 同一补丁、同一源码可编两套非 RT 内核。关闭为原生行为。打开后夹具仍调用普通 mutex API。两份配置只有团队开关不同。不能以打开 PREEMPT_RT 或在夹具中换锁代验。 |
| 实际阻塞者与真实 owner 对应 | `kernel/locking/mutex.h:14,43`、`mutex.c:87,150,163,191,203,562,632`。从 `__mutex_lock_common` 和 `__mutex_add_waiter/__mutex_remove_waiter` 跟踪进入与离开慢路径。普通锁的 owner 原子字含标志位，非 ww 等待者按 FIFO 入队，`struct mutex_waiter` 位于等待线程的栈上。核对快路径、乐观自旋、真正入队和并发换主的边界。 | 尝试、trylock 失败本身不产生持续捐赠。L 持锁且 H 已睡眠时，L 的基础值仍为 79，有效值成 19，先于 M 运行。当 H、W 到达次序互换，始终取最高有效捐赠。 |
| 调度更新、锁顺序与任务引用 | `kernel/locking/rtmutex.c:349,508,516,527,1203,1267` 的 `task_blocks_on_rt_mutex`、`rt_mutex_adjust_prio` 在锁的等待者树与 owner 的 `pi_waiters` 间维护每把锁的最高等待者。正常入队路径先持锁的 `wait_lock`，再持相应任务的 `pi_lock`。`kernel/sched/core.c:7327–7356` 的 `rt_mutex_setprio` 在任务运行队列锁下更新有效优先级并维护 `pi_top_task`。`rt_mutex_adjust_prio_chain` 链行走跨锁前由调用方取得任务引用，反向取锁时 trylock、退让并重新检查，见 `rtmutex.c:678,845,1294,1582`。 | 写出保护每个字段的锁和成对 get/put 的位置。不得把无保护的 owner 指针或已返回的栈 waiter 跨解锁保存。调度策略和基础优先级保持原值。多把锁的有效捐赠必须一起算。lockdep 开启运行且无告警。 |
| 解锁、所有权交接与取消 | `mutex.c:219,655,663,726,745,915–965`。`__mutex_unlock_slowpath` 和 `__mutex_handoff` 负责释放与交接。获取慢路径先尝试接收 handoff，再判信号。部分解锁可在取得 wait_lock 前原子清除 owner。注意 WAITERS/HANDOFF/PICKUP、唤醒队列及新 owner。比照 `rtmutex.c:1312,1539` 的 `mark_wakeup_next_waiter`、`remove_waiter` 在解锁或取消时移除原捐赠、选下一位并重算。 | H、W 依次取消后 L 依次降至 39、79。最终无捐赠后再解锁仍为 79。再测解锁与取消竞态、多个锁同时给同一任务捐赠、接手后仍有等待者，以及重复创建/结束等待任务。检查活性、互斥、悬挂引用及遗留提升。 |
| API、嵌套、调度类与阶段范围 | 本轮实跑 `mutex_init/lock/unlock/trylock/lock_interruptible/lock_killable/destroy` 及相应 rt 获取/解锁入口。调试配置会把普通加锁路由到 lockdep 包装。补查 `mutex.c:812–851,1036,1161`（nested/IO/原子计数）和 `include/linux/ww_mutex.h:28`。ww 共享基础设施且有独立次序规则。 | 本夹具覆盖单把锁、多名 FIFO 等待者。不同锁嵌套、多跳 H→L1→L2、CFS/nice 与截止期、IO、ww、rwsem、rwlock 和无调试快路径尚需各自的实现边界与用例。普通 mutex 禁止同任务递归加同一把锁。上游 `__waiter_prio` 对普通非实时等待者采用统一排序值，FIFO 结果不能代表各 nice 档。 |

**异常退出范围**　本轮验证的是阻塞线程收到信号、加锁返回错误、线程结束后清除捐赠。夹具 `spawn` 持有任务引用，`join` 用 `kthread_stop_put` 回收，等待者退出后的记录只用数值 TID。持锁任务应自己释放锁再退出，这是普通内核 mutex 的调用契约，见 `include/linux/mutex_types.h:14–27`、`kernel/exit.c:988`。现有样本不能穷尽并发交接或证明不存在引用泄漏。团队实现应另做并发退出与获取竞态压力测试。

**验收门槛**　用下节的 `--team` 让两组都走 `proj63.lock=native`。至少五对交替启动，每对都要有真实 owner、H 与锁的关联、提升和恢复、M 与 H 的执行顺序，以及全部失败记录。本机已建立 20 对参考，建议复用相同轮数。夹具里给 L 手工改优先级、只测时延、只跑阳性对照或只看 LockCoop 探针，均不能据以通过普通 mutex 的开关验收。LockCoop 的时间片和 CPU 放置优化可以保留。本夹具使用的 SCHED_FIFO 线程由实时调度类管理，sched_ext 不给这些线程分配时间片。若需声称两个机制对某种工作负载叠加有效，应单独测量该工作负载的调度类和开关组合。[Linux 6.18 sched_ext 管理的调度策略](https://docs.kernel.org/6.18/scheduler/sched-ext.html)

## 本机复跑

已编好镜像时，下面的命令先核对已交付的串口并重算 CSV，再在一个新目录重复正式测量。全程运行在本地普通用户下。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
T=tests/proj63/mutex-vm
LAB=/home/zhoujingyi/proj63-vm-stage1
E=evidence/proj63/2026-12-06-stage1
python3 "$T/analyze.py" "$E/measurement"
RUN=$(mktemp -d "$LAB/recheck.XXXXXX")
python3 "$T/run.py" --lab "$LAB" --out "$RUN/measurement" --pairs 20 --accel tcg
make test-proj63
git diff --check
```

从空目录构建。已验证的宿主工具包括 x86_64 GCC、binutils、make、bison、flex、bc、libelf/libssl 开发文件、curl、tar/xz、patch、flock、Python 3 和静态 BusyBox（Ubuntu 的 `busybox-static`）。QEMU 可使用系统安装，也可在 Ubuntu 22.04 amd64 中按本地 apt 索引下载校验后仅解包到实验目录。构建时间戳固定以便复现。实际测量时间看每次启动的 JSON。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
T=tests/proj63/mutex-vm
FRESH=$(mktemp -d /home/zhoujingyi/proj63-vm-stage1/rebuild.XXXXXX)
if ! command -v qemu-system-x86_64 >/dev/null; then "$T/local-qemu.sh" "$FRESH"; fi
JOBS=8 "$T/build.sh" "$FRESH" baseline
python3 "$T/run.py" --lab "$FRESH" --out "$FRESH/measurement" --pairs 20 --accel tcg
```

队员补丁准备好后，在新的实验目录运行以下命令。将 `PATCH` 改为队员对 v6.18 的真实补丁。普通 mutex PI 的 Kconfig 符号约定为 `CONFIG_PROJ63_MUTEX_PI`、默认关闭。工具要求两组的源码标识和 initramfs 相同，且完整配置仅相差该开关。当前交付没有可供执行这一组的队员补丁。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
T=tests/proj63/mutex-vm
TEAMLAB=$(mktemp -d /home/zhoujingyi/proj63-vm-stage1/team.XXXXXX)
PATCH=/absolute/path/to/team-mutex-pi.patch
if ! command -v qemu-system-x86_64 >/dev/null; then "$T/local-qemu.sh" "$TEAMLAB"; fi
"$T/build.sh" "$TEAMLAB" off "$PATCH"
"$T/build.sh" "$TEAMLAB" on "$PATCH"
python3 "$T/run.py" --lab "$TEAMLAB" --out "$TEAMLAB/measurement" --pairs 20 --accel tcg --team
```

## 失败、回归与贡献记录

| 记录 | 结果与处理 |
| --- | --- |
| [第一次内核构建](../../evidence/proj63/2026-12-06-stage1/build-01.txt) · [修复后构建](../../evidence/proj63/2026-12-06-stage1/build-02.txt) | 显式请求顶层目标 `usr/gen_init_cpio` 报 `No rule to make target`。改为构建 `bzImage`，再调用 Kbuild 已生成的工具打包 initramfs。 |
| [第一次预跑](../../evidence/proj63/2026-12-06-stage1/pilot-01/) · [修复后预跑](../../evidence/proj63/2026-12-06-stage1/pilot-02/) | 初次两种锁各一次均在 QEMU 初始化时报 `accel_init_ops_interfaces`，退出码 −6，客体未启动。解包 `qemu-system-common` 并设置本地 `QEMU_MODULE_DIR` 后，两次预跑均启动，10 个场景通过。预跑独立保存，正式统计使用 measurement 目录。 |
| [空目录重建](../../evidence/proj63/2026-12-06-stage1/clean-rebuild.txt) · [独立启动](../../evidence/proj63/2026-12-06-stage1/clean-smoke/) | 使用同一已校验的发行包，在新的源码目录和输出目录构建并重新准备 QEMU。完整配置、bzImage、initramfs 的[三个 SHA-256](../../evidence/proj63/2026-12-06-stage1/rebuild-hashes.txt) 全部复现。重建镜像各启动一组，共 2/2 次启动、10/10 个场景通过。这些数据单独保存。 |
| [仓库回归](../../evidence/proj63/2026-12-06-stage1/test-proj63.txt) · [smoke](../../evidence/proj63/2026-12-06-stage1/repo-smoke.txt) · [demo](../../evidence/proj63/2026-12-06-stage1/demo.txt) | `make test-proj63`（含 build）通过，`make test` 通过 29 项，`make demo` 通过。demo 所读的 140 个样本和原项目图表属于历史实验。 |
| [修改文件清单](../../evidence/proj63/2026-12-06-stage1/changed-files.txt) · [交付校验](../../evidence/proj63/2026-12-06-stage1/verification.txt) | 本地提交包括夹具、接线补丁、构建/运行/分析脚本、新实验原始数据及本次交接材料。可在仓库运行 `git log -1 --format=%H -- docs/proj63/普通mutex第一阶段复验.md` 定位本次提交。 |

队员指定本轮实验范围、明确核心锁层由队员设计实现，并确认当前没有队员补丁。本轮由 OpenAI Codex（GPT-6，CLI 0.174.0-alpha.17）辅助完成源码走读、测试夹具、构建与统计脚本、本机运行、故障修复及本交接文档和工作簿。核心补丁合入时，队员按本人实际设计、代码差异和复核结果补记贡献。Linux 与原项目作者保留原署名和许可，新增内核测试文件带 GPL-2.0-only SPDX。原有答辩、报告与实验资料保留在原位置。[赛题与章程记录](赛题对照与评估.md)
