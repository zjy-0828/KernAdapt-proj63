# 阶段二 · MariaDB 端到端复核

**这个数据库负载宜保留原生配置。** 在同一 WSL/QEMU 环境中，PI 与 LockCoop 双开相对原生的吞吐配对中位数下降14.06%，六对同向。事务 p99 上升16.66%（五对升、一对相同），每次启动的最大延迟上升241.29%（六对均升）。八个客户端的完成次数更接近，但最少进展客户端的事务数也下降10.43%（六对均降）。历史裸机数据库的工作规模和设备不同，应独立解读。[全部配对结果](analysis/effects.csv) · [逐启动记录](analysis/boots.csv)

真实程序是 MariaDB 10.6.7、InnoDB 和 sysbench 1.0.20 的 stock OLTP read/write。36次计时冷启动、288个客户端共成功提交54,098笔事务，执行1,082,449条 SQL，发生30次错误码1213的事务重试，重连数为零。全部测量前四表校验和一致，测量前后行数一致。每个启动的客户端提交总和、sysbench 事务数及直方图频数相等。另有五次独立诊断冷启动用于识别线程与事件。[真实终端结果](demo-output.txt) · [正式串口](formal/) · [诊断串口](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/diagnostic)

![每组显示六次独立冷启动的实际值和中位数。双开的吞吐更低，最大等待多数更长，Jain 指数更接近一。](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/database-results.png)

## 六臂结果

每项给出六个独立冷启动的中位数。P50/P95 为 sysbench 对数直方图相应秩的桶中心。P99 使用标准报告的桶中心值，并与完整直方图独立对账。每靴最大值为单次事务计时器的实测最大值。Jain 根据该靴八个客户端的成功提交数计算。

| 策略 | TPS | P50 / P95 / P99（ms） | 最大（ms） | Jain | 最少客户端提交 |
|---|---:|---:|---:|---:|---:|
| 原生 | 269.66 | 28.67 / 41.10 / 47.47 | 61.34 | 0.997881 | 189.5 |
| 原生 + 原 LockCoop | 252.73 | 31.10 / 39.66 / 58.42 | 224.63 | 0.999696 | 183.5 |
| 仅普通 mutex PI | 262.33 | 29.19 / 43.00 / 49.66 | 67.36 | 0.997524 | 184.0 |
| PI + 原 LockCoop | 253.70 | 30.82 / 39.65 / 49.76 | 208.77 | 0.999730 | 180.0 |
| PI + 集成传感器，关闭调度动作 | 232.99 | 33.72 / 41.48 / 46.63 | 78.91 | 0.999940 | 173.5 |
| PI + 集成 LockCoop | 230.10 | 33.42 / 42.61 / 55.86 | 221.20 | 0.999824 | 168.5 |

区组差异按同一区组两个臂的相对变化再取六个中位数，和直接相除表中启动中位数的口径不同。单开普通 PI 相对原生的吞吐变化为−2.95%，四对下降、两对上升。单开原 LockCoop 的吞吐变化为−5.66%（六对下降），p99上升22.39%（六对上升）。双开相对仅 PI 的吞吐下降12.07%（六对下降），p99 上升12.53%（四对上升），最大值上升209.44%（六对上升）。[完整配对方向与范围](analysis/effects.csv)

该批还能区分两个运行设置。固定 PI 镜像和同一 LockCoop 二进制，仅打开阶段一的普通 mutex 接入，吞吐较 PI + 原策略下降8.05%（六对均降，区间−12.1%至−2.6%），p99 上升17.60%（四对升、两对降）。固定这项接入，启用原 Nest/Boost 动作相对仅保留传感器的吞吐变化为−1.34%（两对升、四对降），p99 上升21.99%（五对升），最大值上升164.51%（六对均升）。两种比较包含其运行时观测、维护状态和调度行为的联合作用，单次回调的 CPU 成本尚无独立估计。[逐对原值](analysis/pairs.csv) · [八客户端结果](analysis/clients.csv) · [原始延迟桶及频数](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/analysis/histograms.csv)

