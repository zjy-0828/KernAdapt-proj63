# 协同数据如何独立复算

> 下文全量命令适用于完整工程。使用参赛精简版时，请先看[离线复核与恢复指南](../../精简版复核.md)。

核查 12 月 20 日的[连续控制面测量](continuous.md)时单独执行 `make verify-control-continuous`，见[独立复核方法](continuous-replay.md)。以下流程保留 12 月 18 日原批次及续验的口径。

原始串口和 QMP 收据以一次冷启动为最小单元。数字和图只由本仓库数据生成。正式试验按 [冻结判据](../../../tests/proj63/kernadapt-cooperation/protocol.md) 分组，对照名称采用“基线/干预”顺序。例如 `K5/K4` 是以 K5 为分母评估 K4。所有旧版试跑、失败记录、功能验证和先导均不进入正式比较。

## 从磁盘到数字

1. `identity.json` 记录 QEMU 参数、所有输入摘要、客体模式、宿主启动身份和时限。`result.json` 记录真实完成情况、起止时间和每个文件的摘要。`qmp.jsonl` 的 KVM 查询、前后暂停状态、独立绑核及 `pmemsave` 地址、字节数和文件名可与 `serial.log` 的 `KA_DUMP` 一一配对。
2. 在暂停的客体读出小端 u64 结构体数组，`samples.bin` 每行 71 个字，对应 `same_lock.c`。`sl/sx/sy/sh.bin` 每行 29 个字，`sm.bin` 四个字，对应 `stream.c`。`readers.bin` 每行 108 个字，对应 `readers.c`。普通 mutex 行第 9、39 个字分别为 X 尝试及拿到锁的绝对时刻，编号从零起。读者行第 2、8 个字为写者请求及返回。无需加载内核或执行归档中的代码就能核对。
3. `receipt.py` 核对客体与调度器生命周期，`raw.py`、`actions.py`、`stream.py`、`reader.py` 核对各类证据，`metrics.py` 重建启动级指标。`formal.py replay` 核对冻结的参数、时序与逐项 JSON。`stats.py` 输出统计表，默认强制先复算。`--ledger-only` 仅供本地快速查看，不能作为验收。
4. `recount.py` 另用 Python 标准库按字段偏移读取数组，不导入采集器、第一套指标代码或报表模块。它检查 QMP、导出范围、读钟、所有时延端点、主要工作与成本、交叉顺序、每一对的中位数和极值、改善数及计时资格。它读取已声明的统计方向和端点名称，不能替代对锁实现和指标定义本身的审查。`test_stats.py` 用确定数列验证最近秩、零分母和边界，内含一次故意修改计时资格的拒绝测试，不是运行证据。

## 输出解释

|表|粒度与注意事项|
|---|---|
|`boots.csv`|每次预检和正式冷启动各一行。`a.` 为装载期间累计动作，含预热和排空。未附加 BPF 的列留空，避免把不可观测计数伪装成零。`boot.wall_ns` 为整个 guest 执行器时长，`host_cpu_ns` 为主线程和六个 vCPU 的调度记账差值，二者都不能替代客户线程的 CPU。|
|`times.csv`|每次启动的每个端点一行。时间及读钟 G 都以 ns 给出。所有测得负的 `post` 都保留，写者可能在最后一位读者公开解锁调用返回前已运行。|
|`gates.csv`|每个配置每个端点各一行。列出两次预检 P50、相对漂移、全部 14 次中所有未过读钟的编号。|
|`arms.csv`|仅正式区组，每臂每项 12 个启动级统计量。`median/min/max` 为其中位数与极值。`sum` 用于累计计数，不用加总分位数解释时延。|
|`differences.csv`|各区组、对照、指标及其原值、差值和有方向的成对变化。`raw_delta` 始终为干预减基线。|
|`pairs.csv`|按区组求变化后再取中位数，不能以两臂各自中位数相除代替。上下四分位数取排序后两半各自的中位数。`n` 是变化可计算的对数，非正基线及负的时间不算相对量。`delta` 是无优劣方向的差，`pp` 为同核百分比差，`lower_pct` 或 `higher_pct` 的正值表示数值按预定方向变化。|
|`inputs.json`|逐负载记录计划、原始统计账本、各构建物摘要及绑核。|

