# ARM64 四核的写锁优化功能复验

候选补丁 `writer-gate.patch` 的实际 SHA-256 为 `a063157812674eeaf31dd0257e6413089c11cc1a018aee9c58927ac1feee86a3`。在 Linux 6.18、AArch64 GCC 11.4.0、QEMU 6.2.0 TCG、Cortex-A72 四核上，R3 新内核 3 次冷启动、旧后端同夹具 1 次冷启动均通过。两组均启用 PREEMPT、PROVE_LOCKING、DEBUG_RWSEMS、DEBUG_ATOMIC_SLEEP、DETECT_HUNG_TASK_BLOCKER 和四个 proj63 PI 开关。每次另执行既有普通 mutex / rwsem / 线程态 rwlock 四线程兼容测试及用户态 PID 1 正常关机。

| R3 三次冷启动合计 | 实测结果 |
| --- | ---: |
| 两名读者同时持有，第一名释放后写者继续等待，末读者释放后写者获得 | 72 轮 |
| 每轮九个有序快照 | 648 条 |
| 强制交接路径中的线程态读 / 写完成 | 216 / 144 次 |
| 独立压力路径，双写者发布 / 双读者校验 | 4,608 / 18,432 次 |
| rtmutex 已入队者的四个指定快照 / 轮 | 288 条，其中 72 条在 CPU 上，216 条已睡眠 |
| 锁诊断、超时、错误读值、收尾失败 | 最终三次均为 0 |

**最后读者与 owner 切换。** 两名持有读锁的 kthread 分别绑定 CPU 1、2。CPU 3 上的 W0 关闭读者入口，拿到后端 rtmutex 后实际睡眠等待已有读者退出。控制线程核对后端计数从 2 变为 1，写者两次均确认为 `TASK_UNINTERRUPTIBLE` 且不在 CPU / 运行队列上。迟到读者已经进入该 rtmutex 的 waiter tree。放行最后一名读者后 W0 获取写锁，记录 rtmutex owner 与 rwsem 写 owner 均为 W0。W1 加入后，树包含 W1 和迟到读者，且 W1 为树首。W0 解锁，获取者变为 W1，写 owner 随之变更。W1 解锁后迟到读者读到两个写者已发布的版本，最后 reader bias 回到初值、owner 清空。9 条快照均在受控停点采集，所有工人退出后打印。队列成员在 rtmutex 的 wait_lock 内读取；调度状态由 `task_call_func` 在另一个受保护采样点读取。持锁者在两次采样之间均保持持锁。

**跨 CPU 发布。** 与上述步进夹具分开，另起两名写者、两名读者，各自绑定到不同 vCPU，分别执行 768、3,072 次锁操作。写者在同一锁内递增版本，短暂延时后写入补码与校验值；读者在读锁内逐次核对三个字段及版本单调性。没有逐轮 completion、额外的载荷原子操作或显式内存屏障。每次启动两名读者均实际看到多个中间版本，最后全局版本为 1,536。该压力覆盖所跑执行序列；模拟器、调试内核和有限执行无法证明所有弱内存交错。

**首次失败和观测方法的修正。** 初版要求所有已入队者必须先 schedule out 才允许持锁者释放。R3 第 5/5/5/10 轮和旧后端第 6 轮分别出现夹具超时。最后两份带诊断的先导显示 W0 已进入写区但尚未收到释放许可，W1 的 blocker 确实指向这个 rwsem。Linux SMP rtmutex 允许其最高优先级等待者在正在运行的 owner 上自旋。最终夹具保留四秒约束，改为直接查看候选等待者是否已经入树，另记其 on_cpu、on_rq、state 和 blocker。每个最终客体的 24 个 `next_writer` 记录均观察到入树的 W1 仍在 CPU 上。旧版与 R3 都通过同一个修正后的夹具。负先导中没有保存等待者的指令指针，不声称每次失败都已直接定位到自旋循环哪条指令。最早的 R2 准备遇到补丁指纹更新时立即终止，也一并保存。

**覆盖边界。** 实验确定性覆盖了真正睡眠的写者等待最后读者、后来者受阻、前后两位写者的 owner 切换及随后实际读值。它没有插桩强制“末读者已经减到零、尚未取 wait_lock、owner 已切换”这一短交错。该分支由保护条件的代码审查支持，压力测试给出间接覆盖，实际命中次数未知。R3 改动文件的实编哈希、内核镜像、initramfs 和最终配置哈希见归档。此功能夹具没有改动性能夹具，也不产生性能结论。

### 独立回放

```bash
e=evidence/proj63/2026-12-06-arm64-writer-gate
(cd "$e" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
tar -xzf "$e/measurement.tar.gz" -C "$tmp"
python3 tests/proj63/arm64-writer-gate/judge.py "$tmp"/candidate/*.serial.txt "$tmp"/baseline/*.serial.txt
```

### 从既有 ARM64 基线在新目录重建

`P63_REFERENCE` 需要是通过 `tests/proj63/arm64-compat/run.sh` 从固定 v6.18 归档创建的实验目录；`P63_TOOLCHAIN` 包含已解包的交叉编译器和 QEMU。`prepare` 复制基线源码、复核关键文件及 initramfs 的指纹，在新目录应用候选补丁并构建。以下为本机实际工具路径。旧后端对照仅在 `prepare` 时另设 `P63_REFERENCE_ONLY=1`。

```bash
export P63_STAGE=$HOME/proj63-vm-stage1
export P63_REFERENCE=$P63_STAGE/recheck-compat-fair-perf.MUdIeh/arm64/R3
export P63_TOOLCHAIN=$P63_STAGE/recheck-compat-fair-perf.MUdIeh/arm64/toolchain
lab=$P63_STAGE/arm64-writer-gate-repeat-$(date +%s)
f=tests/proj63/arm64-writer-gate/run.sh
bash "$f" prepare "$lab" && bash "$f" build "$lab"
for boot in final01 final02 final03; do bash "$f" boot "$lab" "$boot" || exit 1; done
```

`measurement.tar.gz` 包含全部最终串口、运行命令、退出状态、两组镜像与实编源码的校验文件。`preflight.tar.gz` 包含未通过的串口、对应原夹具和构建诊断。
