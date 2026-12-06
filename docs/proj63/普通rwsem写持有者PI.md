# 普通 rwsem 写持有者的优先级继承与恢复

在 Linux v6.18 非 PREEMPT_RT 的 x86_64 客体内，普通 `down_read()` 与 `down_write()` 在等待已取得写锁的低优先级线程时，都能通过 `CONFIG_PROJ63_RWSEM_PI=y` 触发优先级继承。关闭该选项后，两种等待都保持普通 rwsem 的原生行为。本次正式交替冷启动 20 对，两组各通过 20/20 次启动和 120/120 个场景，共记录 3,160 条线程事件。[逐案结果](../../evidence/proj63/2026-12-06-rwsem-pi/summary.csv) · [逐轮串口及事件](../../evidence/proj63/2026-12-06-rwsem-pi/measurement.tar.gz)

| 每次启动的场景 | 宏关，20 次 | 宏开，20 次 |
| --- | --- | --- |
| 写持有者 L，H 调用 `down_read()` | H 已阻塞时 L 的有效值为 79，释放后为 79 | H 已阻塞时 L 为 19，释放后恢复 79，H 进入读区 |
| 写持有者 L，H 调用 `down_write()` | L 为 79，释放后为 79 | L 为 19，释放后恢复 79，H 独占进入写区 |
| 两个等待者先后入队、依次取消 | L 全程为 79，两次加锁调用均返回 `-EINTR` | 在 L 仍占有写锁期间，L 的有效值依次为 39、19、39、79，两次加锁均返回 `-EINTR` |
| 两名读持有者，写线程 W 阻塞 | 两名读者分别保持 79、59，最后一名读者离开后 W 进入 | 观察到相同结果。当前实现没有给活跃读持有者捐赠优先级 |
| 写持有者 L 降级为读锁 | L 保持 79，H 与 L 可共享读区，W 等到两者退出 | L 先升到 19，在 `downgrade_write()` 返回时回到 79，共享和排他行为正确 |
| 跨线程归还读锁 | R1 调用 `down_read_non_owner()` 退出，R2 代为释放，W 随后完成 | 观察到相同结果，获取与归还读锁的线程 ID 不同 |

表中数字为 `task_struct::prio`，数值越小优先级越高。所有场景同时核对 `normal_prio`、线程 ID 与测试 CPU。夹具只在创建线程时设定一次 FIFO 基础优先级，随后通过公开的 rwsem API 加锁。写线程只有在加锁返回后才登记进入，两个读者的计数在同一稳定采样点确实为 2。协调线程在 CPU0 上等待 CPU1 上的等待者实际睡眠，在持锁者门闩关闭时采样。三个重要数据入口是 `fixture.c` 的 `blocked()`、`sample_writer()`、`worker()`。[夹具](../../tests/proj63/rwsem-vm/fixture.c) · [逐事件校验器](../../tests/proj63/rwsem-vm/measurement.py)

## 实现与边界

内核补丁在普通 `struct rw_semaphore` 上选用 Linux v6.18 原有的 `rwbase_rt` 和 `rtmutex` 队列。选项默认关闭，与普通 mutex 实验开关独立。启用后，读者计数继续支持并发读，写临界区仍由单一线程独占。内核已有的 PI 队列处理捐赠、重选与恢复。本轮新增了非 RT 下的后端选择、写持有者诊断、争用查询与验证。新选项改变全局普通 rwsem 的读者准入、公平性与快路径，开启前后的生产负载开销尚待实测。[内核补丁](../../patches/proj63/ordinary-rwsem-pi.patch)

准备进入写区的线程可能已获得内部 rtmutex，但仍在等待一组读者退出。启用诊断时，补丁单独记录真正到达写区的任务，读者持有期间没有单一写持有者可报告。争用查询观察等待树和正在排空的读者。与原生 v6.18 一致，只有不可中断的等待记录 hung-task blocker 的锁地址和方向，可中断等待通过休眠状态、真实竞争、返回值与优先级变化验证。双臂均启用 PROVE_LOCKING、DEBUG_RWSEMS、DEBUG_RT_MUTEXES 与 DETECT_HUNG_TASK_BLOCKER。[配置与镜像清单](../../evidence/proj63/2026-12-06-rwsem-pi/run.json)

