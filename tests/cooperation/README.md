# 严格 lockdep 下的 LockCoop 在线试验

原 clean C 镜像 SHA256 为 f90c8c271985e9b54934d96a704b55b98408bbdaedabd2058162944bd0c2861b，正式候选为 7383e04e94a36bbc971a348f2aa699090ee1add55c0348e6c9ac45858ce4065b。两者共享本包的 loader、动态库和独立观察器。

在仓库根执行，输出目录须为新路径。

    python3 tests/cooperation/run-clean-c.py lifecycle --kernel /path/to/bzImage --output /tmp/lifecycle-01
    python3 tests/cooperation/run-clean-c.py workload --kernel /path/to/bzImage --output /tmp/workload-01
    python3 tests/cooperation/validate-reader-workload.py evidence/log/cooperation/current-c-workload.serial
    python3 tests/cooperation/validate-lifecycle.py --serial evidence/log/cooperation/current-c-lifecycle.serial
    python3 tests/cooperation/validate-lifecycle.py --synthetic

主机需 Python 3 和 x86 QEMU/SeaBIOS。可通过 --qemu、--qemu-data、--bios 选择安装位置。打包的 WSL QEMU 还需 LD_LIBRARY_PATH 指向其 usr/lib/x86_64-linux-gnu，QEMU_MODULE_DIR 指向该目录下的 qemu。六个 guest vCPU 共用单线程 TCG，专用于功能验证。输出目录保存内核与 initrd SHA256、完整 argv、主机退出码、原始串口和审计结果。

## 构建与兼容性

build-clean-c-loader.sh 使用已有 clean-C BTF 生成的 vmlinux.h、项目 sched_ext 头文件、bpftool 和 libbpf.a。参数依次为项目根、Linux 6.18 源码根、包含 include 的 sched_ext 输入目录、已有 sched_ext build 目录、新输出目录。常规源码构建默认走原 kprobe 分支。此专用构建脚本传入 -DLOCKCOOP_LOCKDEP_PROBES，改选 fentry/fexit mutex_lock_nested。传入环境 LOCKCOOP_PROBE_ABI=legacy 可用该脚本编译原入口。两种编译结果的目标 ELF 节见 evidence/log/cooperation 下的 sections 记录。[普通 mutex 的四模式试验](README-legacy-matrix.md)使用新编译的 legacy loader 与历史内核冷启，单列场景和启动记录。

在 6.18 mutex.c 中，32 对应进入睡眠的 MUTEX，33 对应 MUTEX|SPIN。适配只收取前者。rwsem.c 普通睡眠 READ 和 WRITE 分别为 2、4。RT|READ、rtmutex 竞争及其他组合进入独立 PI 观察器的身份核对。原始 begin 可能重复，通用计数不能直接代表唯一等待关系。下列 PI 窗口以锁对象、guard、owner、waiter、内核阶段和时间共同匹配。

## 两种通过条件

普通生命周期沿用原始监督器和判据，只更新 loader 内容摘要。严格核对同一 PID 和启动时刻、两次 enabled/seq1、SIGINT、退出 0、正常注销、disabled/seq1、lockdep=1 及无异常。完整测试保留 full profile、用户空间同步探针和调度动作。

独立 workload 客体运行 rwsem 后端观察器和同一内建的双/三读者夹具。每例两名登记读者各自产生一次等待、120→19 捐赠和 19→120 恢复，写者回收，两例分别恢复 2/3 名读者，原锁可重新获取。第三名溢出读者保持匿名。逐对象审计拒绝任一捐赠窗口内针对同一 owner/sem 的额外 slice。正式 C 第一例中 owner 181 在 15488539367 ns 得到一次 500000 ns 加片，15490187157 ns 开始捐赠，15494701037 ns 恢复。环形缓冲 lost、failed 和 pressure_fault 均为零。这个冻结镜像只提供不可中断的 reader 测试接口，因而本报告中的取消项单列为未验证。

## 失败证据

original-clean-c.serial 记录最初普通 mutex_lock 的 ENOENT。candidate-kprobe.serial 保存尝试 kretprobe 后出现的 NULL RIP。candidate-fentry.serial 记录缺 tracefs，candidate-tracefs.serial 记录找不到 liblockcoop_sync.so。workload-typed-only.serial 说明旧 typed API 不覆盖新 reader 接口的内联 rwsem，实际捐赠观察为零。workload-rwsem-mttcg.serial 保存多线程 TCG 中的挂载期 panic；仅单线程 TCG 通过了当前真实负载，未证明多线程 TCG 下的稳定性。这两批 clean C 试验均未评估性能、取消路径和完整四模式矩阵。独立的[诊断取消](README-cancel-online.md)和[显式等待原型](../../evidence/log/cooperation-cancel-v2/README.md)按各自镜像分别计数。