## 数据和协议

- 六种设置按六阶 Williams 顺序安排。每臂各位置出现一次，每个有向相邻组合出现一次。每靴的 Ubuntu 发行版数据库二进制、sysbench、普通阶段一调度器、Lua 脚本和初始数据库均来自同一个 93,326,336 字节的 initramfs。内核源树相同，正式两份 .config 仅 CONFIG_PROJ63_MUTEX_PI 一行不同。Linux 6.18、x86-64 QEMU 6.2 TCG、四个 vCPU、HPET，宿主亲和 12/14/16/18 为 WSL 可见的四个不同核。宿主的其他实验编译在计时期间停止。Windows 物理核映射、主机后台负载和目标设备性能仍有差异。[冻结计划](formal/plan.json) · [准备时的宿主状态](provenance/host-jobs.txt) · [唯一配置差异](provenance/single-config.diff)
- 复用 KernAdapt 的标准 OLTP read/write 工作，调整为4表×2000行、八线程、6秒。每靴先以单线程和固定随机种子完成32笔预热，再用 CHECKSUM TABLE EXTENDED 证实四表逻辑状态均相同。正式计时程序、服务端及 sysbench 同处客体。事务经本地 Unix socket 执行，数据与日志位于客体内存文件系统，InnoDB 缓冲池48 MiB，每提交刷日志设置为1。测量覆盖内存文件系统上的延迟，持久盘、网络客户端和更高并发的关系尚待单独验证。[KernAdapt 原标准事务入口](../../../src/agent/run_mariadb_sysbench.py) · [冻结的客体入口与参数](provenance/guest-init) · [数据库镜像输入](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/provenance/pilot05.inputs.json)
- 所有六臂均调用正常事务函数，Lua 扩展只记录每线程的成功返回与原重试钩子的错误码，在退出时打印。06-05-both 的1362次成功事务报告19,068读、5,442写、2,730其他及27,240总语句。sysbench MySQL驱动按受影响行数区分 WRITE 和 OTHER，成功且无影响行的更新可列 OTHER。解析保留实际分类，并检查读与“写+其他”的上下界、完整 SQL 和重试。直方秩用 sysbench 1.0.20 的四舍五入规则，输出桶中心已经过小数位舍入。部分并发退出行紧邻，内核 TSC 警告有时拼进用户输出，原始字节全部保留。每靴起止的当前时钟均为 HPET。[线程与重试记录](../../../tests/proj63/route-db/workload.lua) · [解析器](../../../tests/proj63/route-db/analyze.py)
- 两个纯内核配置保持系统默认调度。旧策略使用同一二进制中的既有 futex 路径及 short 配置，双开加入 --mutex-pi，传感消融另加 --sensor-only。SCX 臂逐靴检验了正常 attach、任务期间 enabled 及关机前正常卸载。正式未开逐事件诊断，原加载器按开机至退出报告系统聚合。六靴双开动作共3,104个 nest、146个 short，sensor 臂两者均为零。不能将这些动作全部归给 MariaDB 或某一个事务。[逐启动作用域数据](analysis/boots.csv)

## 哪些事件可以归给数据库

另起四靴，将 Linux 通用锁 contention_begin/end 预注册在任何应用与 SCX 运行前，在 sysbench 负载中部打开约2秒记录。只在前后两次 /proc 枚举均见相同 TGID、TID、出生时间且 exe 为 mariadbd 或 sysbench 时归给相应任务。所有四靴均检查四CPU buffer 无 overrun、commit overrun 或 dropped，窗口内实际存在的19至20个稳定服务端任务、10个稳定客户端进程内任务包含工作线程及运行管理线程。统计单位为内核事件，不是 SQL 请求。

| 配置 | 窗长（s） | 全机 begin/end 记录条数 | 稳定服务端任务 begin | 稳定客户端任务 begin |
|---|---:|---:|---:|---:|
| 原生 | 2.031 | 6 | 2 | 0 |
| 原 LockCoop | 2.010 | 340 | 95 | 74 |
| 仅 PI | 2.021 | 0 | 0 | 0 |
| 双开 | 2.012 | 208 | 62 | 42 |