当前能力限于向真正持有写锁的线程传递。等待读者退出的高优先级写线程没有对活跃读者群继承。两名读者的原始优先级和实际重叠占用已作为边界对照保存。此次使用 TCG 测功能语义，采样与串口输出会改变时序。该批次不提供吞吐、时延提升或赛区性能结论。

## 复跑

在 WSL 的项目根目录使用现有只读镜像，输出参数必须指向新的目录。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB="$BASE/team.rwsem-pi.eLSx4n/final"
OUT=$(mktemp -d "$BASE/rwsem-recheck.XXXXXX")
python3 -B tests/proj63/rwsem-vm/measurement.py --lab "$LAB" --out "$OUT/measurement" --pairs 20
```

全新实验目录可复用固定发行包、静态 BusyBox 和现有的本地 QEMU 安装。脚本校验源码归档 SHA-256，编译两份客体。两组使用同一源树、启动参数、两颗虚拟 CPU 和字节一致的 initramfs，两份 .config 仅一行不同。偶数对交换启动次序。每次启动保留命令、退出码、超时状态、原始串口及哈希。兼容性脚本另编译无调试、仅挂起诊断、仅读写锁调试、两个 PI 宏同启、上游 PREEMPT_RT 五组内核锁对象。五组均通过，编译结果只用于验证条件编译和链接入口所需的对象。[构建脚本](../../tests/proj63/rwsem-vm/build.sh) · [兼容性脚本](../../tests/proj63/rwsem-vm/compat.sh) · [兼容性记录](../../evidence/proj63/2026-12-06-rwsem-pi/compat.txt)

```bash
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB=$(mktemp -d "$BASE/team.rwsem-pi.XXXXXX")
ln -s "$BASE/qemu" "$LAB/qemu"
JOBS=14 bash tests/proj63/rwsem-vm/build.sh "$BASE/cache/linux-6.18.tar.xz" "$LAB"
python3 -B tests/proj63/rwsem-vm/measurement.py --lab "$LAB" --out "$LAB/measurement" --pairs 20
bash tests/proj63/rwsem-vm/compat.sh "$BASE/cache/linux-6.18.tar.xz" "$LAB/compat"
```

只复核归档内容可运行以下命令。校验器会从串口重建事件表，九个反例会在独立临时副本中修改关键字段并更新日志哈希，验证判定依赖事件语义。首次构建因夹具枚举与内核宏重名而失败。早期预跑在可中断等待上套用了不可中断等待的诊断条件，此后已按源码修正。对应日志和最终编译记录均已封存。[证据索引与校验和](../../evidence/proj63/2026-12-06-rwsem-pi/SHA256SUMS) · [反例结果](../../evidence/proj63/2026-12-06-rwsem-pi/negative-tests.txt)

```bash
E=evidence/proj63/2026-12-06-rwsem-pi
(cd "$E" && sha256sum -c SHA256SUMS)
OUT=$(mktemp -d)
tar xzf "$E/measurement.tar.gz" -C "$OUT"
tar xzf "$E/pilot.tar.gz" -C "$OUT"
python3 -B tests/proj63/rwsem-vm/measurement.py --replay --out "$OUT/measurement"
python3 -B tests/proj63/rwsem-vm/test_measurement.py "$OUT/pilot"
```

本阶段为本地研究原型。Astra Ultra 完成新补丁、夹具、运行器与实验，Astra 独立审查，复验由项目负责人在独立输出目录另行记录。Linux v6.18 的 rwbase 与 rtmutex 实现及其许可证保留原有归属。项目已有的 LockCoop 和学长实验数据以此前提交为准，此处数字都来自本轮 WSL 客体。
