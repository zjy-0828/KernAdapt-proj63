# proj63-KernAdapt-PI

> - 赛题　`proj63 · Linux 锁优先级传递`
> - 队名　`-xju-`
> - 成员　`周璟逸`　`李睿林`　`程杨旭辉`
> - 学校　`新疆大学`
> - 赛事　2026 年操作系统设计赛西北区域赛

**[正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0)**　·　**[作品文档](proj63-Linux锁优先级传递.md)**　·　**[答辩 PPT（25 页）](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-v1.0.0/KernAdapt-PI.pptx)**　·　[演示章节](docs/演示/README.md)

**[主片（百度网盘 · 15:16）](https://pan.baidu.com/s/1snOy2eGerAhRmFxEjxtOtw?pwd=8z27)**　·　[主片 MP4](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-v1.0.0/KernAdapt-PI-demo.mp4)　·　**[鲲鹏 ARM64 补充片（10:44）](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64.mp4)**　·　[跨架构复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)

**KernAdapt-PI 在 Linux 6.18 中将锁优先级继承与自适应调度结合起来。** 高优先级线程等锁时，内核沿等待链把优先级传给持锁线程。等待取消或锁释放后，内核根据剩余依赖恢复优先级。如果仍有普通线程因同一把锁阻塞，LockCoop 会核对依赖，按需为持锁者追加时间片，或为接锁者选择 CPU。

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。[本届增量](docs/原作与本届增量说明.md)包括三类锁的优先级传递与撤销、同锁依赖核验，以及按负载选择策略和回退。

## 实现内容

| 功能模块 | 实现内容 |
| --- | --- |
| [锁优先级传递](proj63-Linux锁优先级传递.md#sec11) | 为 `mutex`、`rwsem` 和显式线程态 `rwlock` 实现优先级继承（PI）。<br>验证 `mutex` 与 `rwsem` 写锁按两种顺序跨锁传递和撤销优先级。 |
| [多读者协同](docs/proj63/stage3/final.md#算法与采用条件) | 写者依次向最多两名登记读者传递优先级。<br>匿名读者仍计入总数，全部读者退出后写者才能进入。 |
| **[LockCoop](docs/proj63/kernadapt-cooperation/architecture.md)** | 通过 eBPF 核对锁对象、持锁者和实际阻塞的等待者。<br>剔除已经失效或完成交接的依赖。 |
| **[LockBoost](docs/proj63/kernadapt-cooperation/qualification.md)** | 为仍阻塞其他任务的普通持锁线程追加可用时间片。<br>追加量受调度预算和时间片上限约束。 |
| **[LockNest](docs/proj63/kernadapt-cooperation/architecture.md#三层控制和现场证据)** | 锁交接时检查接锁者的 CPU 亲和性和选核提示的有效期。<br>在允许的 CPU 中为接锁者选核。 |
| **[自适应控制](#自适应调度性能)** | 按负载选择加片、选核或辅助服务。<br>收益不足或后台开销过高时，在下次启动恢复默认策略。 |
| [写者预约 Q](docs/proj63/stage3/final.md#两轮同期四臂实验) | 低优先级写者未获服务的窗口从 **39/128**（双槽对照 R）降至 **0/128**（Q）。<br>预约老化触发期限为 4 ms，受测最长完整等待为 7.524 ms。 |
| [原生锁对照](#与-linux-原生锁的时延对比) | 相对 Linux 6.18 原生锁，三类锁的六个场景各有 12 对实验，均有改善。<br>等待 P99 的配对降幅中位数为 **41.87%–71.49%**。 |
| [工程验证](docs/proj63/stage3/final.md#功能与工程复核) | x86-64 QEMU/KVM 中，12 种 PI 配置与 4 种调试状态的组合 **48/48** 通过。<br>联合调试内核单次启动完成 **153,063 轮**验证。 |
| [鲲鹏 ARM64 验证](evidence/proj63/arm64-kunpeng/README.md) | 在鲲鹏云服务器原生编译 Linux 6.18，通过 QEMU TCG 验证三类锁和双互斥锁等待链。<br>正式、复跑、录制三批各 **6/6** 通过。X 释放 A 时，仍有线程等 B 则保留 **44**，两名等待者都撤销则恢复为 **79**。 |

## 总体架构

<p align="center">
  <a href="img/architecture/proj63.svg"><img src="img/architecture/proj63.svg" width="76%" alt="宿主控制器按批次选择策略。客体 Linux 锁层负责优先级传递和撤销，LockCoop 核验同锁关系后加片或选核。"></a>
</p>

- **内核锁层**维护锁的持有和等待关系，沿依赖链传递优先级，并在依赖解除时撤销捐赠。线程态 rwlock 仅用于允许睡眠的调用点，原生自旋路径保持不变。
- **调度协同层**由 LockCoop 识别同一把锁上的依赖。LockBoost 帮助持锁者运行到解锁点，LockNest 在交接时为接锁者选核。
- **自适应控制层**在宿主机上比较等待时延与后台任务开销，根据观测结果为下一批客体选择策略。

## 与 Linux 原生锁的时延对比

在 x86-64 QEMU/KVM 客体中关闭 `sched_ext`，比较高优先级线程从**请求锁到获得锁**的等待时间。经典优先级反转场景下，互斥锁的等待 P99 从 **14.68 ms** 降至 **4.29 ms**。点击场景名可查看对应记录。

| 锁类型 | 竞争场景 | Linux 6.18 P99（µs） | KernAdapt-PI P99（µs） | 配对降幅中位数 |
|---|---|---:|---:|---:|
| mutex | [经典优先级反转](evidence/proj63/2026-12-16-latency/acceptance/case-1.png) | 14,677.31 | 4,287.57 | **70.68%** |
| mutex | [多等待者竞争](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) | 8,272.94 | 4,181.07 | **49.54%** |
| mutex | [双锁链式传递，持锁者受干扰](evidence/proj63/2026-12-16-latency/acceptance/case-3.png) | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem | [写者等待另一名受干扰的写者](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem | [写者等待两名各自受干扰的读者](evidence/proj63/2026-12-16-latency/acceptance/case-12.png) | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock | [读写混合竞争，启用辅助服务](evidence/proj63/2026-12-16-latency/acceptance/case-18.png) | 3,172.04 | 1,841.32 | **41.87%** |

每个场景包含 12 对独立冷启动。每次先预热 256 次，再记录 1,024 次争用。两列时延分别取各次启动 P99 的中位数。降幅先在每对内计算，再取 12 个降幅的中位数。

读写混合场景中，写者等待缩短，但所有任务的完成时间 P99 上升 13.83%。这六项对照与下方调度实验均独立于写者预约 Q 专项。[原始配置与性能权衡](docs/原生锁时延原表.md)

<details>
<summary>查看原始时延图和 12 组降幅分布</summary>

![六个竞争场景的等待 P99 对照与各组降幅分布](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

</details>

## 自适应调度性能

在独立的 FIFO 干扰实验中，默认 PI 与自适应策略的写者等待 P99 跨组中位数分别为 **7.987 ms** 和 **4.462 ms**。先在每个区组内计算降幅，再对 12 个降幅取中位数，结果为 **44.35%**。12 组均有改善。

该场景下，自适应策略和固定增强都启用了辅助服务。与固定增强相比，自适应策略的 P99 高 0.43%。在长读段场景中，控制器检测到后台任务变慢，12 组均在下次启动时回退。[七种负载的对照数据](docs/proj63/kernadapt-cooperation/continuous-tables.md) · [策略选择与开销](docs/proj63/kernadapt-cooperation/continuous.md)

## 仓库目录

```text
proj63-KernAdapt-PI/
├── kernel/                                # Linux 6.18 内核锁实现与补丁
│   ├── locking/                           # mutex、rwsem 和线程态 rwlock
│   └── patches/stage3/                    # 写者预约 Q 的补丁与构建入口
│
├── src/                                   # KernAdapt 源码
│   ├── agent/lock_batch.py                # 按批次选择策略与回退
│   └── lockcoop/                          # LockCoop 加载器与 eBPF 调度程序
│
├── scheduler/                             # 调度模块说明与源码导航
│
├── envr/                                  # 构建配置与 QEMU 运行环境
│
├── scripts/                               # 构建、环境检查与数据复核脚本
│   └── review_release.py                  # 离线复核发布表格
│
├── tests/                                 # 测试程序与复核工具
│   └── proj63/judge/                      # 锁优先级传递、时延与调度协同复核
│
├── evidence/proj63/                       # 实验原始记录与统计结果
│   └── arm64-kunpeng/                     # 鲲鹏 ARM64 三批记录与离线复核
│
├── docs/                                  # 设计说明与复现指南
│   └── 演示/                              # 答辩 PPT、视频入口与章节索引
│
├── img/                                   # 架构图与社区投稿截图
│
├── proj63-Linux锁优先级传递.md            # 作品文档
│
├── Dockerfile                             # 容器构建入口
│
└── Makefile                               # 构建、演示与复核命令
```

[资料索引](docs/README.md) · [轻量检出](docs/README.md#按需获取实验材料) · [构建与复现](docs/环境配置与复现.md) · [离线复核](docs/复核入口与证据范围.md) · [团队分工与 AI 使用说明](docs/AI辅助开发说明.md) · [软件引用](CITATION.cff)

## 社区贡献

团队向 Linux 社区提交了独立的 futex 自测试补丁 [selftests/futex: Check contended FUTEX_TRYLOCK_PI](https://patchwork.kernel.org/project/linux-kselftest/patch/20261219220119.1439-1-19557001756@163.com/)，检查竞争线程尝试加锁失败后，原持锁者是否保持不变，以及解锁后能否再次获锁。[投稿邮件已公开归档](docs/社区投稿.md)，截图中的状态为 New。

[![Patchwork 系列 1249088，Jingyi Zhou 提交的 FUTEX_TRYLOCK_PI 自测试，截图状态为 New](img/community/Patchwork-1249088-series.png)](img/community/Patchwork-1249088-series.png)

[查看高清截图](img/community/Patchwork-1249088-series.png)　·　[原始截图](img/community/Patchwork-1249088.jpg)　·　[投稿记录与补丁说明](docs/社区投稿.md)