`m.cpu` 是夹具参与者的任务调度时间总计。`m.helper_cpu` 在读者夹具外单列，含预热服务。`m.ext_at_get` 和 `m.rt_at_get` 是历史字段名，实际采样点在 mutex 撤销后放行 L 前、读者写阻塞观测门或连续请求实际获锁时。前两者是每轮状态快照，不能推算时间占比。`M_max_gap` 在固定工作中来自工作检查点，在持续竞争中来自相邻完成的时间戳和两端，两个口径不得混用。`eligible_ms` 是满足至少 2 ms 窗口的次数。动作 `total_ns` 是给可用片增加的额度，`debited_ns` 是扣除的预算。两者都不能替代实际使用量。

每个可计时端点的 `qualified=1` 只表示达到本地稳定性和分辨率筛选条件。空值表示这项是计数、窗口或资源项，不适用逐请求时延门槛。缺少对应持续后台对照的固定工作量结果不据此定 S。

在已解包的目录执行以下命令，工作目录为仓库根，`DATA` 指向解包根目录。输出目录必须是新路径。

```bash
T=tests/proj63/kernadapt-cooperation
python3 -B "$T/test_stats.py"
python3 -B "$T/recount.py" --pilot "$DATA/pilotB"
python3 -B "$T/stats.py" "$DATA/rebuilt" --all "$DATA"/formal-{chain,quiet,periodic,hot,r8-ext,r9-ext,r8-fifo,r9-fifo}
python3 -B "$T/recount.py" --report "$DATA/rebuilt" "$DATA"/formal-{chain,quiet,periodic,hot,r8-ext,r9-ext,r8-fifo,r9-fifo}
```

## 四种时间各自回答的问题

本地 WSL 的 `time.time_ns()`、`time.monotonic_ns()`、`/proc/.../schedstat` 及客户 Linux 6.18 的 `ktime_get_ns()` 并不总是彼此一致。例如[首轮留档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)中已撤回的 `periodic/screen/02-6-K0` 预检的串口中，`KA_WINDOW` 从 426,679,522 到 30,426,679,522 ns。整个启动在宿主日历钟记录为 31.254 秒，在宿主单调钟却为 29.166 秒。其 vCPU 对应的单线程调度运行量也有超过宿主单调钟总跨度的记录。没有外部校准，不能确定是哪一个钟产生偏差。不能把 WSL 输出换算成精确物理秒，也不能把这个差说成调度器收益。

观察到不一致后增加 [clock_domains.py](../../../tests/proj63/kernadapt-cooperation/clock_domains.py) 作审计。它不改资格、不删样本、不重新缩放时间。`analyses/domains/clocks.csv` 每个定量启动一行，给出日历钟与单调钟原差、同一组七个宿主线程的总运行量、单线程最大运行量、最大排队量，以及哪个钟短于客体窗口。`domains.csv` 按负载、阶段和配置汇总。控制部分含观察和确认，不含另行注入失败的三次启动。`boot.wall_ns`、控制器决策与启动成本是宿主单调钟的原始跨度，限描述本机执行记录。客体内启停成本另计。时间排序只在同一个钟域内做。

[本轮时钟表](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/analyses/domains/domains.csv)逐段保留 1,050 次定量启动。238 个客体 30 秒窗口中，整次启动的宿主单调钟跨度短于窗口的有 47 次，日历钟有 10 次。分别按“单调钟、日历钟”计，周期负载为 12、3 次，热锁为 15、2 次，控制面持续竞争原段为 20、5 次，续段均为零。两类异常可能出现在同一启动中。

预注册的逐请求主要指标两端都在客体内，仍要求 6144 个读钟差值及两次预检通过。吞吐分母始终为客体 `end - begin = 30,000,000,000 ns`。完成数逐条按客体同一时钟筛选。脚本单独核实每个窗口。读钟检查能发现分辨率不足、时钟源变化或不稳定，不能单独证明与外部参考时钟等速。后续物理宿主应同时留存 CLOCK_MONOTONIC_RAW、外部实耗时间和计数器，先复核时基再解释绝对速度。

## 如何复核中断前后的两段记录

