# DAYU200：OpenHarmony 与 LockCoop 适配及运行手册

[项目首页](../README.md) · [OpenHarmony 接入设计](openharmony.md) · [数据库性能数据](../tests/lockcoop/openharmony-rk3568/) · [环境记录](部署信息记录表.md)

本手册面向 DAYU200（RK3568）开发板，系统为 OpenHarmony 6.0.0.1，适配内核为 **Linux 6.17**，通过该内核内置的 **sched_ext** 接口加载调度器。数据库负载采用 MariaDB 与 Sysbench。

| 项目 | 配置 |
| --- | --- |
| 板卡 | 润和 HiHope HH-SCDAYU200（RK3568） |
| 处理器 | ARM64，4 核 Cortex-A55，最高 2.0 GHz |
| 内存与存储 | 2 GB LPDDR4，32 GB eMMC |
| 系统与内核 | OpenHarmony 6.0.0.1 Release，适配 Linux 6.17 |
| 调度器接入 | Linux 6.17 内置 sched_ext，配套 BPF、BTF 与同步事件采集 |
| 数据库实验 | 4 / 8 / 16 客户端，8 种调度器，每点 10 轮，预热 10 s、测量 60 s |

环境信息依据项目适配说明与逐轮工作簿整理；下文为构建和运行流程。实际内核提交、补丁、构建版本与运行日志应随具体实验保存。Linux 6.17 是此处采用的适配内核，不能视为 OpenHarmony 6.0.0.1 官方镜像的默认内核。

## 1. 准备开发环境

准备开发板、电源、串口连接线、USB OTG 连接线和 Linux 编译主机。安装源码管理工具、OpenHarmony 构建依赖、交叉编译工具链、Clang、LLVM、pahole，以及 BPF 用户态组件所需的构建依赖。

连接开发板串口和 USB OTG，验证串口输出、HDC 连接及烧录功能。保存官方系统镜像、分区配置和烧录工具。

在开发板执行以下命令，记录基础环境。

```bash
uname -a
cat /proc/version
cat /proc/cpuinfo
cat /proc/meminfo
cat /sys/devices/system/cpu/online
cat /proc/mounts
```

导出原始内核配置。

```bash
zcat /proc/config.gz > /data/local/tmp/kernel-original.config
```

在编译主机取回配置文件。

```bash
hdc file recv /data/local/tmp/kernel-original.config .
```

硬件记录包含板卡型号、板卡版本、内存容量、存储型号与容量、供电方式和散热方式。

## 2. 获取并构建 OpenHarmony

获取 OpenHarmony 6.0.0.1 源码，固定各仓库提交版本。

```bash
repo init \
  -u https://gitcode.com/openharmony/manifest.git \
  -b refs/tags/OpenHarmony-v6.0.0.1-Release \
  --no-repo-verify

repo sync -c
repo forall -c 'git lfs pull'
repo manifest -r -o manifest-rk3568-6.0.0.1.xml
```

下载预编译工具并构建 RK3568 产品。

```bash
bash build/prebuilts_download.sh
./build.sh --product-name rk3568 --ccache
```

将生成的系统镜像烧录至开发板，检查串口启动日志、HDC、网络、存储及系统服务。

保存构建日志、源码清单和对应镜像文件。

## 3. 接入 Linux 6.17 内核源码

以 Linux 6.17 为内核基线，迁移 RK3568 板级支持和 OpenHarmony 内核扩展。

检查并调整以下构建入口。

| 文件或目录 | 修改内容 |
|---|---|
| `device/board/hihope/rk3568/kernel/BUILD.gn` | 内核构建任务、源码依赖和参数 |
| `device/board/hihope/rk3568/kernel/build_kernel.sh` | 源码路径、补丁路径、配置合并和编译命令 |
| `kernel/linux/` | Linux 6.17 源码接入 |
| `kernel/linux/patches/` | Linux 6.17 对应板级及系统补丁 |
| `kernel/linux/config/` | Linux 6.17 对应产品配置 |
| `out/rk3568/packages/phone/images` | 镜像输出检查 |

将修改保存在受版本管理的源码、配置和补丁目录中。构建脚本从这些目录生成临时构建树。

固定 Linux 内核提交，并在内核版本后缀中加入适配标识，使开发板运行版本能够对应到源码和构建产物。

## 4. 迁移板级驱动和系统支持

按启动依赖顺序迁移以下组件。

