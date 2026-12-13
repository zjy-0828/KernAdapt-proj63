# proj63-Linux 锁优先级传递

> - **赛题**　`Linux 锁优先级传递`
> - **队名**　`-xju-`
> - **成员**　`周璟逸`、`李睿林`、`程杨旭辉`
> - **学校**　`新疆大学`

## 项目描述

KernAdapt 为 Linux 的互斥锁、读写信号量和线程态读写锁增加优先级继承支持。当高优先级任务被阻塞时，内核沿等待链提升持锁者的有效优先级。等待者取消请求或持锁者释放锁后，内核依据仍然存在的等待关系重新计算优先级。

LockCoop 跟踪同一把锁上的等待、捐赠和恢复，检查持锁者已获得优先级提升时，调度器是否又给它追加了时间片。三类锁的实现、调度时序和实验结果见[设计文档](proj63-Linux锁优先级传递.md)。

## 实现内容

测试环境为 Linux 6.18，运行于 x86_64 QEMU，未启用 `PREEMPT_RT`。

- **互斥锁（mutex）**　支持双锁传递、等待取消和逐级恢复。关闭和开启继承各冷启动一次，[14 个场景](log/mutex/cold-off-on/)全部通过。
- **读写信号量（rwsem）**　[读写时序](log/rwsem/cold-on/serial.txt)验证了写者和两名登记读者的继承。持续写竞争下，低优先级写者仍可能长时间等待。
- **线程态读写锁（rwlock）**　未登记的读者仍会阻止写者提前进入。[V5 测试](log/rwlock/)包含 6 次双读者或三读者启动，以及 6 次兼容回归。
- **跨锁传递**　mutex 与 rwsem 支持双向传递和撤销。[跨锁实验](log/mixed/docker-11/)在容器内和宿主机的 QEMU 上各通过 3 次。
- **内核开关**　每组实验提供独立的[内核配置](kernel/configs/README.md)和补丁顺序。Mixed 11 内核已在 Docker 中独立重建。
- **协同调度**　[单线程 TCG 测试](log/cooperation/current-c-workload.json)记录了 4 次捐赠和 4 次恢复。捐赠期间，LockBoost 未向同一持锁者追加时间片。

**适用范围**　线程态读写锁需要调用方显式迁移。原生自旋型 `rwlock_t` 的中断路径保持不变。另有一项独立的 [rwsem 写者取消实验](log/cooperation-cancel-v2/README.md)，结果单独统计。

### 跨锁取消时，谁还在等锁？

高优先级线程 H 等待 L1 持有的互斥锁，L1 同时等待 L2 持有的写锁。H 取消后，L1 仍在排队，因此 L2 的有效优先级从 **19 恢复到 59**。直到 L2 交出写锁，才恢复到基础值 **89**。内核优先级数值越小，优先级越高。

![同一次启动中，L2 的有效优先级随等待关系变化](img/mechanism/mixed-cancel.svg)

图中数值取自同一次启动的[优先级快照](log/mixed/docker-11/container-boot/snapshots.csv)。可在[原始串口](log/mixed/docker-11/container-boot/01-11.serial.txt)中按阶段核对。

### 性能对照

在历史的 [20 对 mutex 优先级反转实验](evidence/proj63/2026-12-06-mutex-chain/summary.csv)中，开启继承后，H 等锁时间的中位数从 **14.609 ms** 降至 **1.403 ms**。这组数据衡量内核继承的效果。LockCoop 在暖读负载上的尾延迟改善仍未通过后台公平性和动作计数的联合验收，详见[未达标实验](log/negative/README.md)。

### 快速复现

在 Linux 仓库根目录执行以下命令，使用已保存的串口数据复算跨锁取消过程。

~~~bash
make check-env
make replay-mixed
grep 'P63M case=cancel' log/mixed/docker-11/container-boot/01-11.serial.txt
~~~

依次检查 `chain`、`cancelled`、`transfer` 三个阶段的 `e2` 字段，预期为 19、59、89。

<details>
<summary>查看其他锁的复算命令、现场启动和独立构建步骤</summary>

~~~bash
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
make verify
make test-all
~~~

现场实验需要准备内核和 QEMU 环境。按[复现手册](docs/环境配置与复现.md)设置路径后，可运行 `make demo-cooperation`。独立构建还需准备 Linux 6.18 源码包和静态 BusyBox，再依次构建 Docker 镜像、Mixed 11 内核和测试客体。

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

## 演示视频

## 其他说明

本项目参加 2026 年全国大学生计算机系统能力大赛操作系统设计赛西北区域赛功能挑战，选题为 [proj63](https://os.educg.net/#/sList?TYPE=26OS_XB)。项目基于 [KernAdapt 原作](https://gitcode.com/qq_51183872/KernAdapt)，保留 LockCoop、LockBoost、LockNest、FlowCausal 和资源控制面。

| 资料 | 内容 |
| --- | --- |
| [测试记录](log/README.md) | 各次启动的串口输出、配置和校验清单 |
| [适用范围](docs/已知问题与适用范围.md) | 三类锁的支持边界、未达标场景和待验证平台 |
| [验收清单](docs/交接/评审清单.md) | 独立复核的步骤与通过条件 |
| [原作与增量](docs/原作与本届增量说明.md) | 原有模块、本届修改与实验来源 |
| [署名与来源](NOTICE.md) | 作者署名及[代码和数据归属](ATTRIBUTION-PROJ63.md) |
| [第三方许可](docs/第三方来源与许可证.md) | 内核、调度工具、校名与校徽素材的来源 |
| [AI 辅助说明](docs/AI辅助开发说明.md) | 工具参与范围和队员复核事项 |
