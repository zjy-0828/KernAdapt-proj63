# KernAdapt-PI

新疆大学 **-xju- 队** · 2026 年操作系统设计赛西北区域赛 · Proj63「Linux 锁优先级传递」

高优先级任务等锁时，持锁者可能还在等另一把锁。KernAdapt-PI 将 Linux 6.18 的**优先级继承**（PI）与 **LockCoop 调度**结合，让优先级沿等待链传到末端持锁者，并在锁交接时为接锁者选择 CPU。

**[作品文档](proj63-Linux锁优先级传递.md)**　/　**[演示 PPT](docs/演示/KernAdapt-竞赛演示.pptx)**　/　**演示视频（百度网盘待补）**

## 实现内容

| 功能 | 关键行为与验证结果 |
| --- | --- |
| [三类锁](kernel/README.md) | 为 mutex、rwsem 和显式线程态 rwlock 接入 PI。线程态接口只用于可睡眠的调用点，保留原生自旋路径。 |
| [跨锁传递与撤销](proj63-Linux锁优先级传递.md#sec11) | 验证 mutex 与 rwsem 写锁的两个传递方向。高优先级任务取消等待后，末端持锁者的内核优先级从 19 恢复到 59，交接后回到 89。 |
| [共享读者](docs/proj63/stage3/final.md#算法与采用条件) | 写者可依次向最多两名登记读者传递优先级。匿名读者也计入总数，写者须等所有读者退出。 |
| [写者预约 Q](docs/proj63/stage3/final.md#两轮同期四臂实验) | 低优先级写者未获服务的窗口占比从 **39/128**（双槽对照 R）降至 **0/128**（Q）。4 ms 是预约老化阈值，实际等待可能更长。 |
| [LockCoop 调度](docs/proj63/kernadapt-cooperation/qualification.md) | 通过 eBPF 核对同一把锁的持有者与等待者。LockBoost 在预算内给符合条件的普通持锁者追加时间片，LockNest 在允许的 CPU 中为接锁者选核。 |
| [自适应策略](docs/proj63/kernadapt-cooperation/continuous.md) | 宿主控制器按负载选择策略。若等待时延改善不足或后台开销过高，控制器在下一次启动时恢复默认策略。 |
| [配置与稳定性](docs/proj63/stage3/final.md#功能与工程复核) | x86-64 QEMU/KVM 下，12 种可达 PI 配置 × 4 种调试状态，**48/48** 通过。联合调试内核单次启动完成 **153,063 轮**验证。 |

## 总体架构

![宿主控制器按批次选择策略。客体 Linux 锁层负责优先级传递和撤销，LockCoop 核验同锁关系后加片或选核。](img/architecture/proj63.svg)

在[一次双锁交接](docs/proj63/kernadapt-cooperation/qualification.md)中，X 持有锁 B，正在等 L 释放锁 A。高优先级任务 H 申请 B 后，内核沿 **H → X → L** 传递优先级。H 取消等待时，内核撤销来自 H 的捐赠，X 仍在等 L。随后，LockBoost 为 L 追加了 1.8 ms 的可用时间片。L 释放 A 后，X 在 vCPU 1 上恢复运行并取得 A。

## 与 Linux 原生锁的时延对比

在 x86-64 QEMU/KVM 客体中关闭 `sched_ext`，测量高优先级线程从**请求锁到获得锁**的等待时间。经典优先级反转场景下，mutex 等待时间的 P99 从 **14.68 ms 降至 4.29 ms**。点击场景名可查看对应记录。

| 锁类型 | 竞争场景 | Linux 6.18 P99（µs） | KernAdapt P99（µs） | 等待时延降幅 |
|---|---|---:|---:|---:|
| mutex | [经典优先级反转](evidence/proj63/2026-12-16-latency/acceptance/case-1.png) | 14,677.31 | 4,287.57 | **70.68%** |
| mutex | [多等待者竞争](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) | 8,272.94 | 4,181.07 | **49.54%** |
| mutex | [双锁链式传递，持锁者受干扰](evidence/proj63/2026-12-16-latency/acceptance/case-3.png) | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem | [写者等待另一名受干扰的写者](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem | [写者等待两名各自受干扰的读者](evidence/proj63/2026-12-16-latency/acceptance/case-12.png) | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock | [读写混合竞争，启用辅助服务](evidence/proj63/2026-12-16-latency/acceptance/case-18.png) | 3,172.04 | 1,841.32 | **41.87%** |

每个场景测量 12 对冷启动，每次预热 256 次后记录 1,024 次争用。表中时延取各次启动 P99 的中位数，降幅按每对冷启动分别计算后再取中位数。六个场景各有 12/12 对结果改善。

前五项使用默认配置 F。最后一项使用配置 L，辅助服务实际派发 0 次。该场景下高优先级写者的等待 P99 降低 41.87%，所有任务的完成时间 P99 上升 13.83%。详见[原表与性能代价](docs/原生锁时延原表.md)。

<details>
<summary>查看原始时延图和 12 组降幅分布</summary>

![六个竞争场景的等待 P99 对照与各组降幅分布](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

</details>

在独立的 [FIFO 干扰实验](docs/proj63/kernadapt-cooperation/continuous-tables.md)中，自适应调度相对默认 PI 将写者等待 P99 降低 44.35%。这批实验和上表的六项对照均未复测写者预约 Q。

## 社区贡献

团队向 Linux 社区提交了独立的 futex 自测试补丁 [selftests/futex: Check contended FUTEX_TRYLOCK_PI](https://patchwork.kernel.org/project/linux-kselftest/patch/20261219220119.1439-1-19557001756@163.com/)，检查加锁失败时原持有者是否保持不变，以及释放后能否再次获锁。[投稿邮件已公开归档](docs/社区投稿.md)，截图中的状态为 New。

![Patchwork 投稿截图，Jingyi Zhou 提交的 FUTEX_TRYLOCK_PI 自测试，截图状态为 New](img/community/Patchwork-1249088.jpg)

## 仓库目录

以下列出主要源码、构建入口和实验资料。

```text
KernAdapt-PI/
├── kernel/                       # Linux 6.18 锁实现、配置和补丁
│   ├── locking/                  # mutex、rwsem 和线程态 rwlock
│   └── patches/stage3/           # 写者预约 Q 的补丁与构建入口
├── src/                          # KernAdapt 源码
│   ├── agent/lock_batch.py       # 按批次选择策略与回退
│   └── lockcoop/                 # LockCoop 加载器与 eBPF 调度程序
├── scheduler/                    # 调度模块说明与源码导航
├── envr/                         # 构建配置和 QEMU 运行环境
├── scripts/                      # 构建与环境检查脚本
├── evidence/                     # 原始记录和统计表
├── docs/                         # 设计说明、复现指南、演示与归档
├── img/                          # 架构图和投稿截图
├── proj63-Linux锁优先级传递.md   # 作品文档
├── Dockerfile                    # 容器构建入口
└── Makefile                      # 构建、演示和复核命令
```

[资料索引](docs/README.md) · [构建与复现](docs/环境配置与复现.md) · [评审速查与离线复算](docs/proj63/JUDGE_QUICKSTART.zh.md) · [团队分工与 AI 使用说明](docs/AI辅助开发说明.md)
