# 12 月 16 日客体候选

所有改动基于 Linux 6.18 与 1ffef4f 的锁层。仅在一次性试验客体中应用，以 AI 辅助研发。补丁使用现有 Linux 文件及其 GPL 授权。原始 P0 五片及非 RT 原生自旋接口未变。按编号对照 [测试口径](PROTOCOL.md)，开关和顺序以每个镜像的 candidate.json 为准。

* 01 在项目正常不可中断等待已经进入 PI 树后，仅对优先级确已提高、在远核就绪且尚未运行的 owner 给最多 2048 轮并检查 32 µs 截止时间的轮询机会。调度和中断可能跨过时限。原有对运行中 owner 的自旋单独保留。仅树顶 FIFO/RR 有资格，遇信号路径、换主、撤销或调度请求回到原慢路。
* 02 在读者慢路重用原有 rtmutex 对 owner 的自旋。03 在正常独占写释放时按授权读者数做 release store。04 没有授予读者时重用写门 wait_lock 及正常唤醒撤捐逻辑。05 在实际 guard 都访问后、读计数已归零时，先在 wait_lock 下尝试一次获取，避免先准备阻塞。降级和取消保留原路径。
* 06 为独立 LP2 复验，来自只读 Dot 的 .dot-lab/native-parity/lp1.patch 和 lp2-after-lp1.patch。原件 SHA-256 分别为 bde5faa3c6959a443e56e26036421eee40843ac0037cd03942cc9addf8aeeef7 与 806a35cb9ea2b8911c6f34d9cc10e2d71a9b683be3788324cafec3a96d5448b2。仅提取带保护的 rtmutex_api.c 实验路径。LOCAL_CASE=1 时 H 与持有者同核，限定为 mutex。local1 六区组中对 P 没有稳定改善，不进默认组合。
* 07 改为先发布读计数再唤醒 guard 等待者，单列在 third 实验中。收益不稳，不进默认组合。
* 08 借鉴 Dot RPF1，关门后检查两个真实 guard owner。优先处理已就绪但被抢占的第二名读者。仅交换访问顺序，实际捐赠与撤销仍来自 guard。只有一个等待者时不能同时阻塞在两棵树上。
* 09 至 11 只处理初始化时选择动态进展对象的不可中断阻塞写者。低优先级写者可预留额外的 rtmutex。2 ms 后才使后到写者经过此门并实施真实 PI。已排队者不换序。09 单用时 trylock 可能错过上批交接。10 改为阻塞排队，仍在两把锁暂时无主时出现过约 911 ms 停顿。11 记住近 4 ms 所见的更高写者优先级作为入场提示，使用 jiffies 和数值，无任务引用。旧值或竞争只影响提示，绝不写调度优先级。顺序固定为入场锁、原写门、读者 guard，释放原写门不需要入场锁。2 ms 只决定何时改道，不是等待上界。静态 sidecar、匿名实例、killable、trylock 与 LOCK_STAT 的先行 trylock 仍可绕过。多名不同等级慢写者及长时间堵塞没有通用无饥饿保证。

使用 SERIES=01,02,03,04,05,08,09,10,11 tests/proj63/latency16/build.sh C 构建组合。运行 python3 tests/proj63/latency16/candidate.py --check-only 会检查所有基准文件、零模糊应用和反向还原。诊断内核与计时镜像分离。冻结后的配置、编译命令、符号和镜像存在 results/dec16/images 下。测试用的优先级、CPU 与工作量不是锁算法参数。
