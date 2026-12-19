# #15 共享 rwbase 对照

2026-12-20 05:38:11（UTC+8）开始，Codex 辅助准备。诊断专用。初稿仅完成 17 份已锁定源码的五组补丁应用、反向恢复和重放，核对插桩摘要及内存中的串口与配置正反例。没有进行构建或启动。现有 F 的 20/21 靴（含一次 SIGTERM）属于另一套输入，未计入下表。

## 五组输入

依据 `tests/proj63/route-stage4/build.sh` 的顺序截取前缀，核对 `tests/proj63/auto-reader-compat/r3-writer-context.patch` 的真实改动。源码基线为 Linux 6.18，archive SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。补丁路径、原文和各阶段摘要见 [sparse.json](sparse.json)。所有组另加相同夹具和有限的分支探针。未改共享内核树或候选补丁。

| 名称 | 原有补丁及宏 | 实际可达路径 |
|---|---|---|
| base | ordinary-rwsem-pi、thread-rwlock-pi，启用 RWSEM_PI、RWLOCK_PI | 类型封装调用普通 rwsem，空门走原有计数与 wait_lock，无私有空门 cmpxchg |
| gate | base 再加 rwlock-opt/writer-gate | 线程态入口传 private_fast 和 private_gate。空门 cmpxchg，末读者重新检查零值 |
| progress | gate 再加 rwsem-reader-pi、rwsem-reader-fast、r3-writer-context、rwsem-writer-progress，启用 RWSEM_READER_PI | 桥接片撤掉 gate 旧的两处分支，后由 progress 宏统一接管。普通选中实例另测 FIFO、登记槽与守卫撤销 |
| observe | progress 再加 thread-rwlock-observe，启用 THREAD_RWLOCK_OBSERVE | 仅将四个线程态入口经独立源文件导出。核对四个函数符号及同一组行为，未提供 LockCoop 动作验证 |
| rt | 原版 Linux 6.18 开 PREEMPT_RT，全部项目宏关 | 普通 rwsem 兼容对照，不外推项目 RT 支持。DEBUG_RWSEMS 由 Linux Kconfig 排除 |

组间增量无法把 progress 的变化全部归因于单片补丁。reader、fast 和 r3 是该组必要输入。所有组从 debug.config 整理项目开关，核对 PREEMPT、PREEMPT_COUNT、PROVE_LOCKING、LOCKDEP、DEBUG_LOCK_ALLOC、DEBUG_RT_MUTEXES、DEBUG_ATOMIC_SLEEP、IKCONFIG，关闭 LOCK_STAT，避免 LOCK_CONTENDED 在调用待测试的阻塞路径前直接 try 成功。运行前对照内嵌配置、镜像和 System.map。

## 每靴 1,000 轮

原型参照 `tests/proj63/rwlock-opt-recheck/late_reader.c`、`tests/proj63/stage3/cancel.c` 和 `tests/proj63/rwsem-progress-check/fixture.c`。每轮都执行以下各项，重用固定在 1、2、3 号 vCPU 的三个真实 kthread。控制者固定在 vCPU 0。首写者 FIFO40，其他工作线程保留原优先级。各次协调最长 5 秒，失败即 panic 并保留串口。每 100 轮记录一次累计值，非逐次跟踪数据。

1. 正常交接时，在门的 wait_lock 下确认写者持有门、只余一份物理读引用、已离开 CPU、无其他 PI 等待。读者放行后，确认计数归零且恰好选择此前确认的写者。
2. 强制换代时，仅在最后一次减计数后、取 wait_lock 前有界忙等。控制者显式唤醒首写者使其完成释放。另一任务在已清空的同一实例上获得写锁并保持运行，再让迟到的旧读者检查。复核 WRITER_BIAS、当前持有者和可见数据。gate、progress、observe 必须每轮实际命中空门快速分支且旧读者不选择新写者。
3. base 和 rt 的上游路径无重新检查逻辑。按原文预计每轮都会选中已在运行的下一位写者，单记 stale_target。其状态必须为 TASK_RUNNING，并保持忙等直至读者退出。记录的是选中的目标，不能作为实际从睡眠唤起的次数。若验收要求所有配置都从未选择下一任写者，这两组不能判为通过。两组都没有相同的快分支。
4. 线程态类型不提供降级或可杀等待。另用独立普通 rwsem，让读者真正排入当前写者的等待树，再降级，核对两份共享引用、数据及退出后的计数。progress 和 observe 还须观测唯一 FIFO 读者、真实预留发布、两个登记槽和守卫所有权。
5. 普通实例使用匿名 try-read 持读，确认写者确实在等待物理读计数，再送 SIGKILL。必须返回 -EINTR、无进入、原读引用仍然存在。progress、observe 额外让写者等待登记守卫，检查真实阻塞边、持有者获捐与撤销。最后分别查门、守卫、等候树、链表、信号和有效优先级，执行一次下写 try 成功与释放。

## 调度和离线复核

从仓库根目录执行。这样也适用于把本目录复制到仓库中的情形。若在其他目录启动，可设 KA15_REPO。前两条仅处理小文件，不触发内核或虚拟机。

```bash
S=$HOME/ka-stage3-1220
cd "$S/repo"
T=$S/team3/backend
python3 -IB "$T/selfcheck.py" -v
python3 -IB "$T/overlay.py" "$HOME/proj63-integration-1216/linux-6.18-17" | cmp - "$T/sparse.json"
```

仅由已持有 host-heavy.lock 的主调度者调用 --run，继承文件描述符 9。不要在正在运行或已冻结的目录中修改夹具。每个批次名限 36 个 ASCII 字符，使用独立目录。--arm 可以重复指定。默认使用本机归档、busy.cpio 和 16 个编译任务，可分别用 --archive、--initrd 和 --jobs 指定。

```bash
B=$T/b01
python3 -IB "$T/backend.py" "$B" --run --arm gate --through 1
python3 -IB "$T/backend.py" "$B" --run --through 1
python3 -IB "$T/backend.py" "$B" --run > "$B/run.json"
python3 -IB "$T/backend.py" "$B" | cmp - "$B/run.json"
```

每组首次调用独立解包和构建，从新树核验 17 个输入，前缀补丁在隔离副本上精确回退后再安装。--through 是每组应有的累计启动数。已存在的启动只读复核。若有失败，保留未完成目录、build.jsonl、build.log、identity、QMP 和串口，不覆盖失败样本。改动输入后另开批次。每组必须获得 20 个不同启动，检查 KVM 与线程绑核、镜像、启动标识、时钟区间、告警和全部十条累计记录。complete_matrix 只表示五组记录完整，不能替代上述分支覆盖限制和人工审查。

