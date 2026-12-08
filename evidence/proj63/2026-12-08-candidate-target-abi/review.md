# RISC-V 与 LoongArch 对本轮 E 的可部署性

已归档的综合 E 用户 ELF（64bf1dda）为 x86-64 PIE，解释器为 /lib64/ld-linux-x86-64.so.2。route-stage1/build-tool.sh 直接用宿主 gcc，把该宿主工具树的 x86-64 libbpf.a 链进加载器，同时动态依赖 libelf.so.1、libz.so.1、libc.so.6 以及 x86-64 动态加载器。静态链接了 libbpf 不等于静态可执行。现有 E 加载器不能直接复制到 RV64 或 LoongArch64 运行。

BPF 对象为小端 elf64-bpf。现有脚本将 BPF 目标固定为 __TARGET_ARCH_x86、-mcpu=v3，使用 /usr/include/x86_64-linux-gnu 以及原 WSL 构建的 vmlinux.h，另有三项针对 WSL 6.18 的 kfunc 名替换。即使 E 的两个主要慢路程序使用 BTF fentry/fexit，同一对象还含使用 PT_REGS_PARMn/RC 的 kprobe、kretprobe 和 uprobe 等兼容入口。选择性关闭程序不能证明整套构建、链接和 ABI 可移植。fentry/fexit 的上下文与 pt_regs 入口不同，不能把下述寄存器偏移套给 fentry。

**两个 compile-only 检查。** 从同一 Linux 6.18 源码分别用 ARCH=riscv 和 ARCH=loongarch 做 headers_install，用各自的实际导出 UAPI asm/ptrace.h、linux/bpf.h 与项目所用的 libbpf bpf_tracing.h 编译 register-abi.c，使用 clang -target bpfel -mcpu=v3 -D__TARGET_ARCH_riscv 或 -D__TARGET_ARCH_loongarch。不包含任何 vmlinux.h。反汇编记录参数 1/2/返回值在 RV64 为 a0/a1/a0（80/88/80 字节），在 LoongArch64 为 regs[4]/regs[5]/regs[4]（32/40/32 字节）。identity.txt 记录实际输入与输出哈希。该检查仅覆盖普通寄存器访问宏，未编译完整 E，未验证目标内核 BTF、verifier、JIT、attach 或调度动作。

**运行端证据。** 本地 Linux 6.18 的 arch/riscv/net/bpf_jit_comp64.c 与 arch/loongarch/net/bpf_jit.c 均实现 trampoline 准备和 text poke。实际目标内核还须启用并导出相应能力。kernel/Kconfig.preempt 明列 SCHED_CLASS_EXT 依赖 BPF_SYSCALL、BPF_JIT、DEBUG_INFO_BTF。归档的 RV64 writer-gate 镜像关闭 BPF_SYSCALL/KPROBES/FTRACE，开启 DEBUG_INFO_NONE 及 DEBUG_LOCK_ALLOC。三次 R3 QEMU 数据只验证其锁夹具；它没有本轮 typed slowpath，且 lockdep 配置下公开锁入口使用 nested 变体，现有 E 单参数目标不适用。旧 MariaDB RISC-V 数据未验明本轮 ELF/内核身份。此次未发现可归因于综合 E 的 LoongArch64 或 RV64 实际挂载记录。

最小移植工作包括：选真实目标内核与 BTF，配置 sched_ext、BPF、跟踪能力及普通 PI typed helper；核对确实存在的 BTF 函数原型、返回类型、kfunc 和目标 JIT 指令支持。采用对应目标 UAPI/vmlinux.h 与架构宏重编 BPF，可保留在宿主执行的 bpftool 生成 skeleton。用目标 C 编译器、sysroot、目标 libbpf.a 及目标 libelf/libz/libc 重链接用户程序，或在目标机原生构建。随后在目标上检查 link BTF ID、ops 在线、真实等待/捐赠/恢复、取消重试、丢事件以及 attach/detach。当前结论止于架构专属 UAPI 编译与源码核对。
