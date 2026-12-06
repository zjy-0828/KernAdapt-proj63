# 三类锁兼容性与三槽读者组公平性

对象为 Linux 6.18、QEMU TCG、4 个 x86_64 vCPU。每次运行从独立开机开始。矩阵与公平性使用同一棵内核树，普通 mutex、rwsem、线程态 rwlock、三槽读者组四份补丁全部应用。后两份补丁追加同一个 Kconfig 末尾，构建脚本显式保留两个入口，其余文件零 fuzz 应用。上游归档的 SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。

## 五种配置

| 配置 | PREEMPT_RT | mutex/rwsem/线程锁/读者组 PI | PROVE_LOCKING | 客体结果 |
| --- | --- | --- | --- | --- |
| native | 关 | 关/关/关/关 | 开 | 三项通过 |
| rt | 开 | 关/关/关/关 | 开 | mutex 与 rwsem 通过。线程态封装在 RT 下无定义 |
| lean | 关 | 开/开/开/开 | 关 | 三项通过 |
| control | 关 | 开/开/开/关 | 开 | 三项通过 |
| debug | 关 | 开/开/开/开 | 开 | 三项通过 |

每次开机启动四个绑定不同 CPU 的内核线程。各线程执行 192 轮。普通 mutex 的最终计数为 768，rwsem 以及支持的显式线程态读写锁各有两写、两读，最终写计数分别为 384。读者在临界区检查值稳定，写者核查排他，客体检查所有线程退出与内核诊断，再由宿主核对串口和关机。此矩阵覆盖四线程读写契约。每一类锁的阻塞、优先级继承以及本地 rwlock 的 IRQ/BH 合同另有原有专用夹具。

## 队列次序

三对客体交替运行，control 与 debug 的最终配置差异只有 `CONFIG_PROJ63_READER_GROUP_PI`。两组的 admission 均为支持 PI 的普通 mutex。控制线程先持有组写锁，依次放行三名写者，每次均通过实际 blocker 地址、TASK_UNINTERRUPTIBLE、CPU、基础优先级和 owner 确认该线程已在 admission 排队。每次交接前，控制线程再次采集剩余等待者和当前持有者。

| 6 次客体的共同观测 | 取得次序 | 早到 W0 被超越 |
| --- | --- | --- |
| W0/W1/W2 都是 FIFO35，每人一个请求 | 0,1,2 | 0 次 |
| 早到 W0 是 FIFO35，W1/W2 是 FIFO70、各四个请求 | 1,2,1,2,1,2,1,2,0 | 8 次 |

早到低优写者在整个高优请求序列中保持排队，在两个高优写者停止后取得锁。每个客体保留队列快照、进入顺序与各写者独立时间戳。序列长度固定为八次超越，结论只覆盖给定到达模式。系统没有为这组结果给出等待上界。

## 并发读写压力

三个 reader 先同时占满三个槽位，随后独立循环读锁。三个 writer 绑定至 CPU 1–3，和对应读者共享 CPU。控制线程在 CPU 0。正式读者均为 SCHED_FIFO 45；等优写者为 45/45/45，混合写者为 20/45/70。读写持锁及请求间隔见 `fair.c` 的 `usleep_range`。统计窗口至少 900 ms，分别记录两半窗口和停止后的排空。等待时间定义为调用组写锁至成功返回的客体单调时钟差。每次请求均在原始串口保留取得和释放返回的时间，等待分位采用 nearest-rank，不合并不同客体的独立分位。

| 正式 6 次客体 | 每次截止前取得数范围 | 所有该类请求的最长等待 | 超过 50 ms |
| --- | --- | --- | --- |
| 等优 W0/W1/W2 | 308–332（跨三人） | 3.688 ms | 0 次 |
| 混合 W0，FIFO20 | 48–94 | 118.860 ms | 11 次 |
| 混合 W1，FIFO45 | 391–440 | 4.221 ms | 0 次 |
| 混合 W2，FIFO70 | 513–563 | 2.507 ms | 0 次 |

所有正式客体中，每个读者与每个写者在两半窗口均有取得。所有请求最后释放，独占状态、共享状态、三个槽位和 admission 均完成清理，宿主 100 s 看门狗触发 0 次。50 ms 是描述性阈值。受控队列的等待包含人为放行的时间。以上短窗口结果不足以证明持续高优先级来流下的无饥饿性，也不用于估计硬件性能。

先导采用普通调度类的读者与更短写者请求间隔。在混合写者场景，三名读者均在两个半窗口中取得 0 次，停止压力后各取得 1 次。该轮正常退出并排空，原判定将它记录为未满足“每名读者在两半窗都持续取得”的负荷条件。`pilot-readers.csv` 独立列出零进展，原始失败判定、完整串口、原夹具和原判定器均保留在归档内。两套负载同时改变了读者调度策略与写者间隔，不用于单因素归因。

## 重放和重建

在仓库根目录运行。重放只需 Python 3 标准库。

```bash
root=$PWD
ev=$root/evidence/proj63/2026-12-06-compat-fair
(cd "$ev" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
tar -xzf "$ev/measurement.tar.gz" -C "$work"
python3 tests/proj63/compat-fair-vm/measurement.py --replay --out "$work/matrix"
python3 tests/proj63/compat-fair-vm/measurement.py --replay --out "$work/fair"
python3 tests/proj63/compat-fair-vm/pilot.py "$work/fair-pilot-on"
```

```bash
stage=$HOME/proj63-vm-stage1
lab=$(mktemp -d "$stage/compat-fair-rebuild.XXXXXX")
bash tests/proj63/compat-fair-vm/build.sh "$stage/cache/linux-6.18.tar.xz" "$lab" native rt lean control debug
python3 tests/proj63/compat-fair-vm/measurement.py --lab "$lab" --qemu-lab "$stage" --out "$lab/matrix" --modes native rt lean control debug
python3 tests/proj63/compat-fair-vm/measurement.py --lab "$lab" --qemu-lab "$stage" --out "$lab/fair" --fair --modes control debug --pairs 3 --timeout 100
```

`--qemu-lab` 指向包含本地解包 QEMU、固件和动态库的目录，已安装系统 QEMU 时使用系统版本。归档内保留每次启动的镜像哈希、配置、命令行、串口 SHA-256 和退出状态。原实验目录为 `~/proj63-vm-stage1/compat-fair-R3`，里面另存先导镜像和 initramfs。早期集成尝试 R1/R2 以及修正头文件前的编译日志原样保留。
