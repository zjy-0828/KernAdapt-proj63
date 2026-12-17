# proj63-Linux 锁优先级传递

> - **赛题**　`Linux 锁优先级传递`
> - **队名**　`-xju-`
> - **成员**　`周璟逸`、`李睿林`、`程杨旭辉`
> - **学校**　`新疆大学`

## 项目描述

KernAdapt 为 Linux 的互斥锁、读写信号量和线程态读写锁增加优先级继承支持。当高优先级任务被阻塞时，内核沿等待链提升持锁者的有效优先级。等待者取消请求或持锁者释放锁后，内核依据仍然存在的等待关系重新计算优先级。

LockCoop 跟踪同一把锁上的等待、捐赠和恢复，检查持锁者已获得优先级提升时，调度器是否又给它追加了时间片。三类锁的实现、调度时序和实验结果见[设计文档](proj63-Linux锁优先级传递.md)。

## 六项代表性锁等待结果

| 锁与场景 | 持有者递推 | 原生 P99（µs） | 交付配置 P99（µs） | 相对原生降幅 |
|---|---:|---:|---:|---:|
| mutex 经典优先级翻转 | 480 万 | 14,677.31 | F　4,287.57 | **70.68%** |
| mutex 多等待者 | 480 万 | 8,272.94 | F　4,181.07 | **49.54%** |
| mutex 链式传递加干扰 | 160 万 | 6,669.21 | F　3,306.94 | **50.43%** |
| rwsem 写等写加干扰 | 480 万 | 14,666.53 | F　4,211.04 | **71.49%** |
| rwsem 双读者双干扰 | 480 万 | 14,700.49 | F　8,315.53 | **43.72%** |
| 线程态 rwlock 读写混合 | 160 万 | 3,172.04 | L　1,841.32 | **41.87%** |

与 Linux 6.18 普通原生锁直接配对，测量高优先级线程从请求到成功获得锁的时间。每项 12 个冷启动区组，每臂每组计时 1,024 次。先计算各组的 P99 降幅，再取 12 个降幅的中位数。六项都通过计时门槛，均有 12/12 组改善。它们是从完整矩阵中选出的展示场景，降幅包含集成版已有的收益。

- **F 默认版**从 `1ffef4f` 的 P0 出发，应用[冻结的 24 片补丁](kernel/patches/latency16/series)，不开辅助服务。
- **L 服务版**采用相同锁层，另启用 CPU2 上的 FIFO50 线程。该混合场景实际派发 0 次，写者大多先于早到读者获锁。41.87% 衡量 L 整体相对原生的变化。全员完成时间的 P99 增加 13.83%。
- **负载设置**　480 万次档的四项使用 `idle=poll`，存在中优干扰时每名干扰者各执行 1,200 万次。多等待者场景无中优干扰。160 万次档使用默认空闲策略，链式场景加 400 万次同核干扰，混合场景无中优干扰。
- **限制**在 320 万次档，未启用辅助服务的线程态 rwlock 遇到双读者双干扰时，P99 比原生高 87.95%。同档 rwsem 等两名无干扰读者慢 4.55%。[该批全部对照](evidence/proj63/2026-12-16-latency/readerorder/README.md)

