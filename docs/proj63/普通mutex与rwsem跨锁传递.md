# 普通 mutex 与 rwsem 跨锁传递

来源与改动边界见[本次交付的来源对照](../../ATTRIBUTION-PROJ63.md)：基线 KernAdapt、Linux rtmutex、两份普通锁补丁和跨锁夹具分别列示。

在双 CPU 的非 PREEMPT_RT Linux v6.18 客体内，H 在 L1 的外锁 D1 上睡眠，L1 在 L2 的内锁 D2 上睡眠。D1、D2 分属普通 mutex 和普通 rwsem。双 PI 宏开启后，H 的有效优先级沿两条真实等待边传到 L2。L2 交锁后先恢复，L1 保持 H 的优先级，直至交出 D1。将两把锁的类型对调后也观测到这一顺序。

## 两种方向与四臂控制

正向场景中，L1 持有 mutex，随后调用 `down_write` 等待 L2 的写锁，H 调用 `mutex_lock` 等待 L1。逆向场景中，L1 持有 rwsem 写锁，随后调用 `mutex_lock` 等待 L2，H 调用 `down_read` 等待 L1。第三个场景使用正向的锁，以 `mutex_lock_interruptible` 建立 H 的等待，再由 CPU0 发送 SIGUSR1 并验证实际返回值 `-EINTR`。

Linux v6.18 同一棵实验树依次应用仓库内现有的普通 mutex 与普通 rwsem 补丁，两类锁复用 Linux rtmutex 传播与撤销逻辑。本次新增代码是客体测试夹具、四臂构建与数据校验。D1、D2 的两套声明有独立地址和独立 lockdep 类。每个场景在竞争开始前创建三个内核线程，绑定 CPU1，分别只设置一次 SCHED_FIFO 的基础优先级。采样线程在 CPU0 放行或等候信号。L2、L1、H 的内核基础优先级分别为 89、59、19，数值越小优先级越高。

两位配置依次代表 `CONFIG_PROJ63_MUTEX_PI` 和 `CONFIG_PROJ63_RWSEM_PI`。四臂固定 initramfs、内核源码、编译器及除两个开关外的完整配置，均开启锁依赖检查、mutex / rtmutex / rwsem 调试、hung-task blocker。H 和 L1 都已睡在目标锁上时，各臂的 **L1 / L2** 有效优先级如下。

| 等待顺序（由 H 向 L2） | 00 | 11 | 01（只开 rwsem） | 10（只开 mutex） |
| --- | --- | --- | --- | --- |
| mutex → rwsem 写锁 | 59 / 89 | 19 / 19 | 59 / 59 | 19 / 89 |
| rwsem 读等待写持有者 → mutex | 59 / 89 | 19 / 19 | 19 / 89 | 59 / 59 |

## 逐级撤销与中断

日志在成功获得锁后记录进入，在解锁调用前后分别记录离开与返回。CPU0 等前一个持有者完成解锁、下一个持有者完成加锁，两项都确认后才采样。交接时允许高优先级线程抢占刚解锁的线程。H、L1、L2 在最终采样后才依次退出，并由控制线程确认返回值。

| 双宏开启的稳定检查点 | D1、D2 的持有和等待状态 | L1 / L2 |
| --- | --- | --- |
| base | L1 独占 D1，L2 独占 D2，均无锁等待 | 59 / 89 |
| middle | L1 已阻塞于 D2，H 尚未尝试加锁 | 59 / 59 |
| chain | H 已阻塞于 D1，L1 仍阻塞于 D2 | 19 / 19 |
| transfer | L2 已释放 D2，L1 同时持有 D1 和 D2，H 仍等待 | 19 / 89 |
| outer_only | L1 已释放 D2，继续持有 D1，H 仍等待 | 19 / 89 |
| released | L1 已释放 D1，H 已获得 D1 | 59 / 89 |
| cancelled（独立场景） | H 已返回 -EINTR，L1 仍在 D2 上等待 L2 | 59 / 59 |

