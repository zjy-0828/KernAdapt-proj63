# 真正发生 RT 捐赠后，等待校验服务的持锁者

本批研究 completion 等待依赖，实验扩展默认关闭。实现与自动审查的分工见[团队说明](../../../docs/AI辅助开发说明.md#ai-辅助开发)。

**结论。** 对限定在一个 CPU 的普通异步校验线程，一次性优先派发能消除原版 LockCoop 产生的大部分排队等待。在这个负载上，它未通过相对原生 Linux PI 的延迟、CPU 与公平性联合验收。不要作为产品默认或真实设备性能结论。

## 两个假设

1. 持锁者被提升并不保证它正在运行。Linux rtmutex.c 按可继承锁传播依赖；completion.c 的完成等待没有可传播的锁持有者。类似 Linux 6.18 drivers/spi/spi.c 中 spi_sync 持 bus_lock_mutex、排队分支等完成通知。若软件服务者已可运行但仍在 EXT 队列，LockCoop 可以决定服务者何时运行。当前实现验证这个条件。同步直通、硬件 IRQ 和已经运行的服务者均有不同语义。
2. 若受捐持锁者可运行但指令进展受同物理核的 SMT 兄弟线程影响，且允许其他任务使用独立空闲核，则重新放置 EXT 干扰线程可能改善性能。验证需要物理兄弟拓扑、服务者 on-CPU 时间及干扰线程进展；本轮未实施。单纯再给 RT 持锁者加 SCX 时间片没有相应调度入口。客体关闭 CONFIG_RT_GROUP_SCHED；没有把本负载解释为 RT 带宽节流，也没有尝试绕过带宽控制。

现有阶段三已观察 EXT/120→RT/19→EXT/120。队列代理使用原生 PTHREAD_PRIO_INHERIT 及内核 PI-futex，L 持有一把锁，H 用 FIFO/80 请求。每轮核对锁字的实际 owner TID、等待位、H 睡眠、L 有效优先级、16 KiB 页校验、H 实际获取和 L 解锁后恢复。线程 priority 字段（/proc/self/task/TID/stat）在此显示 20→−81→20。工作线程和两个正常背景线程共享同一个 CPU。相同的输入在所有臂执行，零个普通内核 mutex 探针捐赠不影响这条 futex 证据。

## 实现及结果

abe3203 在 lockcoop_enqueue 接入默认关闭的 LOCKCOOP_PI_HELPER。可信服务用 helper TID、owner TID、cookie 和时限登记一张票，调度器验证持有者当前有 PI 捐赠、辅助线程单核亲和等条件。有效票只消费一次，给予 500 µs 请求时间片并优先派发；内核保留实际抢占权。没有修改 PI 算法。接口依赖应用知道真正的唯一生产者，不自动推断任意 completion 的服务者。

Linux 6.18、x86-64 KVM、4 vCPU。B 为原生 PI，C 为原作 c69ae749 调度器（仅 WSL kfunc 名称适配）和原生 PI，D/E 为同一程序关闭/开启新策略。各臂六次交错冷启动，128 次真实捐赠/靴、8 次普通优先级负例/靴。表为各臂逐靴指标的中位；跨臂验收使用同区组比值。

| 方案 | H 等待中位 ms | H 等待 P99 ms | 服务者唤醒至执行中位 ms | 进程组 CPU ms/请求 |
|---|---:|---:|---:|---:|
| B | 0.223 | 3.677 | 0.054 | 0.902 |
| C | 20.783 | 21.320 | 20.373 | 22.089 |
| D | 20.459 | 21.217 | 19.764 | 22.870 |
| E | 0.453 | 0.947 | 0.090 | 2.312 |

24/24 正式启动、3072 次捐赠和恢复，E 768/768 正例窗口各一次派发，B/C/D 均为零。E 相对原生 B 的配对 P99 比值中位 0.240，五组改善超过5%，第四组反升57.7%；H 等待中位为 2.06 倍，进程组 CPU/请求 2.45 倍。相对 C/D，E 的 P99 均六组改善，但较慢背景线程的单位时间工作量中位比分别为 0.802/0.850。没有一个基线通过全部门槛。进程组 CPU 包含两个持续运行的背景线程及夹具采样；整机忙 tick 另列于 boots.csv，其窗口覆盖整个夹具，包括负例。

独立审查逐靴核对散列和校验序列。辅助计数器是全局值，本夹具串行、同一时间只有一张票，不能证明并发多请求 cookie 归因。背景最长空档从启动累计，包含普通优先级负例阶段；B、E 分别约 3.38、21.81 ms，不能解读为纯受捐阶段的最大空档。两个背景线程的工作速率则按受捐阶段单独计算。另起 E 客体真实投递8张无捐赠票和128张已过期捐赠票，136次均无实际派发，见相邻 2026-12-09-completion-negative 目录。源码中的优先级读取为瞬时快照，不能承诺捐赠在消耗票据后持续存在。

## 复算与复跑

从根目录执行 `bash tests/proj63/pi-completion/replay.sh`，重算所有正式串口的逐靴指标及决策。boots.tar.gz 含全部初筛、正式串口、计划和 QEMU 命令。原始调度器加载失败及成功记录均在 build/。源文件与函数差异可用 `git show abe3203` 和 `git show 3b98647` 查阅。新的本地 KVM 环境可使用发行版 qemu-system-x86_64，需能打开 /dev/kvm，至少四个可用宿主 CPU。

```bash
repo=$PWD
e=$repo/evidence/proj63/2026-12-09-completion
t=$(mktemp -d)
tar -xf "$e/executables.tar.xz" -C "$t"
tar -xf "$repo/evidence/proj63/2026-12-08-applications/frozen-inputs.tar.xz" -C "$t" kernels/slow-pi db/build-native/usr/gen_init_cpio
gzip -dc "$repo/evidence/proj63/2026-12-07-phase4-sql/root.cpio.gz" > "$t/base"
python3 tests/proj63/pi-completion/boot.py --lab "${QEMU_LAB:-$t}" --kernel "$t/kernels/slow-pi" --base "$t/base" --generator "$t/db/build-native/usr/gen_init_cpio" --fixture "$t/fixture" --candidate "$t/candidate" --senior "$t/senior" --out "$t/formal" --groups BCDE EDCB CDEB BEDC DEBC CBED
python3 tests/proj63/pi-completion/analyze.py "$t/formal" "$t/metrics"
```

回退新调度行为可直接取消 LOCKCOOP_PI_HELPER。独立分支起点 4fb3eb2；历史冻结标签和其他分支未修改。
