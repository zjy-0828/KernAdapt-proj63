> 历史快照。以下状态对应早期主线，链接按归档位置调整。现行范围见[本届设计](../../proj63-Linux锁优先级传递.md)。

# KernAdapt-proj63 · Linux 锁优先级传递

本仓库用于 2026 年西北赛区 proj63 的队内开发。赛题要解决优先级反转：低优先级任务持锁时，高优先级任务可能因中优先级任务抢占持锁者而持续等待。目标是让 Linux 的 `mutex`、`rwsem`、`rwlock` 支持优先级继承，并通过内核宏控制该特性。[官方赛题目录](https://os.xtnl.org.cn/#/sList?TYPE=26OS_XB)

**第一轮已完成 LockCoop 源码评估、构建修复和用户态回归。内核锁优先级继承仍待实现。** LockCoop 可以根据观察到的竞争关系调整持锁者时间片和任务的 CPU 放置。要验收优先级继承，还须证明等待者的有效优先级传到了持锁者，在嵌套等待时继续传递，并在依赖解除后正确恢复。[逐项评估、源码行号与复现记录](../proj63/赛题对照与评估.md)

## 在普通 Linux 环境复跑第一轮验证

已在 Ubuntu 22.04、Python 3.10 上验证。准备 Git、GNU Make、C 编译器和 util-linux 的 `taskset`。测试进程需要使用本地回环套接字。有私有库读取权限的队员可执行：

```bash
git clone --branch proj63-local https://github.com/zjy-0828/KernAdapt-proj63.git
cd KernAdapt-proj63
make build
make test
make test-proj63
make demo
```

| 命令 | 如何判断结果 |
| --- | --- |
| `make build` | 检查 Python 语法，在 `build/bin/` 生成 `owner_progress_bench` 和 `flowbench`。 |
| `make test` | 运行控制面冒烟测试，第一轮通过 29 项。 |
| `make test-proj63` | 重新构建负载，检查基准线程实际运行的 CPU、无效参数处理，以及离线汇总是否保留实验配置。 |
| `make demo` | 用合成输入运行控制面，成功时输出 `DEMO PASS`，结果写入 `results/demo/`。 |

## 从哪段代码接手

| 要回答的问题 | 入口与当前证据 |
| --- | --- |
| 怎样知道谁持有 mutex？ | 获取入口记录锁地址，成功返回时记录持锁线程和 CPU，慢路径再用锁地址查找持锁者。见 [BPF 探针](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L2391)。 |
| 读写锁覆盖到什么程度？ | rwsem 的读取、写入、等待和释放已有探针定义；写者可作为单一持锁者。另一路 rwlock 探针对应用户态 pthread 接口，内核 rwlock_t 仍是缺口。见 [rwsem 路径](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L2475) 和[锁类型定义](../../src/lockcoop/src/sched_ext/include/scx/lock_observe.bpf.h#L23)。 |
| 谁决定时间片和 CPU？ | 调度器按竞争信息和预算调整时间片，并结合 CPU 亲和性、空闲状态与排队情况选择放置位置。见[调度回调](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L3783)。 |
| 现有工具测量什么？ | 负载用 pthread mutex 统计等锁时延，监测器观察用户态锁及调度事件。内核三类锁仍需专门的测试夹具。见[基准源码](../../src/lockcoop/benchmarks/owner_progress_bench.c)和[监测器](../../src/lockcoop/tools/owner-progress-monitor)。 |

## 在目标内核上验证

先执行 `scripts/check-lockcoop-env.sh`。它检查运行内核配置、BTF、tracefs 可读性和构建所需源码。本轮 WSL2 的 `CONFIG_SCHED_CLASS_EXT` 已关闭，匹配的 headers 缺少 `tools/sched_ext`。本机已编译监测器；调度器加载、探针命中和原生锁时延对照均待验证。请在隔离 Linux 环境准备匹配的专用内核源码树，构建脚本会向该树复制文件。加载命令和运行中核验步骤见[评估文档](../proj63/赛题对照与评估.md)。

下一阶段建议先由队员与导师确定内核版本、调度类和多读者语义，再验收一个内核 mutex 原型：

1. 固定到同一 CPU，编排低优先级任务先持锁、高优先级任务等待、中优先级任务干扰，记录持锁者的有效优先级变化和高优先级任务的等锁时间。
2. 用两把锁验证优先级沿阻塞链逐跳传递；构造两个不同优先级的等待者，逐个撤销，核对持锁者先降到剩余捐赠值，再恢复基础优先级。
3. 在相同负载和 CPU 配置下，交错运行内核宏关闭与开启两组实验，报告样本数、p50、p95、p99、最大值与超时次数。

## 来源、许可与协作范围

默认分支为 `proj63-local`。快照来自完整本地开发提交 `03f5bb0f9654134074adbb26fbb2ac8b740de89e`，保留基线 `d94c66c28c36688b66a429126b2e186f8277fe28` 的 Python 3.10 兼容修复。为便于队内分发，协作历史从独立根提交开始；原提交历史、实验原始资料、论文及演示附件保存在完整本地仓库。[KernAdapt 上游](https://gitcode.com/qq_51183872/KernAdapt)

原作者署名和引用信息见 [CITATION.cff](../../CITATION.cff)。使用各组件时请核对源文件的 SPDX 声明、[根许可证](../../LICENSE)及[组件许可证](../licenses/)。本轮 AI 辅助范围记于[评估文档](../proj63/赛题对照与评估.md)。队员负责核心实现与正式提交；正式比赛库的公开要求、技术报告中的来源及 AI 使用披露按[本届赛区章程](https://gitlab.eduxiji.net/csc1/csc-os/os2026-regional/os2026-northwest)执行。