在取消场景中，L2 的完整轨迹为 89 → 59 → 19 → 59 → 89，最后一次恢复发生于交出 D2。有效优先级来自任务的 `prio`，基础优先级来自 `normal_prio`。两个持有者的 TID 通过内核独占 owner 查询取得。逆向场景中 H 最后获得的是读锁，日志另外保存 rwsem 活跃读态和 H 调用返回事件。

每次冷启动的原始串口保存两把锁的地址。低两位在挂起任务的 `blocker` 字段中编码等待类型，mutex 为 0、rwsem 读等待为 2、写等待为 3。两个等待点均用匹配的休眠状态和完整目标锁地址确认。以双开预检正向为例，D1=`ffffffff81838360`、D2=`ffffffff818382c0`，L2 / L1 / H 的 TID 为 37 / 38 / 39；两者等待时 L1 blocker=`ffffffff818382c3`，H blocker=`ffffffff81838360`。地址按该次启动的头记录解释。

## 正式批次与原始数据

正式四臂各完成 10 次冷启动，共通过 **40/40 次启动、120/120 个场景**。原始日志包含 880 个来自 CPU0 的阶段快照、1,960 条 CPU1 工作线程事件。四臂预检通过 4/4 次启动、12/12 个场景。另行归档的两次单臂首测各通过 3/3 个场景。正式样本无超时、内核告警或规则失败。将正式归档另解到新目录后，重新生成的三个 CSV 与原结果逐字节一致。

校验器分别拒绝 11 种经过篡改的真实预检副本。覆盖错误的传递或残留捐赠、错误 blocker、伪成功的中断、交接 owner 丢失、读锁状态丢失、错误开关臂仍发生传播、事件序号紊乱等情形。每个反例更新原始串口校验和后再复判，验证了对内容的检查。

[正式结果逐场表](../../evidence/proj63/2026-12-06-mixed-pi/summary.csv) · [完整串口、配置、命令及逐动作记录](../../evidence/proj63/2026-12-06-mixed-pi/measurement.tar.gz) · [预检原始数据](../../evidence/proj63/2026-12-06-mixed-pi/pilot.tar.gz) · [11 项反例](../../evidence/proj63/2026-12-06-mixed-pi/negative-tests.txt) · [环境与来源](../../evidence/proj63/2026-12-06-mixed-pi/provenance.txt) · [归档 SHA-256](../../evidence/proj63/2026-12-06-mixed-pi/SHA256SUMS)

## 重建与复核

在有 x86-64 内核工具链、static BusyBox、Python 3、qemu-system-x86_64 的 Linux 环境执行。亦可按仓库既有 `mutex-vm/local-qemu.sh` 生成实验室私有 QEMU。四个镜像均从本地 SHA-256 已固定的 linux-6.18.tar.xz 产生。脚本接收一个新实验室目录，每次采集另给一个全新输出目录。每轮轮换四臂的首个启动项，采集命令的 `--arms 00 11` 可复跑双臂主对照。

```bash
lab=$(mktemp -d)
tests/proj63/mixed-vm/build.sh /path/to/linux-6.18.tar.xz "$lab" > "$lab/build.log" 2>&1
python3 -B tests/proj63/mixed-vm/measurement.py --lab "$lab" --out "$lab/pilot" --pairs 1
python3 -B tests/proj63/mixed-vm/measurement.py --lab "$lab" --out "$lab/formal" --pairs 10
python3 -B tests/proj63/mixed-vm/test_measurement.py --pilot "$lab/pilot" --scratch "$lab"
python3 -B tests/proj63/mixed-vm/measurement.py --out "$lab/formal" --replay
```

本实验覆盖 rwsem 的独占写持有者与普通 mutex 的混合依赖、一个读等待者、一次可中断 mutex 等待撤销。单次冷启动中的三种场景使用控制门保持各个观测点，运行时间包含人为等待。多个活跃读持有者分别接收捐赠、生产负载下的开销及目标硬件性能需要独立实验。