| 组件 | 适配内容 | 验证要求 |
|---|---|---|
| 启动链 | 内核加载、启动参数、DTB 和分区格式 | 串口输出完整启动日志 |
| 设备树 | 内存、保留内存、中断、串口及外设节点 | 设备节点正确解析 |
| CPU 子系统 | PSCI、SMP、时钟、复位和电源域 | 四个 CPU 在线 |
| 存储 | eMMC、SD、分区和文件系统 | 系统及数据分区正常挂载 |
| 网络 | 控制器、PHY 和网络配置 | 网络收发正常 |
| USB | 控制器、设备模式及 HDC 通道 | 主机能够连接开发板 |
| OpenHarmony 支持 | Binder、HDF、SELinux、命名空间和 cgroup | 系统服务正常运行 |
| 性能管理 | CPUFreq、调频器和温控 | 频率调节与温度采集正常 |

先完成串口输出、根文件系统挂载和用户空间启动，再逐项验证网络、USB 和其他设备。

迁移原有调度相关扩展时，检查任务入队、出队、CPU 选择、任务迁移及统计更新路径，处理其与 `sched_ext` 的接口关系。

使用目标内核源码和配置重新编译外部模块，核对模块版本及导出符号。

## 5. 配置内核功能

使用 ARM64 内核配置，保留 ARM32 用户空间兼容支持。在最终内核配置中启用以下选项。

```text
CONFIG_COMPAT=y
CONFIG_BPF=y
CONFIG_BPF_SYSCALL=y
CONFIG_BPF_JIT=y
CONFIG_DEBUG_INFO_BTF=y
CONFIG_SCHED_CLASS_EXT=y
CONFIG_IKCONFIG=y
CONFIG_IKCONFIG_PROC=y
```

关闭 `CONFIG_DEBUG_INFO_NONE`，启用工具链支持的 DWARF 调试信息格式，并配置 BTF 生成工具。

根据 LockCoop 使用的探针类型，启用相关追踪能力。

```text
CONFIG_BPF_EVENTS=y
CONFIG_PERF_EVENTS=y
CONFIG_KPROBES=y
CONFIG_KPROBE_EVENTS=y
CONFIG_UPROBES=y
CONFIG_UPROBE_EVENTS=y
CONFIG_FTRACE=y
```

完成配置合并和依赖解析后，检查最终 `.config`。保留包含 BTF 的 `vmlinux`，供 BPF 类型生成和调试使用。

## 6. 构建、打包和烧录

通过 RK3568 构建流程生成内核 `Image`、DTB 和模块，并打包生成 `boot_linux.img`。

检查启动分区中的文件及引用关系。

```text
/extlinux/extlinux.conf
/extlinux/Image
/extlinux/toybrick.dtb
```

核对 `extlinux.conf` 中的内核路径、设备树路径和根文件系统参数。将配套模块及启动所需文件纳入对应镜像。

烧录完成后，在开发板执行以下检查。

```bash
uname -a
cat /sys/devices/system/cpu/online
test -r /sys/kernel/btf/vmlinux
cat /sys/kernel/sched_ext/state
dmesg
```

启动验收要求如下。

- 内核版本对应本次构建。
- 四个 CPU 均在线。
- `/sys/kernel/btf/vmlinux` 可读。
- `/sys/kernel/sched_ext/state` 存在。
- 未加载调度器时，`sched_ext` 状态为 `disabled`。
- HDC、网络、数据分区和系统服务正常。
- 数据库能够启动并执行读写负载。

## 7. 编译调度器及用户态依赖

在本项目仓库根目录操作。

准备与运行内核匹配的专用 Linux 工作树，包含 `tools/sched_ext`、`tools/lib/bpf` 及所需生成文件。在编译环境与目标用户空间 ABI 一致时，可使用现有入口：

```bash
KERNEL_SRC=/path/to/matching-linux-tree ./scripts/build-kernel.sh
```

该入口复制项目调度器源码并调用内核工具树的 Makefile。**跨架构编译还需要分别配置 BPF 目标、目标用户态编译器、sysroot 和依赖库；仅设置 KERNEL_SRC 不足以完成这一步。**

当前脚本的同步库编译行使用 `${HOSTCC:-cc}`。在 x86 主机为 ARM 开发板交叉编译时，应单独使用目标编译器生成 `liblockcoop_sync.so`；不要把主机工具的编译器统一改成目标编译器。以下片段仅说明同步库的目标编译方式，三个变量需指向已经准备好的工具和工作树：

```bash
"${TARGET_CC:?set the target C compiler}" \
  --sysroot="${TARGET_SYSROOT:?set the target sysroot}" \
  -O2 -g -fPIC -shared -Wall -Werror \
  -I"${KERNEL_SRC:?set the matching kernel tree}/tools/sched_ext/include" \
  src/lockcoop/src/sched_ext/lockcoop_user_sync.c \
  -o liblockcoop_sync.so
```

