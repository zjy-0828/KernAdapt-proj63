# 协同数据如何独立复算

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

本地 WSL 的 `time.time_ns()`、`time.monotonic_ns()`、`/proc/.../schedstat` 及客户 Linux 6.18 的 `ktime_get_ns()` 并不总是彼此一致。例如[首轮留档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)中已撤回的 `periodic/screen/02-6-K0` 预检 的串口中，`KA_WINDOW` 从 426,679,522 到 30,426,679,522 ns。整个启动在宿主日历钟记录为 31.254 秒，在宿主单调钟却为 29.166 秒。其 vCPU 对应的单线程调度运行量也有超过宿主单调钟总跨度的记录。没有外部校准，不能确定是哪一个钟产生偏差。不能把 WSL 输出换算成精确物理秒，也不能把这个差说成调度器收益。

观察到不一致后增加 [clock_domains.py](../../../tests/proj63/kernadapt-cooperation/clock_domains.py) 作审计。它不改资格、不删样本、不重新缩放时间。`analyses/domains/clocks.csv` 每个定量启动一行，给出日历钟与单调钟原差、同一组七个宿主线程的总运行量、单线程最大运行量、最大排队量，以及哪个钟短于客体窗口。`domains.csv` 按负载、阶段和配置汇总。控制部分含观察和确认，不含另行注入失败的三次启动。`boot.wall_ns`、控制器决策与启动成本是宿主单调钟的原始跨度，限描述本机执行记录。客体内启停成本另计。时间排序只在同一个钟域内做。

预注册的逐请求主要指标两端都在客体内，仍要求 6144 个读钟差值及两次预检通过。吞吐分母始终为客体 `end - begin = 30,000,000,000 ns`。完成数逐条按客体同一时钟筛选。脚本单独核实每个窗口。读钟检查能发现分辨率不足、时钟源变化或不稳定，不能单独证明与外部参考时钟等速。后续物理宿主应同时留存 CLOCK_MONOTONIC_RAW、外部实耗时间和计数器，先复核时基再解释绝对速度。
