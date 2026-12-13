# KernAdapt · proj63 Linux 锁优先级传递

2026 年操作系统设计赛西北区域赛　|　第一轮本地评审候选　|　Linux 6.18 x86_64

**从一条跨锁取消链开始。** 当高优先级线程撤销等待时，内层持有者的有效优先级从 19 回到 59。另一名等待者仍在排队。等内层锁释放后，持有者才回到基础值 89。下面三条命令能在不启动虚拟机的情况下核对原始记录。

~~~bash
make check-env
make replay-mixed
grep 'P63M case=cancel' log/mixed/docker-11/container-boot/01-11.serial.txt
~~~

[复现手册](docs/环境配置与复现.md) · [专项设计工作稿](proj63-Linux锁优先级传递.md) · [原始数据](log/README.md) · [验收说明](docs/测试与验收说明.md) · [已知问题](docs/已知问题与适用范围.md)

## 系统如何工作

在 [KernAdapt 原作](https://gitcode.com/qq_51183872/KernAdapt) 基础上，由 Linux 锁层维护等待、持有、继承和撤销。LockCoop 观察同一把锁的争用与调度类变化，在 EXT 有权调度时提供有界干预。[LockBoost 与 LockNest](scheduler/LockCoop/README.md) 保留既有职责，FlowCausal 和资源控制面独立运行。[系统图](img/architecture/README.md) · [撤销时序](img/mechanism/README.md)。

| 评审问题 | 核心实现 | 本轮证据及范围 |
|---|---|---|
| 普通 mutex 能否传递并逐级恢复 | [锁层入口](kernel/locking/mutex/README.md) | [开关两靴](log/mutex/cold-off-on/)共 14/14 场景，含多等待者、取消和双锁链 |
| 普通 rwsem 能否识别读者 | [读者槽与独占路径](kernel/locking/rwsem/README.md) | [本轮串口](log/rwsem/cold-on/serial.txt)中 FIFO 和读者路径均有见证，饱和公平性仍有限 |
| 两个读者能否依次接受捐赠 | [三配置同源 V5](kernel/locking/rwlock/README.md) | [六次独立启动](log/rwlock/)及另六次兼容启动。C 组两个登记读者依次 120→19→120，A/B 无对应捐赠；第三匿名读者仍约束排他 |
| 两种锁的方向与撤销是否正确 | [Mixed 11](kernel/locking/mixed/README.md) | Docker 从原包重建，四项产物哈希匹配。[容器 QEMU](log/mixed/docker-11/container-boot/)和[宿主 QEMU](log/mixed/docker-11/measurement/)各一靴、各三项通过 |
| 继承期间会不会额外加片 | [严格调试构建入口](tests/cooperation/README.md) | [当前 C](log/cooperation/current-c-workload.json)四个捐赠区间内未观测到重复加片。另见[历史内核四模式新启动](log/cooperation-legacy-matrix/audit.json) |

普通非 RT 原生 rwlock_t 仍保持自旋语义。读者 PI 需要显式迁移到受支持的线程态类型，不能在中断里用睡眠接口。当前 C 的联调成功范围为单线程 TCG 的功能验证。多线程 TCG 下的[异常记录](log/cooperation/workload-rwsem-mttcg.serial)仍需复查。

## 性能结论

![历史暖文件配对数据](img/experiment/warm256.svg)

历史 256 KiB 暖文件六对的 H 等待 P99 配对比中位数 0.169203，典型等待比 0.996461。负例中较慢后台线程速率只有原生的 0.755412，内部动作计数未闭合。该候选没有通过整体性能验收。当前 16 KiB 试验有效配对为零。[六对原始记录与复算](log/performance/README.md) · [负面实验](log/negative/README.md)

## 工程导航

- [内核补丁顺序](kernel/patches/README.md)和[头文件](include/linux/README.md)按目标定位。V5 与 Mixed 11 分开构建。
- [调度模块](scheduler/README.md)链接到 src 中的实际源文件。管理记录保留在开发分支的历史中。运行 make review-export OUT=/绝对路径/新目录 可从干净本地提交生成独立评审树及逐文件映射。
- [环境](envr/README.md)给出离线、已有镜像和容器干净构建三级入口。运行 make test-all 做回归，实时演示另行启动。
- [来源及许可](NOTICE.md) · [原作与增量](docs/原作与本届增量说明.md) · [AI 参与记录](docs/AI辅助开发说明.md) · [取景与答辩](img/demonstration/README.md)。正式报告、队员贡献核签、PPT 及本届百度网盘视频尚未完成。本地候选未经正式归档。

### 取消边界

[独立 C-cancel 诊断客体](tests/cooperation/README-cancel-online.md)上，持锁读者休眠时捕获真实信号、写者 -EINTR、读者 120→19→120 和 EXT→RT→EXT。持续运行的持锁读者仍有[五秒超时](log/cooperation/cancel/diagnostic/FINDINGS.md)。原 C 没有这项触发器，未将派生测试合并计数。

[另行启用的登记读者原型](log/cooperation-cancel-v2/README.md)在相同配置下修复了这组超时。LockCoop 在线时四次取消、两次不发信号获得写锁均通过。改动局限于独立派生版本，仍需验证解锁与信号竞争及并发复用。