调度器加载器、同步库和数据库还需分别确认 ELF 架构、动态链接器与依赖库。

各类产物的编译要求如下。

| 产物 | 编译要求 |
|---|---|
| BPF 程序 | 使用 Clang BPF 后端，匹配 ARM64 内核及其类型定义 |
| 调度器加载器 | 匹配开发板用户空间 ABI 和动态链接器 |
| `libbpf`、`libelf` 等依赖 | 与加载器采用一致的 ABI |
| 用户同步标注库 | 与调用该库的数据库或基准程序采用一致的 ABI |
| 构建期间执行的工具 | 使用主机编译器 |

分别设置 BPF 程序的内核目标架构和加载器的用户空间架构。使用 ARM64 加载器时，部署对应的 ARM64 动态链接器和依赖库。

检查生成的 ELF 文件。

```bash
file scx_simple
file scx_lockcoop
readelf -h scx_lockcoop
readelf -l scx_lockcoop
readelf -d scx_lockcoop
```

将调度器、依赖库和测试程序部署到开发板，配置执行权限及库搜索路径。

## 8. 验证 sched_ext 调度器生命周期

在具有所需权限的开发板 shell 中启动 `scx_simple`。

```bash
./scx_simple
```

在另一个 shell 中检查状态。

```bash
cat /sys/kernel/sched_ext/state
cat /sys/kernel/sched_ext/root/ops
```

确认状态为 `enabled`，当前调度器名称与加载程序一致。

运行 CPU 压力负载和短时数据库负载，检查系统响应、负载完成情况及内核日志。

终止调度器后再次检查状态。

```bash
cat /sys/kernel/sched_ext/state
```

确认状态恢复为 `disabled`，系统进程和数据库继续运行。分别保存加载、运行、正常退出及异常退出的日志。

## 9. 接入 LockCoop 事件采集与策略

先检查最小调度器加载与退出。

```bash
./scx_lockcoop \
  --sync-path-profile none \
  --no-user-probes \
  --sensor-only \
  -O -1
```

`--sync-path-profile none` 关闭锁事件采集路径，`--no-user-probes` 关闭用户探针，`--sensor-only` 禁用 LockNest / LockBoost 动作。这个组合用于检查基础加载与退出，不用于观察锁事件计数。

OpenHarmony 的 musl 锁布局需要单独适配。使用 `-O -1` 关闭基于原有 owner 偏移的读取路径。

随后启用 futex 事件采集，先保留只观测状态：

```bash
./scx_lockcoop \
  --sync-path-profile futex \
  --no-user-probes \
  --sensor-only \
  -O -1
```

运行同步竞争负载，核对等待、唤醒与调度事件的计数。采集符合预期后，移除 `--sensor-only`，关闭 Boost，单独观察 LockNest：

```bash
./scx_lockcoop \
  --sync-path-profile futex \
  --no-user-probes \
  -O -1 \
  --boost-profile none
```

检查 futex 等待、唤醒与调度事件的关联，并验证 LockNest 路径。

用户同步标注接口见 [lockcoop_user_sync.h](../src/lockcoop/src/sched_ext/include/scx/lockcoop_user_sync.h)，包含 spin / CAS 的 wait、acquired、release 函数。结合调用点记录同步对象、持锁者和等待线程，处理线程退出、等待超时及对象复用时的状态清理。

启用用户标注探针时，使用 `--sync-path-profile full`，移除 `--no-user-probes`，并用 `--user-sync-lib` 指定目标同步库；pthread rwlock 探针所用库由 `--pthread-rwlock-lib` 指定。库路径、符号和 ABI 必须对应实际部署程序。`futex` 配置会关闭用户探针，不能直接用该配置评价依赖用户标注的完整策略。

按照以下顺序验证完整策略。

1. 核对 owner 和 waiter 的识别结果。
2. 检查证据有效性和过期状态清理。
3. 启用受预算限制的 LockBoost。
4. 检查 boost 触发、预算消耗和撤销。
5. 合并 LockNest 与 LockBoost，运行完整 LockCoop。
6. 检查长时间运行下的公平性、尾延迟和退出恢复。

使用 `--switch-partial` 时，将目标线程显式切换到 `SCHED_EXT`。使用 `--evidence-scope` 配置证据采集范围。

将微基准中的 CPU relax 实现按架构分支处理，ARM64 分支使用对应指令，然后重新编译同步竞争微基准。

