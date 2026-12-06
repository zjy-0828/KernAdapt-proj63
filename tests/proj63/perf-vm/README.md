# Linux 6.18 锁开销与高优先级接手延迟

在固定工作量下比较四个开关。每个 block 启动五个相同源码、相同 initrd 的二核 x86-64 客体。诊断配置保留 CONFIG_DEBUG_KERNEL，关闭 lockdep、DEBUG_MUTEXES、DEBUG_RT_MUTEXES、DEBUG_RWSEMS 和 LOCK_STAT。PROJ63 以外已启用的配置项逐项相等。

| 实际调用 | 关臂 | 开臂 | 该对照中变化的编译开关 |
|---|---|---|---|
| 普通 mutex | base | mutex | PROJ63_MUTEX_PI |
| 普通 rwsem 写锁 | mutex | rwsem | PROJ63_RWSEM_PI |
| 迁移至 proj63_thread_rwlock 的线程上下文写锁 | rwsem | rwlock | PROJ63_RWLOCK_PI |
| 私有三槽 reader group | rwsem | group | PROJ63_READER_GROUP_PI |

base 关闭上述四个开关。mutex 在 base 上打开普通 mutex PI。rwsem 再打开普通 rwsem PI。rwlock 和 group 分别在 rwsem 上打开自己的单个开关。普通锁开关影响整个客体，因此测得的差值也包含它们对内核同步及调度路径的影响。

## 工作量和时钟

每次启动按相同顺序测四种锁，分别做以下两种工作量。每种先预热 8 轮。工作函数使用 32 位整数乘加循环和编译器屏障。采集所有计时时间窗后才打印串口。串口保存每轮时间和每种工作量的持锁工作累计校验和，复算时分别核对。

- **solo**。高优先级线程固定在客体 CPU 0，连续做 512 次写加锁、16 次整数乘加及解锁。获取延迟从加锁调用前测至返回。每秒轮数包括配对时钟读取、校验和与循环开销。
- **inversion**。每轮由 CPU 1 上的 FIFO 10 低优先级线程持锁并确认就绪。低优先级线程在前三种锁上持写锁，在 reader group 上占一个读者槽。CPU 0 上的 FIFO 80 写者唤醒 CPU 1 上的 FIFO 45 干扰线程，记录时间、发出许可并调用获取。持有者收到许可后执行 2048 次乘加并解锁，干扰线程执行 48000 次乘加。高优先级线程等待两者都完成后开始下一轮，共 128 轮。取得锁时的延迟含发出许可和跨 vCPU 调度。协议证明高优先级线程发出许可时低优先级线程仍持锁。部分轮次可能在实际入队之前就发生释放。采到提升的次数单独给出。wall 和每秒完成轮数包括所有线程工作及交接，因而适合观察整轮成本。
- **每轮诊断**。inversion 串口中每个元组按顺序记录获取延迟、持有者解锁前时刻、干扰线程开始与结束时刻和持有者当时的内核有效优先级。三个时刻均相对于高优先级线程发出许可前的时间。prio=19 表示观察到 FIFO 80 的有效优先级，89 对应原 FIFO 10。两个区间相交可包含干扰线程在区间内被抢占的时间。原生自旋 rwlock 持有者禁抢占，因此其同 CPU 干扰者只能在释放后运行。
- **时间单位**。启动参数固定 clocksource=hpet，每次核对启动切换记录及关机前的 sysfs 值。所有工作量使用客体全局单调时钟 ktime_get_ns，wall 与获取延迟均以 ns 计。每秒轮数等于轮数乘以 10⁹ 再除以 wall。主机启动 QEMU 至退出所用时间另存元数据。仿真 HPET 读取及单独计时调用的开销未扣除，会影响短路径上可辨别的差异。

## 配对与复算

10 个 block 共 50 次冷启动。五处理的 Williams 顺序在相邻两个 block 取正反序，每臂在每个位置出现两次，每条开关对照双方各先运行五次。相同主机 CPU 掩码限制整个 QEMU 进程，客体为两个 vCPU。WSL 和外层主机仍可调度其他进程，客体执行环境是 QEMU TCG 的软件翻译。

每次启动对每种工作量分别从串口重建最近秩 p50、p95、p99 及观测最大值，例如 128 轮的 p99 为升序第 127 轮。boots.csv 是启动级分布。pairs.csv 对同一 block 的预定开关对照逐项计算百分比变化 (on/off − 1) × 100。summary.csv 报告关、开臂启动级指标的中位数及配对变化中位数与范围。独立重复单位是 block，测量轮次共享同一客体。尾分位数、范围和最高值是该样本的描述性统计。

在本机 WSL 开发检出根目录执行。构建脚本需要静态 BusyBox 和内核构建依赖。无系统 QEMU 时，既有 tests/proj63/mutex-vm/local-qemu.sh 可将 QEMU 准备于实验目录的 qemu/。实验输出目录必须尚不存在。

```bash
base=/home/zhoujingyi/proj63-vm-stage1
lab=$base/team.perf.R2
# 新机器从全新实验目录构建五个镜像。现有报表使用上述已构建的 lab。
bash tests/proj63/perf-vm/build.sh "$base/cache/linux-6.18.tar.xz" "$lab"
python3 tests/proj63/perf-vm/measure.py --lab "$lab" --host-cpus 16,18,20,22 \
  --blocks 10 --out /tmp/proj63-perf-formal
python3 tests/proj63/perf-vm/measure.py --replay --out /tmp/proj63-perf-formal
```

重建时，两个 opt-in 补丁都追加到同一份 Kconfig.locks。构建脚本在各自的精确父版本上零模糊应用补丁，逐字节校验共享前缀后合并追加的配置段。报告适用于这组私有实验镜像、固定输入和主机 CPU 掩码。迁移 rwlock 的接口限定在可睡眠的线程上下文，reader group 的争用样本只有一位活跃读者。
