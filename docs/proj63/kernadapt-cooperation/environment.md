# 六核协同客体与冻结锁层核验

最初的客体环境检查通过 10 次冷启动。之后的[功能验证](qualification.md)和[正式对照](README.md)各自使用独立数据。运行软件的文件、源码包和许可见[客体构建输入](inputs.md)。

宿主为 WSL2 Ubuntu 22.04，WSL Linux 6.18.58.1，32 个逻辑处理器。QEMU 6.2 使用 `pc,accel=kvm`、`-cpu host`、512 MiB、六个 vCPU、无网络无磁盘。QMP 先在 prelaunch 读取实际 KVM 状态和线程，再把主线程绑到宿主逻辑 CPU0，vCPU0–5 分别绑到 2、4、6、8、10、12。前后保存亲和性与 schedstat，退出前暂停。不能据此推断 Windows 最终物理核或缓存命中。客体 Linux 6.18.0，GCC 11.4.0 Ubuntu 22.04.5，非 PREEMPT_RT，保留 950000 µs 的 RT 运行时限制。

### 哪些资源做了隔离

修订版按计划串行运行客体，正式采样期间不同时构建内核或运行另一组虚拟机。文档整理、文件检索和阶段性统计等辅助命令在 WSL 侧用 `taskset` 指定逻辑 CPU 16，避开上述七个线程。Windows 环境仍在使用，也有文件访问和远端版本核对。绑定线程不能隔离共享内存带宽、缓存、宿主 I/O、系统中断或上层调度。没有 Windows 物理核独占或全程系统负载追踪的证据。

