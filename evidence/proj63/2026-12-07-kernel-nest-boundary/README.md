# Phase 3 · 普通内核 mutex 的 PI 与 LockNest 放置边界

在同一真实内核 mutex 的 8 轮原 FIFO 反转夹具中，独立观察高优先级 H、实际持锁者 L 和公开 mutex 地址。保持已有 Linux 和 LockCoop 策略。专用诊断 ELF 在上一套位置探针前额外记录受控演员进入 LockCoop select_cpu 的事实。内核 tracefs 的 sched_switch 给出任务真正运行的 CPU 和有效优先级。原夹具直接读取 task_struct.sched_class，原 PI 适配器提供同一地址的 WAIT、DONATE、RESTORE 和实际 GOT。每靴另跑用户锁的 8 次命中／回退正对照。计量轨迹与正式性能测试分开。

| 固定组（各 native/PI/PI/native） | 完整批次结果 | 失败证据 |
|---|---:|---|
| 初版 matrix | 3/4 | 1-native 第 3 轮的 H 调度行被 hrtimer 内核日志插入分割，无法按严格格式采认。 |
| 加 trace 帧及 SHA 的 framed | 3/4 | 3-pi 第 7 轮有一行公开 WAIT 被 loader 的 stderr 退出提示打断；串口原样留存。 |
| trace 帧加 loader 独立 stdout/stderr 的 separate | 4/4 | 32 个内核交接和另 32 个用户锁正对照都通过。 |

最终组的 16 次宏开样本都有 H→L 同锁真实捐赠，L 数据为 EXT/120 → RT/19 → EXT/120。另 16 次宏关样本里 L 保持 EXT/120，无对应捐赠。在全部 32 次的释放闸打开至 L 进入临界区工作窗口，实际 sched_switch 指向 CPU1；之后锁交接时 H 在 CPU2 运行、实际接管同一个 mutex。所有 H/L 在线程初建、尚未绑核时均有同 TID 的 select_cpu 入口正记录，而从 H 请求至 H 取得锁没有 L/H 进入该回调。这是“本次交接未进行 Nest 放置”的直接证据。零重复加片的验收使用四态实验及 Phase1 的原审计；本实验专测放置。

边界由两个因素共同决定。6.18 的 kernel/sched/core.c select_task_rq 对 nr_cpus_allowed>1 且迁移启用的任务才调用该类的 select_task_rq；本夹具 kthread_bind 将 L 固定 CPU1、H 固定 CPU2。H 本身是 FIFO，宏开后临界段内 L 临时属于 RT；kernel/sched/rt.c 的 rt_sched_class 使用 select_task_rq_rt，kernel/sched/ext.c 的 ext_sched_class 使用 select_task_rq_scx。以上两种原因并存，本设计没有单独隔离亲和性与改类的贡献。该组没有宣称“普通 mutex 上永远不能 Nest”或“已在同一受捐线程上使用 Nest 指定 CPU”。另一个数据包的真实 userspace 路径可独立正向证明选中与命中。

两种内核复用 Phase1 retry 的 kernels.tar.gz。raw 包含全部 12 靴的串口和 boot.json。inputs 包含三版客体 initramfs 和实际诊断 ELF/BPF。kernel-select.py 与 overlay.py 仅作用于诊断构建副本，运行发布版本不附带 printk。本次附加 4 项负例覆盖错误调度类、错锁的真实捐赠、伪造实际 CPU 及在捐赠窗口虚增选择记录。

在仓库根目录重放：
```sh
e=evidence/proj63/2026-12-07-kernel-nest-boundary
t=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$t"
python3 tests/proj63/nest-placement/kernel-audit.py "$t/separate" | cmp - "$e/handoff.csv"
python3 tests/proj63/nest-placement/kernel-negative.py "$t/separate/2-pi/serial.txt" | cmp - "$e/negative.txt"
```