双开窗口中62、42笔 begin 均为通用内核 SPIN 事件。原 LockCoop 窗口另有一笔客户端 WRITE 标记，其余也是 SPIN。这样的线程归属说明执行这些线程时观测到了内核锁争用。通用标记不足以识别具体的数据库逻辑锁、SQL 请求或阶段一的普通 mutex 适配器对象。表中每种配置只有一次机制诊断，事件率受几秒窗口影响，不能直接解释表中的吞吐差。[逐靴身份与窗口](diag-analysis/boots.csv) · [稳定任务分类](diag-analysis/events.csv)

第五靴单独启用集成适配器的事件记录，关闭 tracefs 采集。在2.012秒内部窗口，稳定身份覆盖20个服务端任务、10个客户端任务，见到2次涉及客户端的候选被拒绝。未观察到可归于这些任务的合格普通 mutex 等待、加片或优先级捐赠。适配器报告 lost=0、map_failed=0。此负载使用普通服务类，上一阶段在专用内核锁夹具上验证的真实加片和 FIFO 传递不能移作这个数据库的归因证据。[独立适配器原始串口](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/diagnostic/01-05-trace/serial.txt) · [同锁正例对照](../2026-12-07-mutex-action-fixture/README.md)

## 诊断失败和规避

原最小内核关闭文件锁。MariaDB Aria 启动报告无法独占控制文件，最早三次先导保留了相关原始输出。为两臂共同打开 FILE_LOCKING 和 POSIX_TIMERS 后成功，正式使用前重新校验两臂完整配置。原生第四次先导和集成/仅传感之后两次先导另列。[失败及先导串口](attempts/) · [数据库 ABI 变化](provenance/db-abi-native.diff)

首轮事后诊断在双开靴中同时运行适配器详细跟踪、在线注册 tracefs PID 过滤与事件，出现一次 int3 内核故障，其余三个首轮诊断均正常退出。故障发生在前置线程名单输出后、采样窗口开始标记前。原始调用栈为 MariaDB 线程 Unix socket 发送、唤醒、ttwu_do_activate，同镜像符号将异常位置落在 sched_wakeup tracepoint 静态调用处。该证据不足以在虚拟机静态调用更新、Linux tracefs 与产品实现之间作唯一根因判定。丢失的第四靴未作为“零事件”计入。修订诊断在加载调度器与数据库前设置 tracefs，运行期间仅开关缓冲，按稳定 TID 在宿主离线归类，并把适配器详细跟踪分到另一靴。修订五靴均正常退出。诊断期间其他实验可继续编译，其耗时不进入正式36靴。[初次失败原始栈](attempts/diagnostic-hot-attach/01-04-both/serial.txt) · [同镜像符号核验](attempts/diag-failure-symbol.txt) · [安全分开的诊断入口](../../../tests/proj63/route-db/diagnostic.py)

## 仓库入口

从仓库根目录执行 `make demo-proj63-db`，会在新的临时目录还原原内核和带数据的共同镜像，启动真实 MariaDB 和八个 sysbench 客户端，输出 TPS、P99、Jain 和串口。用 `DB_ARM=plain` 可选原生。执行 `make replay-proj63-db` 对已经入档的原始串口和预冻结输入进行离线重算，执行 `make show-proj63-db` 展示结果。[源码与部署](../../../tests/proj63/route-db/README.md) · [确切内核及 initramfs](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/product-replay) · [12个Ubuntu包来源和指纹](provenance/packages.json)

该仓库入口已从压缩归档重新还原两份内核和共同 initramfs，实跑双开一靴并正常关机，完成1351笔事务。它是演示入口的功能验证，未加入正式统计。[演示命令与实际输出](live-demo.txt) · [演示原串口](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-07-route-db/live-demo/serial.txt)