控制实验的计划从第 1 组排到第 98 组。初次运行在第 78 组的 A 臂暂停，原进程在 WSL 重启时退出。原[中断目录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/wip/README.md)缺少该臂的结束收据。该组已做的观察和已写的三个决定一并退出统计。续验从同一输入的完整新观察开始，顺序仍为 A、C、B。

|归档中的相对路径|原计划序号|实际内容|核验重点|
|---|---|---|---|
|`control/`，不含 `resumed/`|1–77|14 组预检、63 组正式，另有独立故障处置 3 次启动，共 388 次|[原计划](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/registration/control/plan.json)与三个策略的封存时刻|
|`control/resumed/`|78–98|21 组正式，共 105 次启动|[续验登记](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/registration/resumed/plan.json)中的父计划、前段汇总、暂停清单与驱动源码摘要|

[续验驱动](../../../tests/proj63/kernadapt-cooperation/resume_control.py)按原控制器逐组重放前段。续验复制完整输入和顺序，只更新宿主身份、登记时间并记录中断关联。每段单独核验时钟，所有串口摘要跨段排重。工作量、策略、CPU 亲和性、内核、调度器和候选支持的摘要必须一致。新实测用常规 `run.sh full`。此次特定断点的入口只用于核对这份归档。

**读控制面数据时需同时选定负载和阶段。** `initial` 对应同一工作量的第 1–9 个正式区组，`resumed` 对应第 10–12 个。各段内同组比较，不跨段合并时间、速率或成本。前段 `local_pass` 只检查两次预检的漂移及前段 11 次测量的读钟。续段没有独立的两次预检，漂移留空。两段都不符合原方案连续 12 个配对区组的条件，所有控制面时延列 `qualified=0`。逐组保留或回退仍由冻结的单组判据决定。八组机制消融独立完成，继续使用原计时规则。

`segment-tallies.csv` 保留每段工作量、选择、动作和成本。`tallies.csv` 只合计执行次数等离散计数。逐组策略、真实设置和回退另由第二套程序核验。下列命令可检查现有 CSV 的段内配对计算，完整原始记录重放请用 `make verify-coop`。

~~~bash
python3 -B tests/proj63/kernadapt-cooperation/check_segments.py \
  evidence/proj63/2026-12-18-kernadapt-cooperation/control-report
~~~

## 如何发现控制决策记录与实际执行不符

[控制面重放](../../../tests/proj63/kernadapt-cooperation/control_stats.py)先按原始程序还原画像、授权、候选、执行和结算，再独立读取所有定量启动的二进制数组。为了避免选择函数和重放函数共享同一处逻辑错误，另有[第二套决策核验](../../../tests/proj63/kernadapt-cooperation/verify_decisions.py)，只用 Python 标准库，不导入控制器、策略卡加载器或报表程序。

- 先从先导的逐次测量和配对序列核对哪些候选有先导支持。对已完成的实际观测，按 `samples.bin`、`readers.bin` 的字段位置复核持有者工作、同核机会、第二读者的资格与竞争。持续客户则另读逐任务数组，核对普通等待者人数和后台完成量。
- 从决策前记录的数值信号和上述支持集合推导自适应选择。独立检查三份决策的摘要、先后次序和客体是否实际启用了对应模式。在看结果之前，三份决策都必须已封存。
- 用百分比的等价比值复算保留与退出条件。默认配置之间的自然波动单列。每组都要有新的确认客体，并核对串口、辅助服务及调度器退出状态。统计指标若未通过跨启动门槛，不能单靠单组“保留”记录证明稳定性能收益。

`control-check.csv` 每个区组一行，给出观测与确认的串口 SHA-256、自适应选择、结算和实际应用。加载失败注入不纳入正常选择分母，由[故障核验](../../../tests/proj63/kernadapt-cooperation/recovery.py)单独处理。程序检查的是可重放的一致性，不能证明观测时钟已经过外部校准。

### 对默认 PI 也使用同一条观察线

`control-report/decisions.csv` 中，`regression` 只记录增强配置触发的退化条件。自适应臂若本来就选了默认配置，已经没有增强可退回，但它和同组 A 的测量仍会不同。为避免把少开增强直接解释为波动消失，下列字段单独报告。

