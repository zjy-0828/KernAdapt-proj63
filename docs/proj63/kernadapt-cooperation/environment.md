# 六核协同客体与冻结锁层核验

**阶段二 · 基础环境首轮 10/10 冷启动。这里仅报告对接前的可用性。**

宿主为 WSL2 Ubuntu 22.04，WSL Linux 6.18.58.1，32 个逻辑处理器。QEMU 6.2 使用 `pc,accel=kvm`、`-cpu host`、512 MiB、六个 vCPU、无网络无磁盘。QMP 先在 prelaunch 读取实际 KVM 状态和线程，再把主线程绑到宿主逻辑 CPU0，vCPU0–5 分别绑到 2、4、6、8、10、12。前后保存亲和性与 schedstat，退出前暂停。不能据此推断 Windows 最终物理核或缓存命中。客体 Linux 6.18.0，GCC 11.4.0 Ubuntu 22.04.5，非 PREEMPT_RT，保留 950000 µs 的 RT 运行时限制。

## 哪些东西变了

- `prepare.sh` 对 [Linux 6.18 压缩包、P0 五片和 24 片 F](../../../kernel/patches/latency16/README.md) 校验内容，逐片零模糊应用。先比较 28 个 P0 产物，再以 `selected-core.json` 的 7 个结果覆盖对应预期，检查 [全部 28 项](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/lock-files.sha256)。锁层文件保持 F 字节。测试只向生成树 `kernel/Makefile` 追加 `ka/`，测量和回归对象在 `kernel/ka`，不改 `kernel/locking`。
- [配置增量](../../../tests/proj63/kernadapt-cooperation/scx.config)基于 latency16 tinyconfig。`BPF_SYSCALL/JIT/JIT_ALWAYS_ON` 启用 eBPF 路径，非特权 BPF 默认关。`DEBUG_KERNEL/DWARF4/BTF` 生成客体类型，`SCHED_CLASS_EXT` 允许挂载原调度器。`CGROUPS/CGROUP_SCHED/CGROUP_BPF` 支持资源域。`PERF_EVENTS/KPROBES/FTRACE/FUNCTION_TRACER/DYNAMIC_FTRACE/KPROBE_EVENTS/FTRACE_SYSCALLS/BPF_EVENTS/KALLSYMS_ALL` 支持跟踪、链接和实际调度观察。frame pointer 用于诊断。`NET/UNIX` 支持本地运行库，未配置虚拟网卡。`TMPFS/SHMEM/RD_GZIP/IKCONFIG_PROC/PROC_SYSCTL/SYSCTL` 支持 initramfs、接口和配置回读。`MULTIUSER/POSIX_TIMERS/EPOLL/EVENTFD/SIGNALFD/TIMERFD/MEMBARRIER/RSEQ` 提供加载器和 libc 所需运行环境。
- [Kconfig 全部差异](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/scx.diffconfig)包含依赖自动选中和仅新增可见但未启用的项。`f-config.config` 是在本轮工具链按旧片段生成的对照配置。`diag.config`、`off.config` 是构建实物。诊断构建包含原回归和额外事件采样，测量构建独立链接，关闭诊断事件。宏关闭构建仅挂入公开接口冒烟测试。三者同一锁层。保持测试夹具之外的原 helper 关闭。
- `loader.sh` 从同一 6.18 源树构建 bpftool 与 libbpf，显式读取客体 vmlinux 生成 CO-RE 头文件。`pack.sh` 装入静态 BusyBox、加载器及 ldd 列出的库。首个无夹具镜像的 BTF 供本阶段加载器编译，后续带夹具镜像通过 CO-RE 适配，保留初次 [构建指纹](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/bpf-first.sha256)。后续新动作另测。
- `guest.py` 复用 latency16 的 QMP Monitor 与线程核验。PID 1 检查版本、六核、BTF、调度器初始状态，等待 loader 报告就绪。要求实验开始与结束时为同一进程、同一 enable_seq 和 lockcoop，正常 SIGINT 卸载后 disabled。自检含五条真实 BTF 链接、日志错误和丢失检查。K0 从未加载 SCX。单调 enable_seq 及首尾状态可排除重新挂载，不能度量瞬时内核内部 bypass。

## 证据与判据

[十次冷启动原件](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/boots.tar.xz)含逐靴命令、SHA256、串口、QMP 和线程统计。[逐靴验算](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/environment/gates.txt)可在新目录复查。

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
| s02、s03、s05、s06、s08 | 挂载原 LockCoop 后执行接口回归 | EXT，五靴均正常退出，零丢失与 map 错误 |
| s04、s09 | 五项 PI 宏关闭 | FAIR，三类公开接口与原生 IRQ/BH 回归通过 |

原回归在 /init 之前，在线的 `sanity` 覆盖调用和状态，不声称已在 SCX 下复跑所有争用。真实同锁依赖、可取消场景及主矩阵另有门槛。重建入口按 `kernel.sh diag`、`kernel.sh off`、`loader.sh diag`、`pack.sh`、`python3 -B guest.py 新目录 diag base regress` 顺序执行。仅在隔离客体内挂载。

## 最终输入与编译时类型的区别

[本机验收用输入](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/)留有三份压缩内核、统一 initramfs、实际编译头文件和由最终三份 vmlinux 的 BTF 导出的头文件。`binding.py` 在临时目录只读解析 x86 启动头、gzip 内嵌配置和 newc 结构。它检查 `/init` 与仓库源码一致，并从 `/bin/scx_lockcoop` 的字节偏移 493984 解析唯一的 ELF64 EM_BPF 对象。按节头表计算的大小为 3,508,688 B。三份镜像内嵌的 `.config` 均须与 [qualification](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/qualification/) 逐字节一致。除编译、输入和输出的摘要外，还核对每份正式计划及资格启动记录。此验证不执行归档中的任何二进制。

`qualification/loader.sha256` 首行的编译时 vmlinux 是 e7cee0f1…，最终诊断 vmlinux 是 49b695be…。触发同步断言后又构建了夹具，复用已装入客体测试的统一调度器。为避免把两次构建混为一谈，`inputs/current.sha256` 另列最后的三份 vmlinux 摘要。`bpftool btf dump file … format c` 的 [原始差异](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/diag.diff) 只有 `swap_iocb` 与 `iomap_ops` 两个前置声明换序。测量和宏关内核各自有不同对象集合，靠 BPF CO-RE 在加载时适配。没有声称构建产物跨环境逐字节可重现。新构建生成自己的输入摘要，不与本批合并。

该二进制包仅供本机独立验收。测试内核基于 Linux 6.18 与本仓 GPL 补丁、夹具，cpio 含 BusyBox 和加载器的动态依赖，各自许可不变。尚未授权对外发布，本包不作参赛发布包。将来整理对外版本时应取源码、补丁和构建步骤，逐一核对第三方再分发条件与源码提供义务。
