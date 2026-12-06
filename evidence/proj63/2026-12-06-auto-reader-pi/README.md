# 普通 rwsem 双读者顺序 PI 的三臂冷启动

在 WSL2 上用 QEMU TCG 启动四核 x86_64 Linux 6.18，六个区组共 18 次冷启动全部通过。一个区组内包含原生、关、开三臂；六个区组各用一种排列。每个客体独立报告启动 ID、真实 kernel release、退出状态和串口。每次启动包含七个并发场景及两种读持有跨任务转移。

| 臂 | 核心锁实现 | 自动读者 PI | 冷启动 | 写者实际睡眠快照 | 观察到读者提升 |
| --- | --- | --- | ---: | ---: | ---: |
| native | 原生 v6.18 | 无 | 6/6 | 102 | 0 |
| off | 普通 rwsem 写者 PI | 关 | 6/6 | 102 | 0 |
| on | 与 off 同源码 | 开 | 6/6 | 102 | 84 |

native 的 rwsem.c、rwbase_rt.c、rwsem.h、kernel/sys.c 均已逐字节校验为上游归档内容。三个客体使用相同夹具和 initramfs。off/on 的完整内核配置仅差 `CONFIG_PROJ63_RWSEM_READER_PI`，均保留既有写者 PI。原生和 off 的差异包括已有 rwsem 后端，自动读者功能以 off/on 作因果对照。

**取得与释放。** 两名 kthread 具备 FIFO10、FIFO30 的基础优先级，分别绑定 CPU1、CPU2。其读路径只调用 `down_read(&sem)` 和 `up_read(&sem)`，取得后在临界区内等待 completion。FIFO80 写者绑定 CPU3，真正尝试普通写锁。CPU0 的控制线程用独立持有计数、任务 TID、调度状态、活动优先级、阻塞地址与 W 的真实 rtmutex 等待对象核对结果。正常不可中断写等待的 blocker 为该 rwsem 的地址加写者标记；killable 等待沿用已有接口的零 blocker，另外确认写调用尚未返回、任务睡眠、所在 guard 和真实持有者。独占写者退出后两读者恢复基础优先级。

| 开臂实际观测 | 结果 |
| --- | --- |
| R0、R1 依次取得，W 随即阻塞 | slot0 owner=R0，W 等 slot0；R0 的内核有效优先级 89→19，R1 保持 69 |
| R0 先释放 | W 转为等待 slot1，R0 回到 89，R1 从 69 提至 19 |
| R1 先释放 | W 继续等待 R0 的 slot0，R1 退出后没有遗留捐赠 |
| 改为 R1 先取得 | R1 成为 slot0 owner；实际捐赠对象随取得次序改变 |
| 两名读者均未释放时取消 W | `down_write_killable()` 返回 −EINTR（−4）；signal 清除，读持有仍在，两读者均回到基础优先级；同一写者重试后重新建立正确链 |
| 仅余最后一名读者时取消 | 该读者立即回到基础优先级，同一写者在仍持锁期间重试并再次等待真实 slot1 |
| 第三名读者超出两个槽 | 第三人照常获得普通读锁。前两人释放后 W 等普通读计数，第三人保持 FIFO15，直到其释放 W 才进入独占区 |
| 普通未选择实例 | 即使在开臂，两名读者也无提升；其余互斥和排空行为正常 |

每臂各有 240 条阶段快照。开臂 84 次提升中，W 的实际等待对象为 slot0 的 48 次、slot1 的 36 次。每条提升快照都只出现一名被提升读者。开臂 18 条已睡眠但无捐赠的写者快照来自未选实例（12）或只余未追踪的第三读者（6）。全批合计 36 次真实信号取消，覆盖两名读者仍持锁和仅剩一名两种状态。

**适用范围。** 普通 API 上的读者登记自动完成，实例须以 `init_rwsem_reader_pi(&sem, &bank)` 或静态构造显式选择。应在启用前核实读者同任务取得与释放。未选择实例在开臂保持 NULL 侧表，公开 try-read 也可用作匿名持有。本批在默认静态实例复核了两种合法转移。第一种在普通 `down_read_trylock` 成功后解除获取线程的 lockdep 标记，待其退出，由另一任务 `up_read_non_owner`。第二种用普通 `down_read`，待获取者退出，由另一任务恢复对应 lockdep 标记并调用普通 `up_read`；此时还有另一名读者在临界区，只有它也释放后才能成功取得写锁。两种转移在所有 18 次启动均通过。

**实际系统调用。** 候选迁移了内核中的 `uts_sem` 声明。QEMU 的一次性 PID 1 读取原主机名，调用 sethostname 改名并用 uname 读回，再恢复原值。18 次均成功。这一项验证该真实调用路径与迁移兼容；有竞争的优先级测量来自独立的 rwsem 夹具。夹具只在收到启动参数时运行，并在正常退出前核对 PID 1 的 CPU 亲和性已恢复。这里没有实际飞腾板或 openKylin 镜像的运行样本，也没有测延迟、吞吐或无饥饿上界。

### 复核原始证据

在仓库根目录运行。正式包包含每次原始串口、命令、逐启动核验值、逐相位表、配置、实编源码指纹和实际应用的补丁。先导包保留修正静态初始化之前的完整 GCC 构建失败报告。最终自动读者补丁 SHA-256 为 `738db1986387034cf4c35fb0a6984c3c6ada225804a1f57fd551bbd5d9b120c6`。

```bash
e=evidence/proj63/2026-12-06-auto-reader-pi
(cd "$e" && sha256sum -c SHA256SUMS)
out=$(mktemp -d)
tar -xzf "$e/measurement.tar.gz" -C "$out"
python3 tests/proj63/auto-reader-vm/measurement.py --replay --out "$out/formal" --expect-arms native off on --expect-blocks 6
python3 tests/proj63/auto-reader-vm/test_judge.py "$out/formal/01-on.serial.txt"
```

### 新建实验和目标机复用

```bash
stage=$HOME/proj63-vm-stage1
lab=$(mktemp -d "$stage/auto-reader-fresh.XXXXXX")
bash tests/proj63/auto-reader-vm/build.sh "$stage/cache/linux-6.18.tar.xz" "$lab" native off on
python3 tests/proj63/auto-reader-vm/measurement.py --lab "$lab" --qemu-lab "$stage" --out "$lab/formal" --blocks 6 --expect-arms native off on --expect-blocks 6
```

单独准备源码用 `prepare-source.sh ARCHIVE NEW_DESTINATION native|patched`。目标内核需显式启用 `CONFIG_PROJ63_AUTO_READER_VM_TEST`、SMP、PREEMPT、PROVE_LOCKING、DEBUG_ATOMIC_SLEEP、DEBUG_RWSEMS、DETECT_HUNG_TASK_BLOCKER，CPU 0–3 在线。测试专用启动参数为 `proj63.auto_readers=1`。用 `judge.py native|off|on SERIAL --release EXPECTED_RELEASE` 可离线核查目标完整内核串口。真实设备保留自己的 init；文中主机名操作只在本实验提供的 QEMU initramfs 进行。
