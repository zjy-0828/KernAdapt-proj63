# 显式线程 rwlock 的 PI 写者门控

此补丁应用于 Linux 6.18 的普通 rwsem PI 和原始 thread-rwlock-pi 补丁之后。它仅为显式迁移类型提供三个带类型检查的入口。实例继续持有原来的 rw_semaphore，写者依然先获得其 rtmutex，读者并行和原有线程上下文约束不变。所有共享一个实例的调用方及模块必须使用同一版头文件重新编译。旧二进制已内联旧的读释放序列。

## 内核路径

旧写者即便面对零读者也要先清读者偏置，再进入 IRQ-save wait_lock 确认读者全部退出并设置独占标记。旧正常写释放也在 IRQ-save wait_lock 下进行原子加法，再释放 rtmutex。旧的实际机器码与历史串口分析保存于证据目录。

- **写获取**。先由原 rtmutex 获取或排队，保留写者 PI。在空闲的读者门上用一次 acquire CAS 将 READER_BIAS 转成 WRITER_BIAS。一个快读者若先递增计数，该 CAS 就会失败。写者继续持有相同 rtmutex，进入原先的清偏置、等待末读者、锁内确认和排队路径。成功的 acquire 与前序读者 release 或前序写者释放配对。
- **写释放**。独占时没有活跃读者，唯一的写者持有同一 rtmutex。先清调试写者身份，用 release store 将独占标记恢复为 READER_BIAS，接着执行原 rtmutex 解锁、唤醒与优先级恢复。快读者的 acquire CAS 能观察到此前写入，慢读者只有获得同一 rtmutex 后才能增加计数。
- **末读者**。可能有一个已经将计数减到 0、但尚未取得 wait_lock 的末读者。显式读释放在 wait_lock 下复查读数。只有仍为 0 时才读取 rtmutex owner 并把任务加入唤醒队列。0 表示有写者关闭了门且在等待排空。原路径及 LOCK_STAT 试获取在从 0 授予写权或撤销关闭状态时也必须持有这把 wait_lock，故在唤醒队列取得引用前，观察到的 owner 无法离开。若写者已取得写权或释放，则跳过过时的唤醒。另一个写者已经关闭门时，唤醒当前等待者也是正确的。
- **诊断及接口**。保留原 lockdep acquire/release、LOCK_CONTENDED、不可中断获取的 blocker 设置/清除、调试 write_owner 和 DEBUG_RWSEMS 检查。新导出使用与原 down_write/up_write 相同的 EXPORT_SYMBOL，可通过编译期参数类型区分普通 rwsem 与迁移 rwlock。普通 rwsem、PREEMPT_RT 以及原生 IRQ/BH 读写锁沿用原有语义。原有读偏向及有读者时写者可能延后仍然存在。

## 复现

历史性能与调试构建脚本从原树继续可用。此处的 build.sh 在全新目录复制这些脚本和固定夹具，将优化补丁接在原补丁之后。perf 只构建所需的两个宏臂，debug 使用原四核锁检查夹具。性能实验使用与旧镜像相同的 512 次无争用和 128 次受控交接负载、两 vCPU、HPET 及固定 WSL CPU 掩码。调试夹具在四核客体上运行。

```bash
base=/home/zhoujingyi/proj63-vm-stage1
archive=$base/cache/linux-6.18.tar.xz
bash tests/proj63/rwlock-opt/build.sh "$archive" /tmp/p63-opt-perf perf
bash tests/proj63/rwlock-opt/build.sh "$archive" /tmp/p63-opt-debug debug
python3 tests/proj63/rwlock-opt/measure.py --old "$base/team.perf.R2" \
  --new /tmp/p63-opt-perf --blocks 10 --out /tmp/p63-opt-timing
python3 tests/proj63/rwlock-opt/measure.py --replay --out /tmp/p63-opt-timing
```

每个区组分别冷启动旧关、旧开、新关、新开四个镜像。每条对照十个区组中各有五次先运行，先后位置每臂出现两或三次。采集器调用旧套件的串口解码器，逐条检查全八种工作量。pairs.csv 中的 old_gap 和 new_gap 分别是各版 on/off 相对变化，on_change 和 off_change 是同一宏值的跨版变化。ratio_of_ratios 为 (新开/新关)/(旧开/旧关) − 1。所有变化列按百分数报告。同一区组使用同一公式后再跨区组取中位数，并另存范围和下降区组数。
