<p align="center">
  <img src="docs/img/design/kernadapt-pi.png" width="456" alt="KernAdapt-PI 队徽">
</p>

# Linux 锁优先级传递与自适应调度协同

2026 年全国大学生计算机系统能力大赛 · 操作系统设计赛 · 西北区域赛

**所选赛题**　[proj63—Linux锁优先级传递](evidence/proj63/2026-12-06-route-review/official/live-topic.json)<br>
**参赛学校**　新疆大学<br>
**参赛队伍**　`-xju-`<br>
**团队成员**　周璟逸、李睿林、程杨旭辉

**赛题要求**　为 `mutex`、`rwsem` 和 `rwlock` 实现优先级继承（PI），并通过内核宏开关相关特性。

**KernAdapt-PI** 在 Linux 6.18（非 PREEMPT_RT）上沿等待链提升持锁者的优先级。请求取消或锁交接后，内核根据剩余等待关系恢复优先级。LockCoop 根据同一把锁上的阻塞关系，协调持锁者的时间片和接锁者的 CPU 选择。

**[作品文档 · 设计开发报告](docs/proj63/设计开发报告.md)**　·　[答辩 PPT（25 页）](docs/演示/KernAdapt-竞赛演示.pptx)　·　[演示视频](#视频演示)　·　[评审速查](docs/proj63/JUDGE_QUICKSTART.zh.md)

## 实现内容

| 功能模块 | 实现与验证结果 | 严格验收 |
| :--- | :--- | :---: |
| **[三类锁与宏开关](docs/proj63/stage3/final.md#功能与工程复核)** | 普通 `mutex`、`rwsem` 和显式线程态 `rwlock` 支持 PI。**12 种开关组合 × 4 种调试配置**。 | ✅ [**48/48**](evidence/proj63/2026-12-20-final/matrix.json) |
| **[跨锁传递与撤销](#跨锁传递与撤销)** | 互换互斥锁和读写信号量的嵌套顺序，链尾优先级均按 **19 → 59 → 89** 分两次恢复。 | ✅ 双向验证 |
| **[文件系统接入](#udf-文件系统接入)** | 将 `UDF` 的凭据锁 `s_cred_lock` 接入线程态接口。自旋和双槽后端各通过 **20 次冷启动**。 | ✅ 挂载验证 |
| **[原生锁时延对照](#与-linux-原生锁的时延对比)** | 六项早期对照中，等待 P99 的配对降幅中位数为 **41.87%～71.49%**。 | ✅ 计时 **6/6** |
| **[自适应调度](#自适应调度性能)** | FIFO 干扰下，相比**默认 PI**，自适应策略将写者等待 P99 降低 **44.35%**。 | ✅ 计时复核 |
| **[写者预约](#写者预约与公平性)** | 低优先级写者整窗未获锁的比例从 R 的 **39/128** 降至 Q 的 **0/128**。 | ✅ 逐窗核对 |
| **[鲲鹏 ARM64](#华为鲲鹏-arm64-验证)** | 鲲鹏原生编译，ARM64 客体验证三类锁与双锁链撤销，三批各 **6/6** 通过。 | ✅ 功能验证 |
| **[社区补丁](#社区贡献)** | 向 Linux 社区提交独立的 `FUTEX_TRYLOCK_PI` 竞争自测试，**Patchwork 已公开归档**。 | ✅ 投稿核验 |

**可选扩展**　[多读者组继承](docs/proj63/stage4-hold.md#已验证的范围)默认关闭。八人持读时，开启该扩展可让同时继承优先级的读者从 **1 人增至 8 人**。

## 视频演示

| 百度网盘 · 自动填码 | 时长 | 演示内容 |
| :--- | ---: | :--- |
| **[主视频 · 项目演示](https://pan.baidu.com/s/1snOy2eGerAhRmFxEjxtOtw?pwd=8z27)** | 15:16 | 演示三类锁的优先级传递、跨锁撤销与调度协同，现场复算六项等待时延。 |
| **[补充视频 · 鲲鹏 ARM64](https://pan.baidu.com/s/1QEL0N7uBOPuEMbmi6RaCAg?pwd=wywq)** | 10:44 | 展示内核适配和六次启动，对照两种撤销结果，用反例检验判定程序。 |

[视频章节与备用下载](docs/演示/README.md)　·　[作品文档 PDF（52 页）](docs/proj63/KernAdapt-PI-设计开发文档.pdf)

## 总体架构

![内核维护锁依赖，LockCoop 协调持锁与交接，宿主机根据本批结果选择下一批策略](docs/img/design/fig-3-2.png)

- **内核锁层**　独占路径沿持有关系传递优先级。默认共享读路径**最多登记两名读者**，写者依次向他们传递优先级。未登记的读者仍计入读计数，所有读者退出后写者才能进入。
- **调度协同**　[LockCoop](docs/proj63/kernadapt-cooperation/architecture.md) 核实任务身份和同一把锁上的等待关系。LockBoost 为符合条件的普通持锁者**追加时间片额度**，LockNest 为接锁者**选择目标 CPU**。试验分别记录首次运行与实际获锁。
- **宿主机控制面**　[控制器](docs/proj63/kernadapt-cooperation/continuous.md) 比较前台等待和后台开销，在**下一批**保留默认配置、启用增强或回退。

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。[本届工作](docs/原作与本届增量说明.md)包括三类锁接入、共享读者登记、跨锁撤销、写者预约及调度动作前的同锁核验。

[默认构建 Q](kernel/patches/stage3/Q.md) 使用双槽读者登记和写者预约。[GROUP 与 SPIN 扩展](docs/proj63/stage4-scoped.md)需另行应用补丁，默认关闭。GROUP 已在 1、2、4、8、16、32、64 名登记读者下验证继承范围，尚无正式时延结论。

## 跨锁传递与撤销

线程 L1 持有互斥锁 A，等待 L2 释放读写信号量 B 的写锁。高优先级线程 H 请求 A，优先级便沿 **H → L1 → L2** 传递。下图跟踪 L2 的有效优先级，**内核优先级数值越小，优先级越高。**

![H 请求 A 时 L2 继承 19，H 取消后保留 59，交出 B 后恢复 89](docs/img/design/fig-3-1.gif)

**取消请求，19 → 59。** H 退出时，L1 仍在等 B，L2 继续继承 L1 的优先级。<br>
**交出内锁，59 → 89。** L2 将 B 交给 L1 后，才恢复自己的基础优先级。

动画按[早期 Mixed 11 串口记录](evidence/log/mixed/docker-11/container-boot/01-11.serial.txt#L249-259)的事件顺序播放。默认 Q 的[双向用例](tests/proj63/stage3/joint.c)还交换了两类锁的顺序。Q 的[联合长测](docs/proj63/stage3/final.md#功能与工程复核)在一次启动中完成 **153,063 轮**。

## 与 Linux 原生锁的时延对比

**经典优先级反转**中，等待 P99 从 **14.68 ms 降至 4.29 ms**。六项均通过计时检查，每项 **12/12 对**冷启动的等待 P99 均有改善。

| 锁类型 | 竞争场景 | Linux 6.18 P99（µs） | KernAdapt-PI P99（µs） | 配对降幅中位数 |
|---|---|---:|---:|---:|
| mutex | [经典优先级反转](evidence/proj63/2026-12-16-latency/acceptance/case-1.png) | 14,677.31 | 4,287.57 | **70.68%** |
| mutex | [多等待者竞争](evidence/proj63/2026-12-16-latency/acceptance/case-2.png) | 8,272.94 | 4,181.07 | **49.54%** |
| mutex | [双锁链式传递，持锁者受干扰](evidence/proj63/2026-12-16-latency/acceptance/case-3.png) | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem | [写者等待另一名受干扰的写者](evidence/proj63/2026-12-16-latency/acceptance/case-11.png) | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem | [写者等待两名各自受干扰的读者](evidence/proj63/2026-12-16-latency/acceptance/case-12.png) | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock | [读写混合竞争，启用辅助服务](evidence/proj63/2026-12-16-latency/acceptance/case-18.png) | 3,172.04 | 1,841.32 | **41.87%** |

**读表方法**　从请求锁计时到实际获锁。两列 P99 分别取 12 次启动的中位数。最后一列先算每对降幅，再取中位数。

**测试条件**　x86-64 QEMU/KVM，关闭 `sched_ext`。每次启动预热 256 次，记录 1,024 次争用。前五行采用早期基础配置 F，末行采用开启辅助服务的 L。写者预约 Q 和调度协同分别报告。

<details>
<summary>查看区组分布、其他负载表现与复算方法</summary>

线程态 `rwlock` 混合竞争中，写者等待 P99 缩短 **41.87%**，全体任务完成时间 P99 增加 **13.83%**。该组辅助服务实际派工为零。在另一组[双读者同时受扰实验](KernAdapt-PI-技术报告.md#12-测试结果与分析)中，两名读者各执行 480 万次递推。与原生锁相比，写者等待 P99 在 F 下增加 95.91%，在 L 下增加 5.28%。

[六项原表](docs/原生锁时延原表.md)　·　[配对降幅分布图](docs/img/design/fig-5-1.png)　·　[原始时延图](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)　·　[逐请求复算](KernAdapt-PI-技术报告.md#13-从单次请求复算等待时延)

</details>

## 自适应调度性能

[独立调度实验](docs/proj63/kernadapt-cooperation/continuous-tables.md)比较默认 PI、固定增强和自适应策略。本组以**默认 PI** 为基线，单独列出与固定增强的差异。

| 负载 | 固定增强与自适应策略的取舍 |
| :--- | :--- |
| FIFO 干扰 | 自适应策略的写者等待 P99 降低 **44.35%**。两种增强策略均启用辅助服务。相对固定增强，自适应策略的 P99 **高 0.43%**。 |
| 持续竞争 | 固定增强使普通任务吞吐量下降 57.57%。自适应策略在 12 组中均保留默认配置，吞吐量下降 0.26%。 |
| 长读段 | 自适应策略下写者等待 P99 降低 14.62%，后台任务 M1 的完成时间 P50 增加 142.04%。12 组均在下一次启动回退。 |

## 写者预约与公平性

如果写者在整个窗口内一次也没拿到锁，就没有已完成的请求可用于计算等待 P99。因此，我们单独统计低优先级写者整窗未获锁的次数。

[同期对照 R](docs/data/q-windows.csv) 有 **39/128** 个这样的窗口，[写者预约 Q](docs/proj63/stage3/final.md) 为 **0/128**。Q 仍有 107 个窗口在截止时存在未完成请求，停止施压后全部完成。

**4 ms 是预约老化的触发期限**，实测最长完整等待为 **7.524 ms**。短窗中高优先级写者等待 P99 比 R 增加 10.87%。这些时延数据仅用于工程筛选，不能据此承诺等待上界。

## UDF 文件系统接入

`UDF` 文件系统载入 inode 时读取用户、组和权限设置，重挂载时可以修改它们。两条路径共用凭据锁 `s_cred_lock`。我们[核对了全部六处引用](docs/proj63/stage3/callsites.md#同一实例的全部操作)，确认两个获取点都允许睡眠，再将声明、初始化、加锁和释放操作[一起迁移](tests/proj63/stage3/udf.patch)。**中断与原子上下文**保留原生 `rwlock_t` 语义。

`CONFIG_PROJ63_UDF_CRED_RWLOCK` 默认关闭，[Q 挂载测试](kernel/patches/stage3/qplain.sh#L19-26)显式开启了它。在[挂载验证](evidence/proj63/2026-12-20-final/udf.json)中，自旋后端与双槽后端各通过 20 次冷启动。两名读者同时持锁时，双槽后端依次提升读者优先级，最后一名读者退出后写者才进入。[去掉诊断探针后](docs/proj63/stage3/final.md#功能与工程复核)，另行验证了挂载、重配置、错误拒绝与 496 项并发抽查。

## 华为鲲鹏 ARM64 验证

在华为云鲲鹏 ECS 上原生编译 Linux 6.18，通过 QEMU TCG 启动六核 ARM64 客体，验证三类锁与双互斥锁等待链。[正式验证、同镜像复跑和视频实录](evidence/proj63/arm64-kunpeng/README.md)三批各 **6/6** 通过。**鲲鹏验证跨架构功能，时延数据来自 x86-64。**

## 快速复核

在 Linux 或 WSL 的 Linux 文件系统中检出本仓库，准备 Python 3.10 或更高版本、Git、GNU Make 和 GNU coreutils。在仓库根目录运行以下命令。

```bash
make review
```

命令读取归档记录，复算六项时延、重建实验表格并检查鲲鹏判定反例，不启动虚拟机。**复核通过**时末行以 `Compact review passed.` 开头。

[Windows 与 WSL 操作步骤](docs/精简版复核.md#windows-与-wsl)　·　[分项复核命令](docs/proj63/JUDGE_QUICKSTART.zh.md)　·　[原始材料范围](docs/复核入口与证据范围.md)

## 仓库目录

```text
proj63-KernAdapt-PI/
├── docs/                         # 作品文档、答辩材料与复核指南
├── envr/                         # 构建与运行环境
├── evidence/                     # 实验记录与结果
├── kernel/                       # 内核实现及补丁
├── scripts/                      # 构建与复核脚本
├── src/                          # 调度器与控制面
├── tests/                        # 测试程序
├── .gitattributes                # 根目录文本换行规则
├── CHANGELOG.md                  # 版本记录
├── CONTRIBUTING.md               # 贡献指南
├── KernAdapt-PI-技术报告.md      # 技术参考与分项复算
├── LICENSE                       # 许可范围与原文
├── Makefile                      # 构建与复核入口
├── README.md                     # 项目首页
└── proj63-Linux锁优先级传递.md   # 历史实验归档
```

[资料索引](docs/README.md)　·　[技术参考](KernAdapt-PI-技术报告.md)　·　[构建环境](docs/环境配置与复现.md)　·　[团队分工与 AI 使用说明](docs/AI辅助开发说明.md)　·　[署名与许可](docs/NOTICE.md)

## 社区贡献

团队向 Linux 社区提交了**独立的 futex 自测试补丁** [selftests/futex: Check contended FUTEX_TRYLOCK_PI](https://patchwork.kernel.org/project/linux-kselftest/patch/20261219220119.1439-1-19557001756@163.com/)，检查竞争线程尝试加锁失败后，原持锁者是否保持不变，以及解锁后能否再次获锁。[投稿邮件已公开归档](docs/社区投稿.md)，截图中的状态为 `New`。

[![Patchwork 系列 1249088，Jingyi Zhou 提交的 FUTEX_TRYLOCK_PI 自测试，截图状态为 New](docs/img/community/Patchwork-1249088-series.png)](docs/img/community/Patchwork-1249088-series.png)

[原始截图](docs/img/community/Patchwork-1249088.jpg)　·　[投稿记录与补丁说明](docs/社区投稿.md)