[时延专项验收报告](evidence/proj63/2026-12-16-latency/README.md) · [六项完整分布及本轮新增差异](evidence/proj63/2026-12-16-latency/acceptance/showcase.md) · [对照图](evidence/proj63/2026-12-16-latency/acceptance/showcase.png) · [独立复算与原件](evidence/proj63/2026-12-16-latency/reproduce.md) · [答辩材料](#答辩材料)

在保留原始记录的 WSL 工作区运行 `bash tests/proj63/latency16/accept.sh six` 可直接复算这六项。运行 `bash tests/proj63/latency16/accept.sh` 可核对完整验收数据。

## 实现内容

测试环境为 Linux 6.18，运行于 x86_64 QEMU，未启用 `PREEMPT_RT`。

- **互斥锁（mutex）**　支持双锁传递、等待取消和逐级恢复。关闭和开启继承各冷启动一次，[14 个场景](log/mutex/cold-off-on/)全部通过。
- **读写信号量（rwsem）**　[读写时序](log/rwsem/cold-on/serial.txt)验证了写者和两名登记读者的继承。持续写竞争下，低优先级写者仍可能长时间等待。
- **线程态读写锁（rwlock）**　未登记的读者仍会阻止写者提前进入。[V5 测试](log/rwlock/)包含 6 次双读者或三读者启动，以及 6 次兼容回归。
- **跨锁传递**　mutex 与 rwsem 支持双向传递和撤销。[跨锁实验](log/mixed/docker-11/)在容器内和宿主机各启动 1 次 QEMU，每次均通过 3 个子用例（两个方向和一次取消）。
- **内核开关**　每组实验提供独立的[内核配置](kernel/configs/README.md)和补丁顺序。Mixed 11 内核已在 Docker 中独立重建。
- **协同调度**　[单线程 TCG 测试](log/cooperation/current-c-workload.json)记录了 4 次捐赠和 4 次恢复。捐赠期间，LockBoost 未向同一持锁者追加时间片。

**适用范围**　线程态读写锁需要调用方显式迁移。未给原生自旋型 `rwlock_t` 透明增加 PI，也不改变中断路径。另有一项独立的 [rwsem 写者取消实验](log/cooperation-cancel-v2/README.md)，结果单独统计。

**[五补丁候选的功能记录](docs/交接/Dot本地集成.md)（2026-12-15）**　同一云端 Linux 主机从空构建目录生成一套[新镜像](evidence/proj63/2026-12-15-p0/build/link.txt)。用该镜像[三次冷启动](evidence/proj63/2026-12-15-p0/guest/status.json)，普通 rwsem 6/6、显式线程态读写锁 3/3、双槽读者场景 2/2。这 11 个功能用例与 Mixed 11 分属不同实验。该批仅核对功能。队友异机和联合 LockCoop 回归另列。

**[12 月 16 日复验与 34 项清单](docs/交接/第二次集成.md)**　运行 `make replay-kvm-1216` 可离线查看 Dot 的 27 份本机 KVM 记录。其中包含一次被拒绝的启动、同版计时波动及不同实验镜像的功能结果。双读者先后继承和双锁传递有原始记录。两组同版计时均未被采纳。当次记录与上方的原生锁专项验收分开。

**原作与本届结果分开。** 原作报告的 ARM64 5.30×、x86 4.14×以同机 scx_simple 为对照，不是本届锁 PI 的性能倍数；见[原作简介](docs/项目简介.md)。

### 跨锁取消时，谁还在等锁？

高优先级线程 H 等待 L1 持有的互斥锁，L1 同时等待 L2 持有的写锁。H 取消后，L1 仍在排队，因此 L2 的有效优先级从 **19 恢复到 59**。直到 L2 交出写锁，才恢复到基础值 **89**。内核优先级数值越小，优先级越高。

![同一次启动中，L2 的有效优先级随等待关系变化](img/mechanism/mixed-cancel.svg)

图中数值取自同一次启动的[优先级快照](log/mixed/docker-11/container-boot/snapshots.csv)。可在[原始串口](log/mixed/docker-11/container-boot/01-11.serial.txt)中按阶段核对。

### 早期版本的性能对照

在历史的 [20 对 mutex 优先级反转实验](evidence/proj63/2026-12-06-mutex-chain/summary.csv)中，从补丁宏关切换到宏开后，H 等锁时间的中位数从 **14.609 ms** 降至 **1.403 ms**。这是同一补丁下普通 mutex 的开关对照，不是与原生 PI 的性能比较。历史 V4 的 256 KiB 暖读拓扑 A 中，6 对 U/E 的高优先级锁等待 P99 比值中位数为 0.169203，负例较慢后台线程速率比为 0.755412。当前 16 KiB 有效配对为零。尚无证据支持整体优于原生 PI，详见[复算与限制](docs/交接/Dot本地集成.md)及[未达标实验](log/negative/README.md)。

### 快速复现

从仓库根目录开始。先准备 Python 3.10+ 和 GNU Make。以下两条命令只读留存数据，无需镜像、QEMU 或 Docker。

~~~bash
make replay-p0
make replay-rwsem-abba
~~~

首条输出云端 3 次启动的 UUID、6/3/2 个场景和优先级行号。第二条输出独立的普通 rwsem 宏关、开、开、关四次启动，共 24 个功能用例、316 个事件。取得含基线历史的完整 Git 仓库后，运行 `make verify-dot` 可核对原件、反例、模型和历史指标。失败时按[本地集成与复验指南](docs/交接/Dot本地集成.md)定位。

在 Linux 上另行复算跨锁取消。下方取证路径与 `make replay-mixed` 使用同一批串口。

~~~bash
make check-env
make replay-mixed
grep 'P63M case=cancel' evidence/proj63/2026-12-12-mixed11/01-11.serial.txt
~~~

依次检查 `chain`、`cancelled`、`transfer` 三个阶段的 `e2` 字段，预期为 19、59、89。

<details>
<summary>查看其他锁的复算命令、现场启动和独立构建步骤</summary>

~~~bash
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
make verify
make test-all
~~~

现场实验需要准备内核和 QEMU 环境。按[复现手册](docs/环境配置与复现.md)设置路径后，使用 `make demo-mixed` 启动跨锁实验；`make demo-cooperation` 用于单独的调度联调。独立构建还需准备 Linux 6.18 源码包和静态 BusyBox，再依次构建 Docker 镜像、Mixed 11 内核和测试客体。

</details>

## 仓库文件树说明

内核改动以增量补丁交付，原作模块沿用已有源码路径。

~~~text
KernAdapt-proj63/
├── proj63-Linux锁优先级传递.md       设计、实现、试验与分工
├── kernel/
│   ├── locking/{mutex,rwsem,rwlock,mixed}/
│   ├── configs/                     配置选择
│   └── patches/                     补丁顺序
├── patches/proj63/                  普通锁补丁和历史系列
├── include/linux/                   内核头文件定位
├── scheduler/                       原作三个子系统的阅读入口
├── src/                             LockCoop、FlowCausal 和控制面
├── envr/                            容器、QEMU、脚本及依赖指纹
├── tests/                           三类锁、跨锁、协同与回归
├── log/                             原始串口、哈希及失败记录
├── evidence/proj63/                 可独立复算的历史实验
├── img/                             机制图和实测图
├── docs/                            复现手册、设计依据与来源
├── Dockerfile
└── Makefile
~~~

## 核心文件说明

| 模块 | 实现 | 验证 |
| --- | --- | --- |
| 三类锁时延专项 | [冻结锁层与构建](kernel/patches/latency16/README.md) | [一键验收](tests/proj63/latency16/accept.sh) · [回归](evidence/proj63/2026-12-16-latency/checks/README.md) |
| mutex | [普通互斥锁补丁](patches/proj63/ordinary-mutex-pi.patch) | [双锁传递](tests/proj63/mutex-vm/proj63_fixture.c) |
| rwsem | [写者继承](patches/proj63/ordinary-rwsem-pi.patch) | [读者与写者关联](tests/proj63/route-stage3/audit.py) |
| rwlock | [线程态 V5 补丁](kernel/locking/rwlock/linux-6.18-v5.patch) | [双读者检查](tests/rwlock/audit_typed_reader.py) |
| 跨锁传递 | [组合配置](kernel/locking/mixed/README.md) | [双向传递测试](tests/proj63/mixed-vm/fixture.c) |
| LockCoop | [调度程序](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) | [捐赠期间的加片检查](tests/cooperation/validate-reader-workload.py) |

<details>
<summary>展开补丁顺序、内核接口和测试判据</summary>

- [补丁顺序](kernel/patches/README.md)说明各组构建应选择的补丁系列。
- [普通 mutex](kernel/locking/mutex/README.md)的每次传递和恢复由[链式判据](tests/proj63/mutex-vm/chain_checks.py)检查。
- [rwsem 实现说明](kernel/locking/rwsem/README.md)区分写持有者和[登记读者](patches/proj63/rwsem-reader-pi.patch)。
- [线程态 rwlock](kernel/locking/rwlock/README.md)列出 V5 构建步骤和[内核头文件位置](include/linux/README.md)。
- [LockCoop 加载器](src/lockcoop/src/sched_ext/scx_lockcoop.c)与[在线测试说明](tests/cooperation/README.md)给出观测入口和验证方法。

</details>

<a id="演示视频"></a>

## 答辩材料

[时延专项答辩 PPT](evidence/proj63/2026-12-16-latency/delivery/KernAdapt-proj63.pptx) · [逐页证据与复算入口](evidence/proj63/2026-12-16-latency/delivery/README.md)

答辩稿含六项实测对照、真实终端截图和已知限制，仅在本地交付。演示视频暂缓。

## 其他说明

本项目参加 2026 年全国大学生计算机系统能力大赛操作系统设计赛西北区域赛功能挑战，选题为 [proj63](https://os.educg.net/#/sList?TYPE=26OS_XB)。项目基于 [KernAdapt 原作](https://gitcode.com/qq_51183872/KernAdapt)，保留 LockCoop、LockBoost、LockNest、FlowCausal 和资源控制面。

| 资料 | 内容 |
| --- | --- |
| [Dot 本地集成与复验](docs/交接/Dot本地集成.md) | P0 五片构建、三批回放、失败样本和后续验收 |
| [测试记录](log/README.md) | 各次启动的串口输出、配置和校验清单 |
| [适用范围](docs/已知问题与适用范围.md) | 三类锁的支持边界、未达标场景和待验证平台 |
| [验收清单](docs/交接/评审清单.md) | 独立复核的步骤与通过条件 |
| [原作与增量](docs/原作与本届增量说明.md) | 原有模块、本届修改与实验来源 |
| [署名与来源](NOTICE.md) | 作者署名及[代码和数据归属](ATTRIBUTION-PROJ63.md) |
| [第三方许可](docs/第三方来源与许可证.md) | 内核、调度工具、校名与校徽素材的来源 |
| [AI 辅助说明](docs/AI辅助开发说明.md) | 工具参与范围和队员复核事项 |
