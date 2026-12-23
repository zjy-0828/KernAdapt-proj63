# 普通 mutex 可中断等待与双锁 PI 链

LockCoop 现在可以在普通 `mutex_lock_interruptible` 受信号取消时，把公开调用、实际等待、内核捐赠与撤销关联到同一把锁。最终版在 x86-64 Linux 6.18 的 12 次冷启动中通过。两版先导和正式尝试均保留，其中第二版在注销 kprobe 时发生过一次内核 panic，现有日志不足以定位具体探针及内核根因。

## 实现与对照

基线为 `279c446`，沿用的 LockCoop ELF 为 `0f9c258079831a6b44a25716c7c78557b47f17e33c2c70b1eff98ba3236d7197`。夹具改动见 `4ef7901`，产品和联合判读见 `3e28b21`。原 `tests/proj63/mutex-vm` 七个场景的角色、信号、等待条件、快照和判断保持原样。新增入口让 PID1 在调度器加载后触发同一夹具，输出单锁及链中 A、B 的地址。原来的早期启动参数也在同一 PI 镜像上实际通过了 7 案、102 条事件。

最终产品在运行选项 `--mutex-pi` 或 `--mutex-pi-trace` 下检查 vmlinux BTF 的具名公开函数、单个 `struct mutex *` 参数及有符号 int 返回值。经核查的 fentry/fexit links 标明真实 link、program、目标 BTF ID。原生镜像为 6725，PI 镜像为 6854。默认关闭时两个程序均未附着。缺少匹配 BTF 原型会报告该入口不可用，目标存在但内核拒绝加载或附着则正常返回加载错误。本次只运行了具备对应 trampoline、BTF 的 lean 两镜像；lockdep 的 nested 展开、其他架构与其他内核版本未验证。

每个可中断调用以 TID、任务出生时间和公开对象登记。既有等待适配器再验证后端指针、竞争标志与真实 owner，原 `sched_pi_setprio` 消费这些匹配的等待。多个可匹配的入口按歧义拒绝。公开返回只清自己的调用和匹配等待；返回成功且真实 backend owner 为当前任务时才发布 owner。原 owner 的捐赠历史继续由现有优先级事件维护。可取消请求不计入旧的累计加片压力，故取消不会从其他等待者或另一把锁扣压力。新入口只增加可观察边，不新增加片来源。受控等待者均因信号返回，受争用的可中断成功返回仅作源码核查。普通 `mutex_lock` 的真实获取、残余捐赠和原 EXT 加片均有客体数据。同一 TID 取消后重试未在旧夹具中出现。

两个 x86-64 镜像同源码、同夹具，完整配置仅差 `CONFIG_PROJ63_MUTEX_PI`。四核 QEMU 6.2.0 TCG、1536 MiB、HPET；每靴从原 futex/short 配置启动真实 LockCoop。运行时分关闭适配、适配开启且关闭逐事件输出、适配开启且记录逐事件三种。关闭适配时 LockCoop 本身仍在线。全程在线判据核对内核 enable/disable 次数及顺序、PID1 在负载前后的 state/ops、正常注销退出和关机。各靴的原始命令、镜像/根文件系统/串口 SHA 均在 boot.json。

## 观测结果

| 实际批次 | 完整验收 | 说明 |
|---|---:|---|
| 未改产品基线 | 2/2 重现 | 两核各有三个真实可取消等待、三条适配器边缺失。普通双锁释放与取消案另一把锁的普通等待均可观测。 |
| R1，kprobe 方式 | 11/12 | 08-native-trace 的旧 EXT 正控第 5 号等待者晚于 owner 的 work_end 428690 ns 才有合格 WAIT。 |
| R2，区分入口歧义 | 10/12 | 04-pi-on 完成原场景并报告在线，随后用户态注销出现 kernel panic；06-pi-trace 的旧正控有一次真实 tick 加 500000 ns，早于首条同锁匹配 WAIT 8170 ns，旧门槛无法归因。 |
| R3，新增二处改用 tracing 链接 | 12/12 | 六组合各两靴，84 个原场景共 1224 条原事件。全部正常注销和关机。 |
| 另行冻结的卸载对照 | 16/16 | 原版与 R3 各配两种内核，每格四靴，均运行现有负载，逐事件输出关闭。 |

R2 的 04-pi-on 串口包含 `ftrace_shutdown`、`disarm_kprobe_ftrace`、`perf_kprobe_destroy`、`__fput` 与空 RIP。该串口不能确定哪个具体 kprobe 被注销。R3 新增的两个探针以真实 BPF tracing link 附着，脱离该版新增的两个 perf kprobe 生命周期。旧探针仍在，16 靴有限对照支持“本次未再次观测”，不能证明内核故障已根治。两轮中对应的旧正控缺失也独立保留。原代码允许压力登记与 WAIT 事件打点之间发生并发调度，不能根据 8170 ns 推断出现了虚假压力。