## 10. 部署 MariaDB 与 Sysbench

编译并部署与用户空间 ABI 一致的 MariaDB、Sysbench 及依赖库。

调整现有 OLTP 脚本中的服务管理、权限、调度器路径、数据库路径和日志路径。

| 项目 | 配置要求 |
|---|---|
| 数据库生命周期 | 使用开发板服务管理接口或直接管理数据库进程 |
| 执行权限 | 为调度器加载、日志采集和数据库操作配置所需权限 |
| 调度器目录 | 指向开发板实际部署目录 |
| 数据目录 | 使用具有足够容量的可写数据分区 |
| 日志目录 | 按测试批次和执行编号分目录保存 |
| 性能采集工具 | 使用目标架构版本并核对事件支持情况 |

建立 16 张表，每表 100 万行，配置 128 MiB buffer pool。完成数据装载后，核对表数量、行数、磁盘占用和数据库运行状态。

固定 MariaDB 配置、Sysbench workload、连接方式及数据集。通过备份恢复或统一初始化流程，使各次测试从一致的数据库状态开始。

## 11. 执行性能测试

全部调度器使用相同的适配内核、数据库配置、数据集和运行环境。默认调度器组在退出 `sched_ext` 加载器后执行。

| 测试项目 | 参数 |
|---|---|
| 并发数 | 4、8、16 |
| 每个调度器每档重复次数 | 10 次 |
| 每次预热时间 | 10 秒 |
| 每次正式测量时间 | 60 秒 |
| 调度器数量 | 8 个 |
| 正式测量总次数 | 240 次 |

测试对象包含默认调度器、`scx_simple`、LockCoop、LockBoost、LockNest、`scx_nest`、`scx_lcas` 和 `scx_cfl`。固定各调度器的源码提交、编译参数和启动命令，核对消融组实际启用的功能。

每次测试按以下顺序执行。

1. 恢复统一的数据库初始状态。
2. 检查后台进程、温度、频率和存储状态。
3. 启动目标调度器并核对加载状态。
4. 执行 10 秒预热。
5. 执行 60 秒正式测量。
6. 保存数据库、调度器、内核及 Sysbench 日志。
7. 停止调度器并检查系统恢复状态。
8. 汇总本次结果，进入下一次执行。

实验流程要求在每个并发档位内交替执行不同调度器，保存完整执行顺序。统一调频配置、CPU 亲和性、供电和散热条件，逐轮采集 CPU 频率与温度。

## 12. 保存逐轮结果与实验产物

每次执行建立独立目录。

```text
run-001/
  environment.txt
  command.txt
  scheduler.stdout.log
  scheduler.stderr.log
  sysbench-warmup.log
  sysbench-measure.log
  database.log
  kernel.log
  cpu-frequency.csv
  temperature.csv
  result.json
```

逐轮结果表包含以下字段。

| 类别 | 字段 |
|---|---|
| 执行标识 | 批次、执行编号、调度器、并发数、轮次 |
| 时间 | 开始时间、结束时间、预热时长、测量时长 |
| 吞吐 | 事务数、查询数、TPS、QPS |
| 延迟 | 平均延迟、配置的延迟分位数、最大延迟 |
| 正确性 | 错误数、重连数、退出状态 |
| 运行状态 | CPU 频率、温度、调度器状态 |
| 文件关联 | 配置路径、命令路径、原始日志路径 |

需要多个延迟分位数时，采集延迟分布并统一计算。失败执行保留原始日志和状态，补跑使用新的执行编号。

归档硬件信息、OpenHarmony manifest、内核提交、完整内核配置、板级补丁、编译工具版本、镜像及其构建记录、调度器源码版本、数据库配置、测试脚本和全部逐轮日志。

## 13. 现有记录与结果解释

[性能目录](../tests/lockcoop/openharmony-rk3568/)保留原工作簿、240 条逐轮 CSV、24 组汇总与环境信息。吞吐按每档 10 轮取均值；P95 先逐轮计算，再对各轮 P95 取均值。图中的鸿蒙误差线为样本标准差。

原工作簿每轮记录 3–26 次“忽略错误”，退出码均为 0；目前未附具体错误类型、重试方式及原始日志。解释结果时应保留这些计数，不能把正常退出等同于每笔事务成功。手册中的日志目录与采集步骤说明保存方法，不代表这些文件已经随工作簿提供。

Linux 6.17 及内置 sched_ext 的接入方式由适配说明补充；准确的源码提交、最终配置、完整策略启动命令、实验日期和日志位置仍以实际归档为准。
