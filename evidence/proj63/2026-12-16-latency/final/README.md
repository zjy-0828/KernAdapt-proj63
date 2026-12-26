# 默认空闲策略下的原生锁与优先级继承对照

[六场景数据](primary.md) · [其他竞争与反例](other.md) · [全部场景与统计](all.md) · [可选服务](service.md) · [各次启动的检查结果](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/checked.csv) · [预检与正式计时未通过项](timing.csv)

实验记录：[长档核心场景图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/primary.png) · [各配置的分位数](levels.csv) · [完整配对统计](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/paired.csv)

实验使用 Linux 6.18 x86-64、KVM、6 个 vCPU，保留默认空闲策略。N 是原生锁，P 是启用优先级继承的 `1ffef4f`，F 在此基础上应用[冻结的 24 个补丁](../../../../kernel/patches/latency16/series)，L 使用相同核心并在对应实例启用辅助线程。显式线程态 rwlock 需要允许睡眠的调用点。原生非 RT rwlock_t 的 IRQ/BH 和禁抢占行为保持原样。各配置均将不同角色的记录放在独立的缓存行中。每名持有者执行 32 万或 160 万次同一递推，中优先级干扰每人 400 万次。每次启动后，每档负载每个竞争场景计时 1,024 次，无竞争场景计时 10,000 次。

预检共启动 8 次，416 项结构检查全部通过，198/208 对同镜像 P50 差距不超过 5%，142/416 项满足读钟间隔要求。正式实验分为 12 个区组，共启动 48 次，4,279,296 条计时，2,496 项结构检查全部通过，1,893 项达到分辨率要求。[独立重算](review.txt)与[角色级复算](role-review.txt)吻合。六个核心场景在长负载下与原生锁对照时，均有启动记录未通过计时检查，**表中这些变化只能描述本批观测**。所有区组的原始值均参与统计。

312 项对照中仅 4 项通过两道计时检查，均为长档负载。其一是 mutex 链式传递的 N→F、N→L、F→L 三项。另一项是 rwsem 双读者加双干扰的 N→F，P50 和 P99 分别降低 43.34% 和 43.52%。即使通过全部检查，结论也仅限于这 12 个区组。

## 160 万次递推下的等待与完工时间

除特别注明外，下文比较默认配置 F 与原生锁 N。H 为高优先级请求者，X 为先发出请求的竞争者。

- mutex 经典翻转中，H 的等待 P99 降低 70.02%。多等待者场景中，H 的等待 P99 降低 41.42%，从 H 请求到最后一个角色结束的 P99 却增加 14.57%。链式传递中，H 的等待 P99 增加 1.10%。
- rwsem 双读者无干扰时，H 的等待 P99 在 12 个区组中均下降，配对降幅的中位数为 17.52%，最小降幅为 1.98%。F 的 12,288 次请求中，H 有 12 次发生自愿切换。末名读者工作结束至 H 获锁的 P99 为 5.55 µs。
- 线程态 rwlock 双读者无干扰时，H 的等待 P99 仅在 6 个区组中下降，最差一组上升 16.07%。F 的 12,288 次请求中，H 有 17 次发生自愿切换。末名读者工作结束至 H 获锁的 P99 为 5.57 µs，原生为 3.22 µs。写者等待另一名写者时，等待 P50 比原生增加 0.20%。
- rwlock 混合竞争时，H 的 P99 相对原生缩短 41.71%。早到读者 X 的 P99 增加 1.98%，从先发请求到 H、X 两者都结束的 P99 增加 14.24%。这里改变了准入顺序，早到读者仍完成全部工作。
- 两名读者各受同核干扰时，原生 rwlock_t 的持锁读者不能被该干扰抢占。N 的 12,288 次读者工作时段均有交叠。F 为 0，F 对两个 guard 依次建立捐赠，等待 P99 比 N 增加 75.51%。启用辅助服务的 L 中， 12,288 次均有交叠，P99 仍比 N 高 5.89%。相同配置下 rwsem 的 P99 比 N 低 67.86%。L 的每个实例需另设一个 FIFO 50 线程，还要求指定 CPU 在线且读段有界。L 的结果单独报告。

[所有角色的时段和计数](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/role-levels.csv)与[配对代价](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/role-pairs.csv)保留早到者、干扰和完成时间。末名读者工作结束至 H 取锁包含解锁、等待其他竞争者、调度与取锁。释放后记录时间戳可能晚于 H 取锁。任何一段都没有从主指标中扣除。时段重叠仅表示所记录的开始与结束区间相交。

实验记录：[扩展场景图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/other.png) · [显式启用辅助线程的对照图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/service.png)

## 原始记录与复算

[主试验计划](run-plan.json) · [实际顺序](run-outcomes.jsonl) · [镜像核验](images.json) · [原始摘要](raw.sha256) · 全部冷启动目录 `results/dec16/final12/` · 原始逐次 CSV.gz `results/dec16/final12-stats/timestamps.csv.gz`

以下两张图为本机 XTerm 在独立虚拟显示器上的运行截图。第一张展示 01-F 中序号为 256 的请求，此前 256 条预热记录仍保存在原件中。H 的等待时间为获锁时刻 `got` 减去请求时刻 `attempt`。每次启动的 1,024 条计时按升序排列，第 512、973、1,014 个值分别为 P50、P95、P99。表中各分位数取 12 次启动的中位数，最大值遍历所有样本。降幅先在各区组内计算，再取 12 个结果的中位数。以无干扰 rwsem 双读者为例，用两个版本的 P99 中位数直接计算得到 16.07%，按区组配对计算则为 17.52%。

![单次记录、校验值与秩](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/sample.png)

[实验记录：12 个区组的六场景终端表](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/final/terminal.png)

[最后完成工作的读者与 H 切换](exit-order.csv)在双读者场景按 last（同时结束归入 0）和 H 是否出现自愿切换分层，保留全部层。这里的分位数汇集每层请求，仅用于定位。H 的计数窗口还包括释放。L 长档线程锁双干扰下，读者 1 较晚结束且 H 出现自愿切换共 3,155 次，工作结束至取锁中位数约 36 µs。读者 0 较晚或同时结束且 H 未自愿切出共 8,756 次，中位数约 1.4 µs。上述分层结果仅描述相关性，不能据此确定因果关系。