最终四份 trace 串口各六条指定边全部通过（单锁待取消 W/H、双锁两案各两条）；其中每靴三次可中断返回均为 `-EINTR`。八个适配开启靴均为 `cancelled=3 cleaned=3 ambiguous=0` 且 map failure=0。四个 trace 靴另有 `lost=0 map_failed=0`；关闭环形事件输出的靴只报告累计值。完整的旧 FIFO 对照有 32 条目标等待；16 个旧 EXT 正控有 560 次同锁 tick 加片，原生 45、PI 515，每次增加 500000 ns。它们均源于普通等待；受控取消本身没有制造正动作。本轮测的是功能及生命周期，不据此比较两内核吞吐或尾延迟。

例如 `formal-03/06-pi-trace` 的双锁取消案，L2=238 持 B（`ffffffff820201e0`），L1=239 持 A（`ffffffff82020200`）并等 B，H=240 等 A。下表取同一靴的单调时钟。

| ns | 锁与对象内的事实 |
|---:|---|
| 3932653630 / 3932673790 | L1 等 B，L2 由 89 提升至 79，直接 donor 是 L1。 |
| 3933977950 / 3933988870 | H 等 A，L1 由 79 提升至 19；3934006960 时 L2 也为 19，B 上直接 donor 仍为 L1。 |
| 3935036260 / 3935238610 | H 收信号后，A 上 L1 恢复为 79，B 上 L2 由 19 回到 79；后一项是同一 L1 的有效优先级改变。 |
| 3935546070 | H 的公开返回为 −4。A 上之前有这一条等待，返回时该等待和调用均已清，A 的实际 owner 仍是 L1。 |
| 3935991530 / 3936025280 | L2 释放 B 时回到 89，L1 的普通调用完成且实际成为 B 的 owner。 |

单锁同有两名捐赠者时，先取消 H 使 L 从 19 回到 W 的 39，再取消 W 回到 79。原生宏关可观察三次真实等待和负返回，夹具没有观察到实际 PI 捐赠。十五个离线变异以预先确认通过的 06-pi-trace 为基础，覆盖错误 donor、后端、owner、撤销者、虚假成功、调用或等待残留、歧义、未知场景、缺失正动作和重复数据等。逐项实际拒绝理由在 `negative-controls.txt`。先前 `negative-02.log` 选中了未满足旧正控的串口，仅作尝试归档。

## 回放和冷启动

在本仓库根目录执行。原始包包含全部 62 份串口（含先导、早期模式和失败）以及元数据。输入包包含四版实际 ELF、实际 rootfs、两镜像完整配置与 System.map、R1 至 R3 的 BPF 对象、夹具和构建身份。逐文件哈希在 `input-hashes.json`。

```bash
e=evidence/proj63/2026-12-07-mutex-interruptible
( cd "$e" && sha256sum -c SHA256SUMS )
work=$(mktemp -d)
tar -xzf "$e/raw.tar.gz" -C "$work"
python3 "$e/history.py" "$work"
python3 tests/proj63/route-stage1/audit.py "$work/formal-03" "$work/replayed"
python3 tests/proj63/route-stage1/check-negative.py "$work/formal-03"
```

使用已归档的最终镜像进行新一轮完整冷启动：

```bash
tar -xzf "$e/inputs.tar.gz" -C "$work"
python3 tests/proj63/route-mutex-interruptible/run.py "$work/new-matrix" \
  "$work/kernels" "$work/frozen/fixed-03.cpio" "$work/tool-03/scx_lockcoop" \
  "$HOME/proj63-vm-stage1"
```

若系统 PATH 可直接找到 QEMU，最后一项仍传现有目录即可。仅重复正常卸载对照时，可按 `lifecycle-03/freeze.json` 中的 16 项顺序调用 `tests/proj63/route-stage1/boot.py`，均用 `--mode on`，两工具各自使用 `prechange.cpio` 或 `fixed-03.cpio`。复验旧早期入口的既有函数与参数见归档 `early-compat.py` 及 `early-original-pi/boot.json`。

本机从源码重新构建的入口如下。原阶段一 WSL 6.18 工具目录提供 vmlinux.h、libbpf、bpftool 与旧 ABI 兼容头；内核底座沿用归档的 route-mutex-action 实验目录。LLVM/GCC 调试信息会记录新输出路径，重新构建的 ELF 内容哈希可能不同。需逐比特原输入时使用上面归档。

```bash
bash tests/proj63/route-mutex-interruptible/build-images.sh \
  "$HOME/proj63-vm-stage1/route-mutex-action-r1" "$work/rebuilt-kernels"
bash tests/proj63/route-stage1/build-tool.sh "$PWD" \
  "$HOME/wsl-sched-ext-6.18.58.1/source/tools/sched_ext" "$work/rebuilt-tool"
```

实现、回放与审查的工具参与见[团队说明](../../../docs/AI辅助开发说明.md#ai-辅助开发)。原 LockCoop/KernAdapt、Linux mutex/rtmutex、七案夹具及原阶段一审计器沿用其已有来源及许可。
