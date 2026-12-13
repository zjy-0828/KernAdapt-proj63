[![新疆大学校徽与中英文校名 · Xinjiang University](img/xinjiang-university.png)](img/xinjiang-university.svg)

# proj63-Linux 锁优先级传递

> - **赛题**　`Linux 锁优先级传递`
> - **队名**　`-xju-`
> - **成员**　`周璟逸`、`李睿林`、`程杨旭辉`
> - **学校**　`新疆大学`
> - **作品**　`KernAdapt`

2026 年全国大学生计算机系统能力大赛 · `操作系统设计赛` · 西北区域赛 · 功能挑战

[**`项目设计文档`**](proj63-Linux锁优先级传递.md) · [复现手册](docs/环境配置与复现.md) · [测试记录](log/README.md) · [适用范围](docs/已知问题与适用范围.md) · [来源](NOTICE.md)

## 项目描述

当高优先级任务 H 因锁阻塞时，持锁者可能又在等待另一把锁。此时只提升第一位持锁者，最内层的阻塞仍可能持续。KernAdapt 将普通互斥锁、读写信号量与线程态读写锁接入 Linux 优先级继承机制，由 LockCoop 观察实际等待和调度类变化，核查持锁者何时需要额外执行机会。

**撤销一份等待后，剩余的优先级应该是多少？** 在一次跨锁实测中，H 取消请求后，内层持有者 L2 从 19 恢复到 59。此时 L1 仍在等待它。直到 L2 交出写锁，优先级才回到基础值 89。图中的线程和数值来自同一次启动。

![跨锁取消后按仍有效的等待关系逐级恢复](img/mechanism/mixed-cancel.svg)

[原始快照](log/mixed/docker-11/container-boot/snapshots.csv) · [串口记录](log/mixed/docker-11/container-boot/01-11.serial.txt) · [测试程序](tests/proj63/mixed-vm/fixture.c)

## 实现内容与完成情况

验证平台为 Linux 6.18，运行于 x86_64 QEMU，未启用 `PREEMPT_RT`。

| 功能 | 状态 | 复核入口 |
|---|---|---|
| 普通 mutex 优先级继承、多级传递、撤销 | 宏关与宏开各一次冷启动，共 14/14 个场景通过 | [实现](kernel/locking/mutex/README.md) · [记录](log/mutex/cold-off-on/) |
| rwsem 写持有者与选定读者继承 | 已验证写者和两名登记读者。饱和写压下仍有低优先级写者等待过久 | [实现](kernel/locking/rwsem/README.md) · [记录](log/rwsem/cold-on/serial.txt) |
| 线程态 rwlock 读写继承 | A/B/C 共 6 次双、三读者启动，另有 6 次兼容回归。两个登记读者依次继承，匿名读者仍约束排他 | [V5 构建与实现](kernel/locking/rwlock/README.md) · [记录](log/rwlock/) |
| 跨锁传递 | mutex 与 rwsem 双向传递及撤销，容器内和宿主 QEMU 各 3/3 | [实现](kernel/locking/mixed/README.md) · [记录](log/mixed/docker-11/) |
| 内核宏与可编译性 | 分组提供完整配置、补丁顺序与构建清单。Mixed 11 已在 Docker 独立重建 | [宏配置](kernel/configs/README.md) · [补丁顺序](kernel/patches/README.md) |
| PI 与 LockCoop | 严格调试 C 客体中 4 次捐赠、4 次恢复，同一持有者在捐赠窗口内额外加片 0 次 | [在线判读](tests/cooperation/README.md) · [逐窗口结果](log/cooperation/current-c-workload.json) |
| 原生时延对照 | 历史同源 mutex 反转实验 20 对，H 等待中位数从 14.609 ms 降到 1.403 ms。不同锁的结果见正文 | [逐场结果](evidence/proj63/2026-12-06-mutex-chain/summary.csv) · [负面结果](log/negative/README.md) |

原生自旋型 `rwlock_t` 的中断语义保持不变。线程态 API 需要显式迁移。当前 C 的在线结果限于单线程 TCG 功能测试。另行启用的 [rwsem 写者取消原型](log/cooperation-cancel-v2/README.md) 与默认 C 分开计数。历史暖读尾延迟收益尚未通过后台公平性与动作计数的联合验收。

## 快速复现

在 Linux 工作目录运行。第一组使用随仓库保存的原始证据。

~~~bash
make check-env
make replay-mixed
grep 'P63M case=cancel' log/mixed/docker-11/container-boot/01-11.serial.txt
~~~

逐行读取 `phase` 和 `e2`。预期在 `chain`、`cancelled`、`transfer` 三个阶段依次读到 19、59、89。再运行 `make verify` 校验完整性，或运行 `make test-all` 复算所有专项并回归原有模块。

| 方式 | 默认输入 | 执行 |
|---|---|---|
| 离线复算 | 已保存的真实串口与配置 | `make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation` |
| 现场启动 | 预先构建的内核与 QEMU 环境 | 按[复现手册](docs/环境配置与复现.md)设置路径后运行 `make demo-cooperation` 等目标 |
| 独立构建 | 原版 Linux 6.18 源码包与静态 BusyBox | 按[三级复现步骤](docs/环境配置与复现.md)依次构建 Docker 镜像、Mixed 11 内核和测试客体 |

## 仓库文件树说明

以下列出本届赛题的主要入口。内核采用增量补丁交付，原作各模块继续使用原有源码路径。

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

- [普通 mutex 补丁](patches/proj63/ordinary-mutex-pi.patch) · [双锁测试](tests/proj63/mutex-vm/proj63_fixture.c) · [链式判据](tests/proj63/mutex-vm/chain_checks.py)
- [rwsem 写者补丁](patches/proj63/ordinary-rwsem-pi.patch) · [登记读者补丁](patches/proj63/rwsem-reader-pi.patch) · [同锁判读](tests/proj63/route-stage3/audit.py)
- [线程态 rwlock V5 完整补丁](kernel/locking/rwlock/linux-6.18-v5.patch) · [双读者审计](tests/rwlock/audit_typed_reader.py) · [头文件位置](include/linux/README.md)
- [LockCoop 内核侧](src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) · [用户态加载器](src/lockcoop/src/sched_ext/scx_lockcoop.c) · [窗口检查](tests/cooperation/validate-reader-workload.py)
- [原作与增量](docs/原作与本届增量说明.md) · [第三方许可](docs/第三方来源与许可证.md) · [AI 辅助范围](docs/AI辅助开发说明.md)

## 演示视频

## 其他说明

本作品基于 [KernAdapt 原作](https://gitcode.com/qq_51183872/KernAdapt) 增量开发。继承原作的 LockCoop、LockBoost、LockNest、FlowCausal 和资源控制面。优先级传播、撤销和调度类切换复用 Linux 能力。新增部分集中在三类锁接入、登记读者、跨锁判读与协同调度验证。具体范围见[作者与改动说明](ATTRIBUTION-PROJ63.md)。

[赛题目录](https://os.educg.net/#/sList?TYPE=26OS_XB) · [工程检查清单](docs/交接/评审清单.md) · [实验限制](docs/已知问题与适用范围.md)
