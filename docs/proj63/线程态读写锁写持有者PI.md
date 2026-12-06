# 线程态 opt-in 读写锁的写持有者优先级继承

在 Linux v6.18 非 PREEMPT_RT 的 x86_64 客体中，显式迁移到 `struct proj63_thread_rwlock` 的锁可以让高优先级读者或写者向低优先级写持有者捐赠优先级。两组使用同一组调用，宏关使用 `rwlock_t`，宏开使用前序已验证的 rtmutex-backed rwsem。原生 `rwlock_t` 的定义与入口均保留。实验原型、夹具和回放工具由 Codex AI 辅助生成，行为依据 Linux v6.18 源码与保留的真实客体串口判定。[补丁](../../patches/proj63/thread-rwlock-pi.patch) · [夹具](../../tests/proj63/rwlock-vm/fixture.c)

## 对照结果

最终正式批次使用 10 对交替冷启动，每臂 10 次。每次分别运行 3 组锁竞争和 6 项原生接口检查。Linux 的 `prio` 数值越小优先级越高。各个线程的 FIFO 优先级只在创建时设置一次。[逐项结果](../../evidence/proj63/2026-12-06-thread-rwlock-pi/summary.csv) · [完整串口、配置和 CSV](../../evidence/proj63/2026-12-06-thread-rwlock-pi/measurement.tar.gz)

| 高优先级线程等待谁 | 宏关，10 次 | 宏开，10 次 |
| --- | --- | --- |
| 读者 H 等待写持有者 L | H 在原生读慢路径自旋，L 在持有、竞争及释放后均为 79 | H 在该锁上睡眠，L 的有效值为 79 → 19 → 79，H 随后取得读锁 |
| 写者 H 等待写持有者 L | H 在原生写慢路径自旋，L 一直为 79 | H 在该锁上睡眠，L 为 79 → 19 → 79，H 随后独占写锁 |
| 写者 W 等待两个读者 R1、R2 | 写者排队自旋，两名读者同时持锁，有效值分别为 79、59 | 写者睡眠，两名读者仍为 79、59。R2 退出时 R1 仍持锁，R1 退出后 W 才获得写锁 |

每臂 30/30 组竞争通过，所有工作线程都完成。每臂 60/60 项原生接口检查通过。原生 `read_lock`、`write_lock` 的抢占深度增量为 1。读、写两个 `irqsave` 接口均在持锁时关闭 IRQ。两个 `_bh` 接口的软中断计数非零，抢占计数增量均为 513。六个入口释放后均恢复原有抢占及 IRQ 状态。这里检验线程上下文中六个原生调用的状态变化，未从实际硬中断处理函数发起竞争。[逐次记录](../../evidence/proj63/2026-12-06-thread-rwlock-pi/measurement.tar.gz)

## 锁的适用范围

显式迁移要求把锁实例改为 `struct proj63_thread_rwlock`，通过 `proj63_thread_rwlock_init()` 初始化，并把该实例的全部读写调用改为 `proj63_thread_{read,write}_{lock,unlock}()`。获取锁前须允许睡眠，两个获取入口均调用 `might_sleep()`。为使同一调用者可在两臂运行，临界区须短且不阻塞，不递归或嵌套获取此类锁，不混用后端、IRQ/BH 或原生接口。初始化宏保留底层每个调用点的 lockdep 类。普通未迁移的 rwlock 实例继续走内核原有路径。

`CONFIG_PROJ63_RWLOCK_PI` 默认关闭，依赖 `CONFIG_PROJ63_RWSEM_PI=y` 与 `CONFIG_PREEMPT_RT=n`。宏开时沿用 rwbase 的单写者 PI，活跃读者没有逐线程的捐赠记录。该接口改变竞争时的等待方式、抢占与读者接纳语义。仅适用于经调用点审计的线程态锁。此处只对显式类型与夹具调用点做了迁移。[前置 rwsem 的结果与边界](普通rwsem写持有者PI.md)

## 如何确认实验实际命中

每次启动使用 QEMU 6.2 TCG、4 vCPU、384 MiB，客体内设置并回读 `sched_rt_runtime_us=-1`，`sched_rt_period_us=1000000`。两套镜像使用相同源码、initramfs、启动参数和诊断选项，两份完整配置的行集合只差 `CONFIG_PROJ63_RWLOCK_PI`。CPU0 固定控制者。写持有者固定 CPU1，等待者固定 CPU2。双读者场景分别占用 CPU1、CPU2，写者使用 CPU3。所有线程先创建与绑核，再按阶段唤醒。工作线程持锁时只执行有截止时间的原子门及计数。控制者在每组工作线程结束后集中打印观测。

