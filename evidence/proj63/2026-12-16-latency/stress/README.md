# 长临界区和双干扰

[480 万次](primary.md) · [160 万次](lower.md) · [链式和混合](other.md) · [显式服务](service.md) · [P50、P95、P99、全体最大值和配对表](all.md) · 逐次时戳 `results/dec16/stress12-stats/timestamps.csv.gz` · 各次启动的串口日志与原件 `results/dec16/stress12/`

实验记录　[长临界区对照图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/primary.png) · [各配置的分位数](levels.csv) · [完整配对统计](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/paired.csv)

KVM 客体使用 6 个 vCPU，空闲策略为 `idle=poll`。N 为 Linux 6.18 原生锁，P 为启用优先级继承的 `1ffef4f`，F 为 [24 片实现](../../../../kernel/patches/latency16/series)，L 在同一核心上另启用绑定 CPU2 的 FIFO50 服务。非 RT 原生 rwlock_t 仍然禁抢占。项目显式线程态锁只用于允许睡眠的调用点。持锁者分别完成 160 万和 480 万次递推，干扰者各自执行 1,200 万次。

预检共启动 8 次，同一镜像的 136 对 P50 测量中有 133 个通过 5% 条件。3 个例外为 N 的长档 rwsem 混合竞争 95.03%、短档 rwlock 单侧 M0 6.40%，P 的短档 rwsem 写等写 7.01%。正式实验分为 12 个区组，共启动 48 次。每次启动覆盖 17 个场景、2 档负载，每档每个场景计时 1,024 次，全部 1,671,168 条计时进入统计。1,632 个单元均通过结构检查，1,583 个通过分辨率要求。短档 27/102、长档 75/102 个对照通过全部计时门槛。[计时检查记录](timing.csv)列出未通过的对照。所有结果均为这 12 个区组的描述统计。

## 480 万次的观察

除特别注明外，比较默认配置 F 和原生锁 N。等待时间从高优先级任务 H 请求锁时算起，到 H 获锁为止。降幅取 12 个区组内配对降幅的中位数。

- mutex 经典翻转中，中优先级任务与低优先级持锁者争用 CPU。多等待者场景没有中优先级干扰，X 先于 H 请求锁，N 中 X 先获锁，F 中 H 先获锁。两种场景下 H 的等待 P99 分别降低 70.68% 和 49.54%，各有 12 个区组改善。经典翻转时，中优先级任务完工时间的 P50 增加 41.17%，全部角色最后一次记录的 P50 增加 0.81%。多等待者场景中，X 完成全部工作，等待 P50 增加 0.09%，P99 增加 0.65%。
- rwsem 写等写和双读者的 P99 配对变化接近零，均受 10-N 的读钟峰值影响。写等写加干扰的 P99 相对 N 降低 71.49%，双读者加双干扰降低 43.72%，启用 L 后双干扰场景相对 N 降低 71.15%。在双干扰场景中，L 相对 F 的等待 P50 缩短 49.70%，所有角色完工仅缩短 0.11%。混合竞争里，使用原生锁时，H 与早到读者 X 的获锁顺序会变化，H 等待能相差一个工作段。该场景中 F 的等待 P50 比 N 增加 96.24%，未通过预检。
- 线程态 rwlock 写等写 P99 增加 1.86%，双读者降低 2.56%，有双干扰时增加 95.71%。开启 L 后，双干扰 P99 比 F 降低 44.13%，比原生仍高 9.33%，仅 1 个区组低于 N。F 的 12,288 条工作窗口无一次重叠，L 有 12,109 条重叠。只有第二名读者受干扰时，F 的两段工作仅 1,614 条重叠，P99 比 N 高 96.41%。L 增至 12,166 条重叠，但 P99 比 N 高 62.18%。仅第一名读者受干扰时，F 和 L 均为 12,288 条重叠。重叠表示时段相交，不能证明 CPU 同时执行。这组不对称结果促成对调度切出和 guard 访问次序的检查。

![协助服务与干扰者的位置](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/service.png)

## 电源和时钟异常

[Windows 系统事件](power-through.json) 覆盖全部 48 次启动。北京时间 10:59:22 断开交流供电，11:40:51 恢复。10-N、11-N 分别跨越这两个时刻。10-L、11-F、11-L、11-P 全程介于两次事件之间。以各自相同配置和负载下前九个区组的 P50 中位数为参考，先计算每场景变化，再取 17 个值的中位数，这四次启动的长档等待时间分别增加 37.99%、36.80%、37.55%、36.80%。此处仅描述按宿主机系统时间划分的时间关联。客体单调时钟和宿主机系统时间不能逐样本精确对齐。全部样本均纳入统计。

- 10-N 最后一次 CPU3 连续读钟最大间隔 49,569 ns，APIC 本地定时计数未变。本次启动中多个场景有样本未达到 100 倍条件。
- 11-P 多等待者场景中，序号 632 的请求等待了 79,312,472 ns，持锁者工作窗口 75,570,600 ns，工作结束到 H 真正获取仅 1,594 ns。统计保留该极值。工作窗口内也可能有抢占或 vCPU 停顿。
- [读钟与原始统计复核](host-verification.txt)、[报告与全量数据复核](report-verification.txt)、[各次启动的电源时间段](ac_boots.csv)、[分场景观测](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/ac_stages.csv)、[角色完工代价](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/role-pairs.csv)、[末次工作与交接](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/role-levels.csv)、[全量复算](review.txt)、[原件摘要](raw.sha256)。复核运行 `taskset -c 30 python3 -B tests/proj63/latency16/stress_recheck.py`，重新读取全部 56 次启动的二进制数据和串口记录，核对 136 组分位数与最大值、204 项计时判定和 816 项配对统计，并逐一验证[报告表格](all.md)中的 204 个数据单元格。

[实验记录：终端中的原生对照](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/terminal.png)

![一次真实请求的计算](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/stress/sample.png)
