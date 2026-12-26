# proj63 · 同锁协同实验

> 下文全量命令适用于完整工程。使用参赛精简版时，请先看[离线复核与恢复指南](../../../docs/精简版复核.md)。

只复核[控制面 98 组连续测量](../../../docs/proj63/kernadapt-cooperation/continuous.md)时，在仓库根目录运行 `make verify-control-continuous`。[复核及单独测量](../../../docs/proj63/kernadapt-cooperation/continuous-replay.md)不需要重跑八组消融。

[设计与实测](../../../docs/proj63/kernadapt-cooperation/README.md) · [原始记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/README.md) · [正式协议](protocol.md) · [七种留出负载](control-protocol.md) · [物理机准备](../../../docs/proj63/kernadapt-cooperation/physical.md)

在 Linux 或 WSL 中，从仓库根目录选择复核范围。**离线命令不会启动客体**，无需网络或 KVM。第一次阅读可先按[评审速查](../../../docs/proj63/JUDGE_QUICKSTART.zh.md)运行 `make verify-proj63`。它与完整专项复核的范围不同。

|离线命令|核查内容|所需输入|
|---|---|---|
|`make verify-proj63-locks`|锁层诊断、六项原生锁 P99、固定工作量和退化对照|含对应归档的源码|
|`make verify-proj63-coop`|120 次资格、40 次先导及八组协同消融，含顺序分析和独立复算|含对应归档的源码|
|`make verify-proj63`|依次运行前两项，均不核对控制面留出或独立重建|Git 检出或含归档的源码 ZIP，临时空间建议 2 GiB|
|`make verify-coop-quick`|核对专项清单、源码、构建身份、历史 P99、资格与先导。跳过正式消融和控制面的逐次解码|完整 Git 历史与专项归档|
|`make verify-coop-data`|复算当前材料，含重建记录、八组消融、分段留出和恢复，不检查 Git 历史|含完整专项归档的源码 ZIP 或 Git 检出|
|`make verify-coop`|完整专项复算，另查历史版本、首轮拒收及往期回放|完整 Git 历史与专项归档|

`make check-coop` 仅检查主机。`make smoke-coop` 和 `make retest-coop` 都会启动新的 KVM 客体，后者需数小时。实测只向新目录写入，默认放在 `results/coop-runs/`。

## 1　仅用仓库材料复核

使用 Linux 本地文件系统、Bash、Python 3.10 以上标准库、tar、xz、gzip、diff、coreutils。使用 Make 入口时另需 GNU Make。来源和历史检查需要 Git 及完整提交历史。Windows 上建议直接在 WSL 的 Linux 主目录获取代码。不要在复算前转换换行符，预登记源码和二进制证据均按原字节校验。

已有检出可跳过克隆。下例使用项目研究分支，需要仓库读取权限。

~~~bash
cd "$HOME"
git -c core.autocrlf=false clone --single-branch --branch research/ka-cooperation-1218 \
    https://github.com/zjy-0828/proj63-KernAdapt-PI.git proj63-KernAdapt-PI
cd proj63-KernAdapt-PI
git rev-parse HEAD
~~~

### 专项离线复核

- **下载的源码或审阅副本。** `make verify-coop-data` 逐字节核对证据，复算保留的六项时延、修订版资格与先导、开发拒收、重新构建记录、正式消融、留出实验与确认。程序还会比对冻结的文件摘要、预注册输入、对照表和插图。`DATA PASS` 表示当前材料互相吻合。它不验证提交祖先和版本间差异，不调用首轮历史解析器及往期实验的回放链。运行这一命令无需另装 Git。
- **完整 Git 检出。** 选择下面一条命令。`all` 包含 `quick`，还会从历史提交取回旧版工具。源码 ZIP 或浅克隆缺少历史对象时，这两种模式会明确报错，不自动降级。

```bash
T=tests/proj63/kernadapt-cooperation
bash "$T/offline.sh" quick
bash "$T/offline.sh" all
```

- `quick` 逐字节核对本期证据清单，检查历史源码、六项原生锁 P99、客体配置、内嵌加载器和 BPF，重放 120 次资格验证和 40 次先导，执行统计、主机和策略测试。
- `all` 包含上述步骤，再校验历史记录、开发阶段的已知拒绝、首轮停批、八个修订版负载、控制决策和真实回退。两种复算代码独立解码逐请求时间，核对完整报表和图注。使用系统临时目录，空间不足可将 `TMPDIR` 指向已有且可写的本地目录。失败时保留现场并输出位置。
- 只查看归档短表时，运行 `python3 -B tests/proj63/kernadapt-cooperation/show.py trace`。将 `trace` 换成 `mutex`、`stream`、`readers` 或 `control` 可查看各项结果。短表不替代原始数据复算。

### 本次控制面留出怎样分段核对

`offline.sh data` 和 `offline.sh all` 复核这次特定的两段归档。WSL 重启改变了宿主启动标识。复核时对照[原计划](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/registration/control/plan.json)和[续验登记](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/registration/resumed/plan.json)，在各段内部核对时间顺序。两份计划沿用同一先导、配置、工作量与执行顺序。

|计划范围|每种留出输入|应核对的独立启动|
|---|---|---|
|第 1–77 组|2 组预检和第 1–9 个正式区组|77 × 5 次，另有加载失败与恢复的 3 次，共 388 次|
|第 78–98 组|第 10–12 个正式区组，无本段预检|21 × 5 次，共 105 次|

每组五次启动分别对应一次观察、按登记顺序执行的 A、B、C 三个目标以及一次确认。每段独立核对配置摘要、真实动作、评价和确认。两段不可重用同一个区组或串口记录。原中断组 `long-read/blocks/10` 的未完成现场保存在[暂停快照](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/wip/README.md)，整组排除。第 78 组只计从观察开始重新执行的完整一组。

