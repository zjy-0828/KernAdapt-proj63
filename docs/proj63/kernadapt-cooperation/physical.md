# Linux 物理机的部署与复测方案

仅作后续复现准备。本轮没有租机、购买、远程部署或更换宿主内核。物理机承担 KVM 宿主，Linux 6.18 测试内核只由 QEMU 启动，仍执行六核无盘、无网客体验证。若将来决定直接在裸机启动测试内核，当前 tinyconfig、内存导出路径和 PID 1 均不适用，需要重新设计、单独审批。

## 预订前逐项确认

|资源|可操作要求|
|---|---|
|CPU|独占 x86_64 主机，开放 VT-x 或 AMD-V 和可读写 `/dev/kvm`。本方案主线程和六个 vCPU 至少需要 7 个独立物理核，建议留出第 8 核给系统，12–16 核便于构建。避免共享超售。|
|SMT、拓扑|预检记录逻辑 CPU、socket、die、core、兄弟集合、可见缓存域和调频策略。每核只选一个线程，同胞尽量闲置。拓扑是宿主视角，本地 WSL 的输出不能代替外部主机核验。|
|NUMA|优先同节点的七个核，记录内存策略。跨节点对照须单独设定 `KA_MAIN_CPU` 和六项 `KA_CPUS`，另起全新目录，标明节点、分配策略和缓存域。脚本只绑 CPU，不自动固定内存节点。|
|内核权限|允许用自带 `bzImage` 和 initramfs 启动隔离 KVM，读取自己进程的调度统计并设置其 CPU 亲和性。允许在客体内由 PID 1 加载 BPF、挂载 tracefs、查询 BTF。无需宿主开机引导写权限，也不在宿主加载 LockCoop。|
|BPF / sched_ext|客体必须具备 BTF、BPF syscall、JIT、sched_ext、内核跟踪和高精计时，禁用 PREEMPT_RT。详见 [6.18 的 sched_ext 文档](https://docs.kernel.org/6.18/scheduler/sched-ext.html)、[实际配置](../../../tests/proj63/kernadapt-cooperation/scx.config)和 `kernel.sh` 的构建断言。宿主 sched_ext 和宿主 BTF 不参与 CO-RE 目标选择。|
|性能计数器|需要同宿主内核匹配的 perf，且管理员允许在本作业进程树使用硬件计数和 guest 过滤。参考 [Linux 6.18 性能事件访问控制](https://docs.kernel.org/6.18/admin-guide/perf-security.html)。脚本不更改权限、capability 或 sysctl。没有可用 PMU 时仍可验证调度与任务迁移，不能给出物理缓存结论。|
|磁盘与内存|建议 30 GiB 以上可用空间、16 GiB 以上 RAM，独立 Linux 本地文件系统。测试 guest 512 MiB。并行度默认 12，资源少时设 `JOBS=4`。编译和 BTF 阶段不能混入测量窗口。|
|时间预算|按三份 tinyconfig 内核、两份加载器与完整实验预留数十分钟构建和数小时测试。取决于主机。各步骤秒数见本次输出的 `seconds.tsv`，内核与锁层摘要见 `build`。不能将单轮试跑当作 12 组复核。|

[本机只读预检](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/deployment/host.json) 为 WSL2，KVM API 12，宿主对外显示 16 核、32 线程和单节点，主线程 0，六 vCPU 对应 2、4、6、8、10、12。宿主 perf 包装器返回 2，匹配工具不可用，未实测 PMU。

## 输入和工具链

建议使用本机已验证的 Ubuntu 22.04 x86_64，GCC 11.4、clang/LLVM 14、pahole 1.25、QEMU 6.2、Python 3.10。软件包由有权限的使用者在主机准备。脚本不安装软件或联网。准备 build-essential、binutils、make、bc、bison、flex、perl、git、patch、file、xz-utils、gzip、tar、util-linux、pkg-config、libelf-dev、libssl-dev、zlib1g-dev、libzstd-dev、libcap-dev、dwarves、clang-14、llvm-14、python3、busybox-static、qemu-system-x86、qemu-system-common、seabios。libbpf 和 bpftool 从同一份内核源码构建，不依赖宿主 libbpf 的 ABI。可选工具有 linux-tools 对应版本、numactl。更换发行版时要重新验证 BTF 和 QMP 输出。

使用完整 Git 检出目录，构建路径无空格，另备 [Linux 6.18 原版压缩包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)，SHA256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。`prepare.sh` 逐片校验并应用补丁，核对 28 个锁层文件。不拷贝其他人正在运行的构建目录。QEMU 默认找 `~/proj63-runtime/qemu/usr` 或 `/usr`，非标准路径设 `QEMU_ROOT`，其下须有 `bin/qemu-system-x86_64`、`share/qemu` 和 `share/seabios/bios-256k.bin`。静态 BusyBox 使用 `BUSYBOX` 指定。

```bash
export LINUX_TAR=/srv/input/linux-6.18.tar.xz
T=tests/proj63/kernadapt-cooperation
bash "$T/run.sh" check
bash "$T/run.sh" smoke /srv/test/first
KA_REUSE=/srv/test/first/build bash "$T/run.sh" full /srv/test/full-01
```

第一条命令检查环境和工具。`smoke` 创建专用构建树，独立编译无实验宏的原入口并实测，再构建统一的实验 ELF，跑 30 次冷启动短验证并回放。`full` 可单独执行，从全新目录完成构建、诊断、先导、八个消融系列、独立复算、新输入控制面实验及确认。`KA_REUSE` 明确指定一份已完成的私有构建时，校验输入、内核、BPF 与 initramfs 指纹，不重编。完整流程严格串行，`full` 包括单独准备的控制面数据，不应与历史百分数合并。`qualify` 和 `study` 分别停在先导复核与八个机制系列复算完成处。所有在线命令要求一个未使用的目标目录。

## 本次从干净检出构建的参照

在 WSL2 的 Linux 本地文件系统中，从提交 `c64fd9e838ddf931f8e71a4096b36f6ffb4f5447` 独立检出，取消构建复用，使用现有工具链和 Linux 6.18 原包。以下为本机 `seconds.tsv` 记录的整秒计时。它们可帮助安排部署时间，不能用于比较调度性能。

|步骤|耗时|结果|
|---|---:|---|
|诊断、五宏关闭、测量内核|83、69、76 秒|三种内核独立编译，保存构建输入与产物摘要|
|无实验宏的原加载器与单独启动|9 + 1 秒|原入口回归通过|
|实验加载器和 30 次短回归|9 + 59 秒|30 次启动和回放均通过，解包后用 Git 与快照两条路径再次核验|

本地 `build` 目录约 5.43 GiB，另有原入口构建目录及归档。两次打包耗时在整秒计时下均记为 0。详见[262 份文件的清单](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/deployment/rebuild/index.json)和[部署校验方法](../../../tests/proj63/kernadapt-cooperation/smoke.py)。本次未重装宿主系统，也未做物理缓存计数。

## 物理复核顺序

1. `chain` 核验 K1/K2 的剩余等待和 K5/K4 的增量证据，再查 `quiet` 的实际首跑、获锁 CPU、CPU 迁移。查看 `witness/timeline.csv` 和 `report/gates.csv`，有资格失败也保存。
2. `periodic` 复查普通吞吐、H 请求完成、后台 M 的完成量和最大无进展时间。`hot` 观察同核率能否在持续业务中达到，并核算为此付出的迁移和切换。
3. 先核验 `r8-ext`、`r9-ext` 的双登记、guard 和另一名的真实 CPU 竞争，再用 `r8-fifo`、`r9-fifo` 验证能力边界与原服务代价。
4. 单独做硬件计数。与无 perf 测量隔开，运行前检查固件、宿主调频、硬件事件说明和可用权限。

```bash
export KA_LAB=/srv/test/first/build
read -r KA_MAIN_CPU KA_CPUS < <(python3 -B "$T/preflight.py" --pins)
export KA_MAIN_CPU KA_CPUS
python3 -B "$T/perf_guest.py" run /srv/test/pmu-probe --scene quiet --blocks 2
python3 -B "$T/perf_guest.py" run /srv/test/pmu-quiet --scene quiet --blocks 12
python3 -B "$T/perf_guest.py" replay /srv/test/pmu-quiet
```

`perf_guest.py` 使用源码树 `tools/perf/Documentation/perf-list.txt` 和 `perf-stat.txt` 的 guest 过滤与分隔字段，按 AB、BA 交替。`:G` 包含该进程树全部客体执行，包括启动、预热、测量和退出。脚本核验非零事件和至少 95% running，按每千条指令的 cache-misses 变化另作成对比较。通用事件的硬件映射需结合具体 CPU 复核。无法唯一映射、混合 PMU、过滤不受支持、计数器未工作或复用过多均不采纳。即便计数合格，也不能把全客体事件归因到单把锁、单条缓存行或某个独占 LLC。物理局部性的主张需要结合 CPU 拓扑、相同工作量及任务级迁移共同审查。

## 故障和清理

发生超时、异常退出、BPF 拒绝、读者身份错误或日志不完整时，正常执行器停止本次实例并保存 `result.json`、`serial.log`、`stderr.log` 和 QMP。主驱动停止相关批次，未形成完整文件的输出原样保留。上层意外终止时先检查这一输出目录的 QEMU 进程、PID 与命令行，仅终止仍持有该目录的自有进程。不要全局清理 QEMU。无磁盘客体退出后状态随之消失。确认宿主 sched_ext 与测试前一致，用新目录重新做短回归。原辅助服务在创建参与任务之前启动，在所有任务停止并验证 guard 释放后关闭，任何失败均不移交活动实例。