在两个写持有者场景，两臂均在 L 获锁后唤醒 CPU1 上预先创建的 FIFO90 辅助线程。它的调度优先级高于 L 和 H。宏开时该线程抢占 L，H 因而可以结束 rtmutex 的乐观自旋并真正睡眠。宏关时锁内禁止抢占，辅助线程须等 L 释放锁方能运行。快照要求宏开时辅助线程已运行、L 已离开 CPU，宏关时辅助线程尚未运行、L 仍在 CPU。两臂都核对辅助线程实际在 CPU1 以基本优先级 9 运行并退出。H 的 FIFO80 与 L 的 FIFO20 保持固定。L 的释放后有效值由 L 自己在解锁返回后立即记录。

宏关用 x86 qrwlock 的排队锁与计数字检查自旋慢路径，另核对 H/W 在自己的 CPU 上、任务状态为 TASK_RUNNING 且尚未进入临界区。三个场景的计数字依次为 767、511、1280。宏开用等待者自己的 blocker 标签核对具体锁及读写类型，并要求 `rwsem_is_contended()`、TASK_UNINTERRUPTIBLE、脱离 CPU 和 `wait_task_inactive()` 同时成立。每次捐赠快照都校验写持有者身份，实测 `normal_prio` 和 `prio`，以成功加锁后的独占／共享计数观察互斥。TCG 结果只用于验证这些功能事实，不提供实机吞吐或延迟结论。

## 修订与复现

第一轮内核编译因缺少声明 `task_pid_nr()` 的头文件失败，已保存完整日志。初版夹具的 10 对正式试验有 19/20 次启动通过，08-on 的写者等写者场景无法在门限内确认 H 已睡眠。旧串口只记录了缺少等待证据，不能判定当次失败的唯一原因。v6.18 的 `rtmutex_spin_on_owner()` 允许等待者在写持有者仍占用 CPU 时乐观自旋，初版还在 L 持锁期间创建 H。修订将创建过程移到获锁之前，并通过 FIFO90 控制持有者的可抢占状态。旧批次独立封存，不计入最终批次。中间版在增加显式抢占握手前另通过 1 对探测。最终分析器使用改写后的串口和重新计算的校验和验证 7 个负例，包括缺失 PI 提升、恢复、抢占或原生 IRQ 屏蔽。[首轮编译失败](../../evidence/proj63/2026-12-06-thread-rwlock-pi/first-build-failed.log.gz) · [初版原始记录](../../evidence/proj63/2026-12-06-thread-rwlock-pi/preliminary-runs.tar.gz) · [负例结果](../../evidence/proj63/2026-12-06-thread-rwlock-pi/negative-tests.txt)

在 WSL 项目根目录复用已构建镜像，输出使用新目录。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB="$BASE/team.thread-rwlock.R1/accepted"
OUT=$(mktemp -d "$BASE/thread-rwlock-recheck.XXXXXX")
python3 -B tests/proj63/rwlock-vm/measurement.py --lab "$LAB" --out "$OUT/measurement" --pairs 10
```

重新构建时使用固定 v6.18 源码压缩包和静态 BusyBox。若宿主已安装 `qemu-system-x86_64`，运行器将直接使用该程序。

```bash
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB=$(mktemp -d "$BASE/thread-rwlock-build.XXXXXX")
ln -s "$BASE/qemu" "$LAB/qemu"
JOBS=20 bash tests/proj63/rwlock-vm/build.sh "$BASE/cache/linux-6.18.tar.xz" "$LAB"
python3 -B tests/proj63/rwlock-vm/measurement.py --lab "$LAB" --out "$LAB/pilot" --pairs 1
python3 -B tests/proj63/rwlock-vm/test_measurement.py --pilot "$LAB/pilot" --scratch "$LAB"
python3 -B tests/proj63/rwlock-vm/measurement.py --lab "$LAB" --out "$LAB/measurement" --pairs 10
```

原始证据含每次启动的命令、退出状态、串口和哈希，两份完整配置与配置／镜像 SHA-256，以及逐任务、逐原生接口和抢占辅助线程的 CSV。复查正式归档无需启动虚拟机。

```bash
EVID=evidence/proj63/2026-12-06-thread-rwlock-pi
(cd "$EVID" && sha256sum -c SHA256SUMS)
OUT=$(mktemp -d)
tar -xzf "$EVID/measurement.tar.gz" -C "$OUT"
python3 -B tests/proj63/rwlock-vm/measurement.py --replay --out "$OUT/measurement"
```
