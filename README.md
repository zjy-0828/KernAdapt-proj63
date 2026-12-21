# KernAdapt-PI

新疆大学 **-xju- 队** · 2026 年操作系统设计赛西北区域赛 · Proj63「Linux 锁优先级传递」

KernAdapt-PI 将 Linux 内核的优先级继承与调度器联动。内核沿等待链传递和撤销优先级，调度器核对持锁者与等待者，再按策略分配 CPU 时间或为接锁任务选核。

**[作品文档](proj63-Linux锁优先级传递.md)**　/　**[演示 PPT](docs/演示/KernAdapt-竞赛演示.pptx)**　/　**演示视频（百度网盘待补）**

## 总体架构

当持锁者也在等另一把锁时，Linux 6.18 通过 rtmutex 把优先级传给末端持锁者。取消等待或释放锁后，内核按剩余依赖重算有效优先级。

![宿主控制器按批次选择策略。客体 Linux 锁层负责优先级传递和撤销，LockCoop 核验同锁关系后加片或选核。](img/architecture/proj63.svg)

我们为 mutex、rwsem 和显式线程态 rwlock 接入优先级继承（PI），保留原生自旋路径。指定实例最多向两名登记读者逐个传递优先级。匿名读者仍计入读者总数，写者要等所有读者退出才能进入。

在双锁用例中，X 持有 B，等待 L 释放 A。高优先级任务 H 取消对 B 的等待后，普通任务 X 仍在等 A。LockCoop 通过 eBPF 核对同一把锁上的任务关系。LockBoost 在预算内给符合条件的普通持锁者增加时间片，LockNest 为接锁者选择允许的 CPU。若收益不足或后台代价过高，控制器在下一次启动时恢复默认策略。

## 与 Linux 原生锁的时延对比

在 x86-64 QEMU/KVM 客体中，我们测量高优先级线程从**发起请求到获得锁**的等待时间。以经典优先级反转为例，mutex 的等待 P99 从 14.68 ms 降至 4.29 ms。

| 锁类型 | 竞争场景 | Linux 6.18 P99（µs） | KernAdapt P99（µs） | 等待时延降幅 |
|---|---|---:|---:|---:|
| mutex | [经典优先级反转](evidence/proj63/2026-12-16-latency/acceptance/case-1.png) | 14,677.31 | 4,287.57 | **70.68%** |
| mutex | [多等待者竞争](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) | 8,272.94 | 4,181.07 | **49.54%** |
| mutex | [双锁链式传递，持锁者受干扰](evidence/proj63/2026-12-16-latency/acceptance/case-3.png) | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem | [写者等待另一名受干扰的写者](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem | [写者等待两名各自受干扰的读者](evidence/proj63/2026-12-16-latency/acceptance/case-12.png) | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock | [读写混合竞争，启用辅助服务](evidence/proj63/2026-12-16-latency/acceptance/case-18.png) | 3,172.04 | 1,841.32 | **41.87%** |

每个场景测量 12 对冷启动，每次预热 256 次后记录 1,024 次争用。时延列取 12 次启动各自 P99 的中位数。降幅先按组计算，再取中位数。六项均有 12/12 对改善。

前五项使用默认配置 F。最后一项使用配置 L，辅助服务实际派发为零，41.87% 反映该配置下写者等待的变化。详见[原表与性能代价](docs/原生锁时延原表.md)。

<details>
<summary>查看原始时延图和 12 组降幅分布</summary>

![六个竞争场景的等待 P99 对照与各组降幅分布](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

</details>

在独立的 [FIFO 干扰实验](docs/proj63/kernadapt-cooperation/continuous-tables.md)中，自适应调度相对默认 PI 将写者等待 P99 降低 44.35%。两批实验均未复测写者预约 Q。

## 离线复算

在仓库根目录用 Python 3.10 或更新版本读取已保存的时间戳和串口记录，无须启动虚拟机。

```bash
python3 -B tests/proj63/latency16/review/from_git.py
```

[资料索引](docs/README.md)汇集构建步骤、实验对照与回退证据、来源与许可、团队分工及 AI 使用说明。

## 社区贡献

团队向 Linux 社区提交了独立的 futex 自测试补丁 [selftests/futex: Check contended FUTEX_TRYLOCK_PI](https://patchwork.kernel.org/project/linux-kselftest/patch/20261219220119.1439-1-19557001756@163.com/)，投稿已[公开归档](docs/社区投稿.md)。

![Patchwork 投稿截图，Jingyi Zhou 提交的 FUTEX_TRYLOCK_PI 自测试，截图状态为 New](img/community/Patchwork-1249088.jpg)