每次启动保留原始起止时间、固定线程的前后运行统计和读钟对照。所有慢请求、后台长间隔与预检波动都参与原定统计，未按事后归因剔除。不同时间来源的偏差见[时钟核验](replay.md#四种时间各自回答的问题)。物理机复验应另起一批，单独控制核拓扑、同胞线程和其他作业。

## 与锁层时延实验的配置差异

- `prepare.sh` 对 [Linux 6.18 压缩包、P0 五片和 24 片 F](../../../kernel/patches/latency16/README.md) 校验内容，逐片零模糊应用。先比较 28 个 P0 产物，再以 `selected-core.json` 的 7 个结果覆盖对应预期，检查 [全部 28 项](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/lock-files.sha256)。锁层文件保持 F 字节。测试只向生成树 `kernel/Makefile` 追加 `ka/`，测量和回归对象在 `kernel/ka`，不改 `kernel/locking`。
- [配置增量](../../../tests/proj63/kernadapt-cooperation/scx.config)基于 latency16 tinyconfig。`BPF_SYSCALL/JIT/JIT_ALWAYS_ON` 启用 eBPF 路径，非特权 BPF 默认关。`DEBUG_KERNEL/DWARF4/BTF` 生成客体类型，`SCHED_CLASS_EXT` 允许挂载原调度器。`CGROUPS/CGROUP_SCHED/CGROUP_BPF` 支持资源域。`PERF_EVENTS/KPROBES/FTRACE/FUNCTION_TRACER/DYNAMIC_FTRACE/KPROBE_EVENTS/FTRACE_SYSCALLS/BPF_EVENTS/KALLSYMS_ALL` 支持跟踪、链接和实际调度观察。frame pointer 用于诊断。`NET/UNIX` 支持本地运行库，未配置虚拟网卡。`TMPFS/SHMEM/RD_GZIP/IKCONFIG_PROC/PROC_SYSCTL/SYSCTL` 支持 initramfs、接口和配置回读。`MULTIUSER/POSIX_TIMERS/EPOLL/EVENTFD/SIGNALFD/TIMERFD/MEMBARRIER/RSEQ` 提供加载器和 libc 所需运行环境。
- [Kconfig 全部差异](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/scx.diffconfig)包含依赖自动选中和仅新增可见但未启用的项。`f-config.config` 是在本轮工具链按旧片段生成的对照配置。`diag.config`、`off.config` 是构建实物。诊断构建包含原回归和额外事件采样，测量构建独立链接，关闭诊断事件。宏关闭构建仅挂入公开接口冒烟测试。三者同一锁层。保持测试夹具之外的原 helper 关闭。
- `loader.sh` 从同一 6.18 源树构建 bpftool 与 libbpf，显式读取客体 vmlinux 生成 CO-RE 头文件。`pack.sh` 装入静态 BusyBox、加载器及 ldd 列出的库。首个无夹具镜像的 BTF 供本阶段加载器编译，后续带夹具镜像通过 CO-RE 适配，保留初次 [构建指纹](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/bpf-first.sha256)。后续新动作另测。
- `guest.py` 复用 latency16 的 QMP Monitor 与线程核验。PID 1 检查版本、六核、BTF、调度器初始状态，等待 loader 报告就绪。要求实验开始与结束时为同一进程、同一 enable_seq 和 lockcoop，正常 SIGINT 卸载后 disabled。自检含五条真实 BTF 链接、日志错误和丢失检查。K0 从未加载 SCX。单调 enable_seq 及首尾状态可排除重新挂载，不能度量瞬时内核内部 bypass。

## 证据与判据

[十次冷启动原件](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/environment/boots.tar.xz)含每次启动的命令、SHA-256、串口、QMP 和线程统计。[逐次启动核验](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/gates.txt)可在新目录复查。

~~~bash
t=tests/proj63/kernadapt-cooperation
e=evidence/proj63/2026-12-18-kernadapt-cooperation/environment
w=$(mktemp -d)
tar xf "$e/boots.tar.xz" -C "$w"
python3 -B "$t/receipt.py" "$w"/{life01,s0?} | diff - "$e/gates.txt"
~~~

| 启动 | 验证点 | 结果 |
|---|---|---|
| life01 | 原加载器、原 PI 观察器加载与退出 | 正常链接并注销，lost=map_failed=0 |
| s01、s02、s05、s06 | 原 regress、chain_check、guard、assist_check 在 late_initcall 阶段按原断言执行 | 四组 PASS 各 4 次，辅助服务只在原专门回归显式启停，结束时已停 |
| s01、s07 | 开五项 PI，未加载调度器 | FAIR，256 轮接口、降级、IRQ/BH 恢复均通过 |
| s02、s03、s05、s06、s08 | 挂载原 LockCoop 后执行接口回归 | EXT，五次启动均正常退出，零丢失与 map 错误 |
| s04、s09 | 五项 PI 宏关闭 | FAIR，三类公开接口与原生 IRQ/BH 回归通过 |

原回归在 /init 之前，在线的 `sanity` 覆盖调用和状态，不声称已在 SCX 下复跑所有争用。真实同锁依赖、可取消场景及主矩阵另有门槛。重建入口按 `kernel.sh diag`、`kernel.sh off`、`loader.sh diag`、`pack.sh`、`python3 -B guest.py 新目录 diag base regress` 顺序执行。仅在隔离客体内挂载。

## 如何核对受测映像

诊断、测量和五项宏关闭的内核分别以 `daf32cab`、`e823854e`、`7c58eebc` 开头。两轮共用这三个内核，原始字节只在[首轮映像](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/inputs/)保留一份。该归档中的 `guest.cpio` 仅对应已停用的首轮。修订版从[本轮输入](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/)另取 `guest.cpio.gz`，解压后 SHA-256 以 `448095ed` 开头。[完整指纹](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/current.sha256)同时列出三个 vmlinux、三个 bzImage、编译头、压缩前的 initramfs、加载器与 BPF 对象。

[独立解析器](../../../tests/proj63/kernadapt-cooperation/binding.py) 只读取字节。它核对 x86 启动头、压缩映像内嵌配置、newc、PID 1 脚本与源码。在加载器 `/bin/scx_lockcoop` 的字节偏移 494208 有唯一的 ELF64 EM_BPF 对象，按节头表得 3,536,176 字节。BPF SHA-256 为 `a78131f6c468af86b9efedac3a262550df91feb0ef248624dbb9e415535af5aa`。实际加载器指纹、三份完整配置、资格验证和先导摘要见[资格归档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/qualification/)。

本轮编译和诊断都用 `49b695be` 开头的 vmlinux。诊断 BTF 导出的头文件与实际编译头逐字节一致。测量和宏关闭镜像各自有不同对象集合，加载时由 CO-RE 适配。首轮曾重编诊断夹具并复用先前的调度器，两个前置声明的次序[有差异](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/inputs/diag.diff)，由首轮解析器核对。复测时使用新实例的摘要，不假设跨机器编译产物逐字节相同。

归档仅用于核对这组实验。内核基于 Linux 6.18、本仓补丁与测试夹具，initramfs 还含 BusyBox 和加载器所依赖的动态库。第三方来源及许可各自保留。重新运行从源码构建，脚本不会把归档文件装到宿主。对外发布或另作可执行包前，应独立核对相关组件版本、许可证与所需的配套源码。
