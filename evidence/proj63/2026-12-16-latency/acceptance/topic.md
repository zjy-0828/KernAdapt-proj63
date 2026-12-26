# proj63 赛题要求与验证结果

对照依据为[西北区域赛官方目录](https://os.xtnl.org.cn/#/sList?TYPE=26OS_XB)在 2026 年 12 月 6 日返回的 [proj63 原始记录](../../2026-12-06-route-review/official/live-topic.json)及[请求参数](../../2026-12-06-route-review/official/request.json)。题名为《Linux 锁优先级传递》，出题单位华为，记录 ID 为 6ad97f754ef9b40dae12ba65。原件 SHA-256 为 `20497ead4650b86c2f5792c17df375a61bf4f9e6b46d35c4f8c25c018d373dbe`，已复核。12 月 17 日访问官网需要 JavaScript，重新调用数据接口时 TLS 连接失败。[查询记录](topic-check.json)保留原请求与错误。本页的赛题对照以 12 月 6 日留存的版本为准。

## 赛题目标与考察点

| 原件字段 | 项目 | 验证结论 | 证据与限制 |
|---|---|---|---|
| info | mutex 优先级继承 | 已验证 | 普通 mutex 复用内核 rtmutex，按实际等待关系传递。验证剩余捐赠、链式撤销、交接顺序与最终恢复。[CHECK、CHAIN 原件](../checks/selected-diag.txt) |
| info | rwsem 优先级继承 | 已验证写者和两名登记读者 | 写门及两名已登记读者可接收捐赠，默认配置依次处理读者的等待关系，匿名读者继续由物理读计数保护。未承诺向任意多读者同时捐赠。[降级、取消、末读者与混合准入](../checks/README.md) |
| info | rwlock 优先级继承 | **显式线程态已验证，原生自旋路径保持原语义** | 读写调用点须允许睡眠并明确选用项目类型。普通非 RT `rwlock_t` 仍为原生自旋，禁抢占、IRQ/BH 状态已检查。没有给原生全上下文增加透明继承。[接口边界](../../../../kernel/patches/latency16/README.md)与[后端分解](../backend/README.md) |
| info | 内核宏控制 | 已验证五项同开及同关 | [F 生效配置](../checks/selected-core.config)、[Z 生效配置](../checks/disabled.config)、[Z 兼容性](../checks/README.md)。两者采用相同冻结锁源码。没有遍历全部合法组合。 |
| feature | 继承与传递 | 已验证指定关系 | 双锁链检查桥接任务和持有者。最高优先级取消后，仍存活的次高捐赠保留。两名读者同时接收捐赠需要额外服务，独立评价。[诊断摘录](../checks/selected-diag.txt) |
| feature | 实时性 | 已测等待分布及观测窗口内的任务进展 | [实验报告](../README.md)、[分位数与最大值](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/latency.csv)、[全部降幅与资格](effects.csv)、[受压进展](../checks/README.md)。没有证明硬实时上界、任意竞争下无饥饿或全部场景加速。 |

五项配置均以 `CONFIG_PROJ63_` 为前缀，均要求非 PREEMPT_RT。MUTEX_PI 还要求关闭 SCHED_PROXY_EXEC。MUTEX_PI 和 RWSEM_PI 分别选择 RT_MUTEXES。RWSEM_READER_PI 依赖 RWSEM_PI。RWLOCK_PI 依赖 RWSEM_PI。RWLOCK_READER_PI 依赖 RWLOCK_PI 和 RWSEM_READER_PI。原生 rt_mutex 的优先级继承独立于项目开关。

## 官方建议及可选项

题面 target 将下列内容列作建议，未规定必须战胜原生锁的场景数或百分比。5% 预检和读钟条件均为项目内部门槛。

| 项目 | 状态 | 验收依据或后续处理 |
|---|---|---|
| 使用题面建议的内核基线 | 完成一个上游版本 | 上游 Linux 6.18，x86-64 SMP 可抢占非 RT。没有将结果外推到 4.19、5.10、其他架构或实板。 |
| 描述并实现算法 | 完成 | [基础补丁](../../../../kernel/patches/p0-1215/patches.sha256)和[24 个锁层补丁](../../../../kernel/patches/latency16/series)按规定顺序应用。[选择理由](freeze.md)及[设计与失败假设](../../../../tests/proj63/latency16/candidates.md) |
| 编译、安装和运行 | 完成编译和隔离运行，未验证系统安装 | 仅含锁实现的内核已完成链接，诊断与计时内核由 QEMU/KVM 直接加载。未改宿主内核、启动项或发出安装命令。[复现](../reproduce.md) |
| 提供原生锁时延比较 | 已完成，按场景检验计时条件 | 以 Linux 6.18 的普通原生锁为基准，分别报告默认配置和启用辅助服务的等待分布。[六项代表性场景](showcase.md)均通过计时检验。[资格与统计](quality.csv) |
| 提交社区主线 | 可选，尚未投递 | 当前实现与测试保存在项目仓库。社区提交需按各子系统要求单独审查。 |
| 辅助服务与机制对照 | 本队可选增强 | L 每个启用实例增加一个 FIFO50 任务。[单独结果](service.md)与 F 默认路径分开。普通 rt_mutex、宏关、后端控制用于解释测量。 |

## 适用范围与来源

- 主要工作包括三类锁的[内核实现](../../../../kernel/patches/latency16/README.md)、[竞争场景与测量程序](../../../../tests/proj63/latency16/bench.c)和[独立复算](../../../../tests/proj63/latency16/review/six.py)。调度协同、工作流调度和资源管理作为扩展模块介绍，未计入原生锁的等待时延对照。
- [技术文档第 16 节](../../../../docs/archive/proj63-Linux锁优先级传递.md#sec16)与[来源清单](../../../../docs/ATTRIBUTION-PROJ63.md)分别说明 Linux 内核机制、KernAdapt 各模块、参赛工作和 AI 辅助范围。[往届作品的公开数据复算](../../../../tests/proj63/latency16/prichain.md)单独列出，未用作本项目实测值。
- 题面 license 字段列出 GPL-2.0。内核代码与其他模块按各自文件的许可及署名使用，详见[第三方来源与许可](../../../../docs/第三方来源与许可证.md)。题面 require 字段包含往届年份，参赛资格和材料要求仍应以本届章程为准。
- 本表汇总项目技术验证。显式线程态读写锁的适用范围、比赛环境与最终验收由赛区认定。
