# 同锁协同 · 原始记录与复算索引

[实验报告](../../../docs/proj63/kernadapt-cooperation/README.md) · [实验代码](../../../tests/proj63/kernadapt-cooperation/README.md) · [时间与字段](../../../docs/proj63/kernadapt-cooperation/replay.md) · [历史六项结果](../2026-12-16-latency/README.md)

本目录按专项开始日命名。每次冷启动的绝对时间、单调钟与内容摘要见其原始收据。两次实验使用不同 BPF 对象，各有完整档案。修订版八个负载和控制实验使用各自的计划。各版本、各硬件、各工作量独立统计。

## 修订后的实验

|资料|用途|
|---|---|
|[freeze](freeze/)|开发基准、原作和本届源码差异、历史复验输出、六项原生锁复算|
|[inputs](inputs/) · [qualification](qualification/)|本轮 initramfs 及脚本摘要，三种内核的配置，120 次诊断和 40 次先导。两版共用内核。详见[镜像核验](../../../docs/proj63/kernadapt-cooperation/environment.md)与[运行文件来源](../../../docs/proj63/kernadapt-cooperation/inputs.md)|
|[witness](witness/)|每次启动、任务代际、锁和后端、PI 与 SCX 事件。可从 [chain-K4](witness/timeline.csv) 第 0 轮逐行跟踪|
|[registration](registration/)|每项先导摘要、输入、顺序、程序版本、计时和录用规则。重新运行将生成新的计划|
|[formal](formal/)|8 组机制对照，共 560 次冷启动。每项封存完整计划、预检、正式区组、启动收据、QMP、串口、逐请求二进制、启动级结果和运行日志|
|[report](report/)|[每次启动](report/boots.csv) · [逐端点分位数](report/times.csv) · [时钟与预检](report/gates.csv) · [各配置](report/arms.csv) · [逐组变化](report/differences.csv) · [配对汇总](report/pairs.csv)|
|[held](held/)|7 项单独的留出负载，98 个五次启动的完整区组，另有 3 次启动检查加载失败与回退。原始决策及证据图保留在各区组目录|
|[control-report](control-report/)|[策略选择](control-report/decisions.csv) · [负载与动作](control-report/signals.csv) · [策略结果](control-report/tallies.csv) · [完整周期](control-report/cycles.csv) · [逐次测量](control-report/boots.csv) · [成对比较](control-report/pairs.csv) · [计时资格](control-report/gates.csv)|
|[analyses](analyses/)|[双锁链](analyses/chain-order.csv)、[安静交接](analyses/quiet-order.csv)、[双读者](analyses/reader-order.csv)的事件顺序，[连续请求的时间划分](analyses/stream-order/summary.csv)与[时钟对照](analyses/domains/domains.csv)。独立检查[决策](analyses/control-check.csv)和[真实恢复](analyses/control-recovery.json)|
|[screens](screens/README.md)|真实 XTerm 中运行复算查看器的截图及文本。截图便于读数，原始取证以串口、QMP 和二进制为准|
|[deployment](deployment/)|[干净检出重建](deployment/rebuild/index.json)，含三种内核、无实验宏加载器回归及 30 次短验证|
|[中断现场](wip/README.md)|留出实验首次暂停的备份，含第 78 组不完整现场。不可将备份里的同一启动再次计入正式比较|

### 怎样找到一次回退

[留出结果](../../../docs/proj63/kernadapt-cooperation/holdout.md)的 98 个区组按原计划前 77 组、续验 21 组拆分。`initial` 组的根目录为 `control/`，`resumed` 组为 `control/resumed/`。前段与续段分别有 388 和 105 次有效启动，前者含三个单独的故障验证客体。时间和性能按段报告。留出登记见[原计划](registration/control/)与[续验计划](registration/resumed/)。

在仓库根目录执行以下命令，可以找到续验第一组封存的三臂配置、事后评价和实际确认。其余 97 组用同样的目录结构。

~~~bash
T=tests/proj63/kernadapt-cooperation
E=evidence/proj63/2026-12-18-kernadapt-cooperation
base=$(mktemp -d)
python3 -B "$T/pack_data.py" restore "$E/held" "$base/held"
group="$base/held/control/resumed/long-read/blocks/10"
cat "$group/committed.json" "$group/assessed.json" "$group/closed.json"
~~~

八组消融的两套解码程序对照了 560 次启动、3,440,640 对读钟、3,034,661 个请求、424 项计时资格和 8,900 项配对统计。请求数包含两轮预检，固定轮次仅计预热后样本，连续请求按客体窗口内的到达计。分位数和配对统计只取正式区组，见[各组表格](../../../docs/proj63/kernadapt-cooperation/tables/README.md)。本次计时合格 170 项，包括不同配置和端点。未过的短时段与预检漂移会使相应时延对照降为描述性。

## 首轮与不利结果

[首轮](first-run/README.md)保留 118 次诊断、40 次先导、252 次完整启动和导致停批的第五次热锁预检及其前四次预检。首轮结论撤回。随后有[三次问题定位](debug-integrity/)和[修订验证](guard-check/)的六次热锁测试与一次撤回测试。原检查点、处理方式和限制见[同锁修订](../../../docs/proj63/kernadapt-cooperation/same-lock.md#热锁预检与修订)。

[早期开发索引](development.json)另计 310 次冷启动。其用途是保留研发路径、失败和负例。没有把这些次数计入正式比较。

|记录|内容|
|---|---|
|[environment](environment/) · [fixtures](fixtures/)|首批加载与注销、默认路径、锁回归，包含 3 次串口行交织拒收|
|[reachable](reachable/) · [continuity](continuity/) · [queue](queue/)|首次同锁动作、代际复用、重复请求、持续交接中重新关联队首|
|[reader-observe](reader-observe/) · [reader-prototype](reader-prototype/)|纯观察、信号夹具断言失败、初次受限加片|
|[guard-failure](guard-failure/) · [diagnostic](diagnostic/)|早期竞争者身份缺口、verifier 拒绝、修订版短回归|
|[pilots](pilots/)|初步工作量、旧阻塞快照触发夹具断言及其后续检查|

## 逐项验证

在完整 Git 根目录执行。`SHA256SUMS` 绑定文件内容，独立复算入口还对照文件集合、Git 版本、每次启动的输入、输出与时间先后。

```bash
E=evidence/proj63/2026-12-18-kernadapt-cooperation
T=tests/proj63/kernadapt-cooperation
(cd "$E" && sha256sum --strict --quiet -c SHA256SUMS)
bash "$T/offline.sh" all
```

含 `index.json` 的数据包按 40 MiB 分片，先核对每片 SHA-256，再核对拼接后的整体摘要与展开后的相对文件清单。验证程序在临时目录读取数据。`serial.log` 是客体原始输出，`identity.json` 固定测量环境与命令，`result.json` 保存各文件摘要。`qmp.jsonl` 记录暂停、恢复和客体内存读出，`schedstat.*.json` 记录七个宿主线程的亲和性与调度统计。数值时间戳、锁地址、TID 仅在对应客体实例中解释。