- `default_variation` 逐项列出重复默认时超出同样阈值或未通过读钟检查的原因。`natural_exceeds` 只数其中超出时延、完成时间或吞吐约定的区组。
- `threshold_exceeded` 合并增强触发和默认波动，每组每个策略至多计一次。A 是自身基准，不用于估计两次独立默认的差异。
- `clock_warning` 记录该组结算时的精度异常，和超限标记可同时出现。跨全部启动的性能资格另查 `gates.csv`。这些列只解释已封存的结果，不改变决定。

`control-report/cycles.csv` 用开始观测和写入 `closed.json` 时的宿主单调钟时间戳，核对五次启动的跨度与其余时间。`before_targets_ns` 是观测、解码、三份决定及权限检查的合计。`outside_guests_ns` 还包括写入记录、目标之间切换与结果评估等开销。`whole_ns` 同时包含静态 A、B 两臂，不能单独算在 C 上。`segment-tallies.csv` 中 `charged_ns` 仅含该臂的目标执行和归属该臂的前置开销，`confirmation_ns` 另列。只看各自的 `wall_ns` 会漏掉自适应策略的额外成本。

## 同一请求中的事件顺序

- [order_check.py](../../../tests/proj63/kernadapt-cooperation/order_check.py) 从 `samples.bin` 的同一条记录提取 X 首跑与获锁的 CPU。无后台单锁的 `X_anchor_both` 须同时命中 vCPU 1，`X_distinct_cpus` 统计两个位置不同的请求。双锁链的 `M_between_same_cpu` 另要求 M 在 L 解锁返回后开始，在 X 首跑前完成。
- [reader_order.py](../../../tests/proj63/kernadapt-cooperation/reader_order.py) 读取 `readers.bin` 的初始等待节点、两次工作结束时间、M1 起跑及两名读者的优先级变化。`R1_after_R0` 只比较工作结束，不把公开解锁返回当作释放的精确时刻。`R1_19` 和 `R1_49` 分别计一轮内出现过对应有效优先级的记录，不按回调触发次数累计。读者的 `m.pi_up` 汇总 R0 的 19 和 R1 的 19、49 三种记录，不能当作 W 的捐赠次数或 L 的派工数。另取 M0、M1 在各次启动中完成最晚的一轮，按共同放行至本人起跑、本人起跑至完成两段拆开，同时列出 W 在哪一刻发起请求。比较实际耗时，若并列取序号最小的一轮。
- 这些补充分析都对照原始文件、串口摘要、样本序号、预热标志与启动统计。原表的 `phase=screen` 是预检。`phase=blocks` 才进入文中计数，每配置 12 次启动各 1,024 次。它们解释已经发生的顺序，不改变先导、策略、时延分位数和录用条件。

## 持续竞争中时间花在了哪里

吞吐结果出来后增加了[窗口分解](../../../tests/proj63/kernadapt-cooperation/stream_order.py)，用于解释可能的退化原因。按同一把锁上的实际获锁序号排列所有请求，将每段时间裁剪到本次客体的 30 秒测量窗口。`work_ns` 累计从公开获锁返回到解锁前的工作区间，`gap_ns` 累计从上一段工作结束到下一次获锁返回的间隔。窗口的首尾另计，四项之和必须恰好为 30,000,000,000 ns。区间包含调度等待和抢占，不能视为线程 CPU 用量。

- 按后继角色 L、X、Y、H 分列每段间隔。`pre_request_ns` 是后继尚未发起请求的部分，`already_requested` 与 `slept_before_gap` 分别记录在上一次工作结束前已经请求和已经睡眠的次数。
- `M_inside` 是从开始到完成都在某个间隔内的后台工作单元数。`gaps_with_M` 统计至少完整容纳一个单元的间隔数。它们证明了事件先后，不能证明 M 是全部等待的唯一原因。
- `got_cpu1` 按在窗口内实际获锁计。`H_predecessor` 表示前一段工作由 H 完成。按角色拆分后的中位数不能相加还原完整窗口。

这份分析保留全部预检和正式冷启动，只对正式启动做汇总。各项不改变冻结的端点、计时资格、策略训练或评价。两个相邻工作区间之间可能涉及解锁、唤醒、重新排队、实际运行以及下一次获锁，不能把整段间隔说成锁空闲、释放调用本身的耗时或后继的完整等待。