正式结果按每种输入前 9 组、后 3 组分列。前段预检不能沿用到新的宿主启动周期，两段时延都仅作描述，不能合并为同一环境的 12 对成绩。[分段工具](resume_control.py)只识别本次登记的原计划与断点。新实测使用下节的 `run.sh full`，让控制器创建独立计划并完整运行。

## 2　只检查主机或从源码启动

从 Linux x86_64 主机启动隔离客体。建议在同一个 NUMA 节点为六个 vCPU 和 QEMU 主线程提供七个非 SMT 同胞的逻辑 CPU。具体工具及依赖见[环境说明](../../../docs/proj63/kernadapt-cooperation/physical.md)。实验需要 `/dev/kvm` 访问权和 Linux 6.18 原版源码包。脚本不会安装软件、调整宿主内核、加载宿主调度器或联网。

```bash
T=tests/proj63/kernadapt-cooperation
export LINUX_TAR="$HOME/proj63-runtime/cache/linux-6.18.tar.xz"
bash "$T/run.sh" check
bash "$T/run.sh" smoke
```

|`run.sh` 子命令|结束时应得到的内容|
|---|---|
|`check`|只读记录可见拓扑、绑核方案、KVM 接口、依赖和计数器可用性。没有可见 PMU 时不得作缓存结论|
|`build`|校验 F 补丁与 28 个文件，生成 diag、measure、off 三套内核。单独编译和测试无实验宏的加载器，再生成实验加载器与初始文件系统|
|`smoke`|全新构建先独立启动 1 次无实验宏加载器。另跑 30 次短检查并立即重放，只判功能与兼容性|
|`qualify`|120 次资格检查、40 次先导、事件关联与独立复算、策略单元测试|
|`study`|资格验证后先生成八份计划，随后串行执行 560 次启动，输出 `report/` 并独立核对|
|`full`|完整机制实验后另生成七种留出负载的控制计划。进行 98 组各 5 次启动和 3 次启动的独立加载失败检查，输出 `control-report/`|

可直接用 `make retest-coop` 重测全套实验。若要先做短回归，再复用同一份构建，用以下两条命令。已有 `smoke` 输出时只执行第二条并替换相应路径。`KA_REUSE` 按内容摘要检查已有构建与输入，不能指向本仓保存的历史证据包。

```bash
bash "$T/run.sh" smoke "$HOME/ka-test/smoke-01"
KA_REUSE="$HOME/ka-test/smoke-01/build" bash "$T/run.sh" full "$HOME/ka-test/full-01"
```

每次调用先核验 CPU 和依赖。默认使用 `JOBS=12` 编译。可用 `BUSYBOX`、`QEMU_ROOT` 指向静态 BusyBox 和包含 `bin`、`share/qemu`、`share/seabios` 的 QEMU 前缀。手工绑核时同时设置 `KA_MAIN_CPU` 与逗号分隔的 `KA_CPUS`，跨节点部署需独立报告。不要同时启动其他负载或编译。脚本在出错时停止，保留已经写入的记录。解决问题后另建目录，避免把两批输出拼成一个对照。

## 3　检查单个负载

下面从仓库归档恢复双锁链，按两套实现重建表格。`pack_data.py` 校验分片和总摘要，拒绝归档中的绝对路径、向上穿越、重复文件与链接。解包目录须事先不存在。

```bash
T=tests/proj63/kernadapt-cooperation
E=evidence/proj63/2026-12-18-kernadapt-cooperation
out=$(mktemp -d)
python3 -B "$T/pack_data.py" restore "$E/formal/chain" "$out/chain"
python3 -B "$T/stats.py" "$out/report" "$out/chain/formal-chain"
python3 -B "$T/recount.py" --report "$out/report" "$out/chain/formal-chain"
```

检查同一任务的时间线时，先以 `boot` 和 `index` 过滤 [witness](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/)，再查对象、TID 和出生时间。`write` 表示有效时间片增加，`nest_dsq` 表示已向 DSQ 提交。首跑和获锁 CPU 来自独立内核记录。读者额外服务 `peer_grants` 与辅助线程实际派工 `jobs` 分开计数。

## 4　实现入口

|代码|作用|
|---|---|
|[prepare.sh](prepare.sh)、[kernel.sh](kernel.sh)、[loader.sh](loader.sh)、[pack.sh](pack.sh)|锁层来源、内核配置、同一 BPF ELF、initramfs|
|[同锁校验](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka.bpf.h)、[读者附加服务](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka_reader.bpf.h)|增量接入原 LockCoop 的状态、时间片预算与放置入口|
|[same_lock.c](same_lock.c)、[stream.c](stream.c)、[readers.c](readers.c)|互斥锁、持续请求与双登记读者夹具|
|[guest.py](guest.py)、[receipt.py](receipt.py)、[suite.py](suite.py)|QMP、串口、内存导出、环境与功能检查|
|[formal.py](formal.py)、[stats.py](stats.py)、[recount.py](recount.py)|预登记、平衡区组、启动级分位数、独立复算|
|[控制适配](../../../src/agent/lock_batch.py)、[control.py](control.py)、[control_stats.py](control_stats.py)、[独立核验](verify_decisions.py)|先导筛选、观测、策略检查、真实客体运行、回退与留出比较|
|[互斥锁顺序](order_check.py)、[连续请求区间](stream_order.py)、[两位读者顺序](reader_order.py)|从同一请求中核对首跑、获锁、后台开始与结束，或按持续窗口拆解时间|
|[custody.py](custody.py)、[binding.py](binding.py)、[prior.py](prior.py)|版本与先后顺序、实际装入的内核和 BPF、重现首轮拒绝|
