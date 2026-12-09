# KernAdapt-proj63 项目进度看板

更新于 2026-12-09。新对话先读[固定路线图](PROJECT_ROADMAP.md)，再核对本页和本地分支。每个任务结束时登记状态、实际修改文件或提交、复现方法、验收结果、原始证据、未解决问题和下一项任务。后续状态只更新本页，路线变更须经用户批准。

## 当前研发主线 · PI 生效后的增量收益（进行中）

Completion G 是主研究候选。当前继续 Phase 3/4。既有工程复验与打包是并行工作。原生 PI 提升 L 后，L 仍可能等待不能由锁链识别的普通服务者 W；在共享 DSQ、同核后台竞争下为 W 派发可降低 H 的尾等待。相对原生 PI 的整体联合验收仍未通过。

| 候选/条件 | 实测结论 | 决策 |
|---|---|---|
| G，上一轮同区组对原生 | P99配对中位下降78.7%；典型等待2.47倍，进程组CPU/请求2.94倍，无争用锁对成本1.071倍，超过1.05上限 | 保留主候选；优化 L/H 成本、后台进度、无争用成本 |
| 本轮修正后 B/G/J/K，每臂六靴 | H典型等待分别165/392/383/222µs，P99分别3823/925/815/452µs；进程组CPU/请求682/1980/2328/1197µs | J/K只作研究对照。K/B 配对典型等待1.35倍、CPU 1.79倍、较慢后台速率0.918，未过联合门槛 |
| LockBoost × PI | 既有真实捐赠窗中已观察RT接管；普通等待的有效加片已有证据 | 保留任务：在捐赠退出、剩余等待者变化处核验同锁加片、有效运行与公平性 |
| LockNest × PI | 观察到EXT放置与RT边界。已核实Windows物理16核32线程，嵌套客体未建立可证的独占物理兄弟映射 | 保留任务：在目标机核对实际迁移、后继运行与同核干扰后再改放置 |

已完成独立进度分支 proj63-completion-tick（f9ca00b）：持续竞争768/768次要到tick时截短当前片，典型等待比G高3.86倍；自然推进128次抢占为零。保留G。下一项直接以G为基线，在四臂相同的证据采集方式下，分离 L/H 的捐赠核验、唤醒和恢复成本；用可关联到请求的执行/完成反馈检查是否能省掉一次多余操作，并再次检查背景最低速率和无争用成本。保持原生/学长/G对照、冻结判据和失败记录。[本轮原始指标](evidence/proj63/2026-12-09-completion-progress/second/boots.csv) · [线程分段诊断](evidence/proj63/2026-12-09-completion-segments/README.md)

## Phase 1 · 本地功能验收完成

普通 mutex 的基础与链式 PI、多等待者、撤销恢复、同线程重试、Boost 和 Nest 原有路径均已验收。最终 12/12，537 次可归因加片，33 个负例。之前失败保留。[最终报告、证据与边界](evidence/proj63/2026-12-07-phase1-final/README.md)

## Phase 2 · 本地功能范围已验收

选定 rwsem 两读者槽顺序继承、换人、写者取消和溢出保护，混锁 24/24 场景，lockdep 6/6。最终工具的三种 rwsem 内核共 9/9，显式线程锁 8/8。只对可辨识持有者承诺已验证的继承；显式 rwlock 共享匿名读者没有任务级捐赠，原生 IRQ/BH 保留自旋语义。[rwsem 与混锁](evidence/proj63/2026-12-07-phase2-rwsem/README.md) · [最终候选与原生兼容](evidence/proj63/2026-12-07-phase2-rw/README.md)

## Phase 3 · 协同优化进行中，四模式功能已验证

四配置 16 次冷启动、128 次内核反转。观察到真实捐赠、调度类切换与恢复，捐赠窗无重复加片；普通等待仍能获得有来源的短加片。私有 futex 的 Nest 命中/回退 32/32，并以 sched_switch 验证实际 CPU；绑核内核 mutex 捐赠场景验证 RT 接管边界。启动配置不是动态切换编译宏。[四模式](evidence/proj63/2026-12-07-phase3-four-mode/README.md) · [同锁放置](evidence/proj63/2026-12-07-nest-placement/README.md) · [PI 与放置边界](evidence/proj63/2026-12-07-kernel-nest-boundary/README.md)

## Phase 4 · 性能验收进行中，原始本机基线已完成

候选调度器对应 241e823。28/28 靴、140 个负载窗口，8 次额外参数敏感性校准；预定筛选下三个候选均未晋级，留出复测保留参考配置，产品默认值维持原值。[参数、尾延迟与原始数据](evidence/proj63/2026-12-07-phase4-search/README.md)

- [固定内核工作量](evidence/proj63/2026-12-07-phase4-kernel/README.md)：16/16 靴，80 个具名等待。经典反转受益，双锁和多等待者未显示普遍收益。
- [观测开销](evidence/proj63/2026-12-07-phase4-observation-cost/README.md)：25/25 靴，无争用成本主要随普通 mutex 适配开启出现。目标硬件、各探针的独立成本仍待测。
- [数据库](evidence/proj63/2026-12-07-phase4-sql/README.md)：8/8 靴，组合臂 TPS 145.40、P99 87.79ms，原生 177.57、75.86ms。每臂两靴，结果限此负载。
- [后续候选对冻结功能的再回归](evidence/proj63/2026-12-07-phase3-four-mode/README.md)：原时间窗严格回归 11/12 和 10/12 均保留。独立准备屏障及串口完整性协议下 12/12，通过 1039 个有效加片。旧注销 panic 内核根因仍未确证。

截至 12 月 7 日，Phase 4 本地基线已完成，Phase 5 工程交付开始核验。四模式是内核宏与调度器的配置组合，状态转换证据限实际测试的锁、任务和平台。没有跨架构或生产性能验收。普通研发与局部可逆修复已获持续授权；重大技术路线变更、不可逆操作、远程推送及正式发布须报告确认。

## 12 月 8 日独立候选分支

从 `43dd7cb` 建立 `proj63-coop-candidate-1208`。普通 mutex 慢路观测、入队门控和放置各有独立提交，原 Phase 1 冻结标签指向 `ed0c8c9`。相对该日开发起点，产品源码改动集中在 LockCoop 的 BPF 程序和加载器，内核新增独立慢路补丁。FlowCausal 和资源控制面沿用已有实现。

| 项目 | 状态与证据 |
|---|---|
| rwsem 可复现性 | 已恢复 25 个原件。43 份顶层清单通过，两个独立工作区的 replay、QEMU live 均通过。[恢复报告](evidence/proj63/2026-12-08-rwsem-restoration/README.md) · [空 HOME、新 QEMU 与固件的全新克隆实跑](evidence/proj63/2026-12-08-rwsem-independent-runtime/README.md) |
| 普通 mutex 热路径 | 12 靴严格回归通过。相同 ELF 去掉无争用加锁探针后，加解锁成本显著降低。解锁仍受观测，FIFO 等待尚无稳定改善。[原始数据和不利结果](evidence/proj63/2026-12-08-mutex-fastpath/README.md) |
| PI 与放置 | 统一候选通过三类锁和跨锁夹具；可选 idle-prev 的跨核样本 8/8 留在原 CPU，短临界区吞吐与尾延迟出现退化。继续默认关闭。[放置与多锁实验](evidence/proj63/2026-12-08-nest-idle-prev/README.md) |
| 原生 rwlock_t | 独占线程态语义、共享匿名读者、原生 IRQ/BH 三项分别列证据；不宣称原生全上下文 PI。[语义与设计依据](docs/proj63/候选协同机制与支持边界.md) |

正式应用候选 E 只启用普通 mutex 慢路观测。KVM 五组共 25 靴，23 靴满足完整原始证据判据，D/E 的三个共同有效区组单列。原始组合、实验期附加策略和未运行的消融都保留原状态。[五组数据、失败样本与一键复验](evidence/proj63/2026-12-08-candidate-sql/README.md) · [快路成本独立复验](evidence/proj63/2026-12-08-fastpath-independent/README.md) · [Dockerfile 干净构建范围](evidence/proj63/2026-12-08-clean-container/README.md) · [RISC-V 内核夹具](evidence/proj63/2026-12-08-riscv64-writer-gate/README.md)

目标架构验证限定在 R3 四宏内核。RISC-V 四核 3/3 冷启动完成，LoongArch64 的 ELF/EFI 镜像均已构建，冷启动停在 EDK2 断言。最终 E 加载器是 x86-64 产物；两种目标架构均待原生加载与实测。[LoongArch 失败证据](evidence/proj63/2026-12-08-loongarch64-writer-gate/README.md) · [加载器 ABI 审查](evidence/proj63/2026-12-08-candidate-target-abi/review.md)

## 后续阶段入口

| 阶段 | 启动条件 | 验收目标 |
|---|---|---|
| 2 · rwsem 与 rwlock | Phase 1 验收并冻结 | 复核已有证据，补齐读者、取消、溢出和上下文边界，冻结三类锁功能范围。 |
| 3 · PI 与 LockCoop 协同（必做） | Phase 2 通过 | 四种模式的条件、转换、退出及真实运行证据，覆盖 LockBoost、LockNest 与调度类交互。 |
| 4 · 性能与参数（必做） | Phase 3 通过 | 四组固定负载对照、原始数据、吞吐与尾延迟、CPU 开销及不利结果。 |
| 5 · 工程交付 | Phase 4 通过 | 干净环境构建、内核运行、全套回归、实验复现与许可证核查。 |
| 6 · 最终冻结 | Phase 5 通过 | 稳定标签、归档、设计文档、视频与提交材料；正式归档由队伍执行。 |

### 应用性能复核，2026-12-08

新增普通 mutex 可选释放过滤（258aff0），并在独立本地工作树保存逐次 MariaDB、SQLite、源码恢复和 Nginx 实测。微基准无争用成本下降 53.41%，真实应用联合验收尚未达标。六阶段路线与已有冻结版继续适用；当前建议保持候选可选，目标拓扑的应用验收待完成。[实际结果、失败记录、复现入口及分支索引](evidence/proj63/2026-12-08-applications/README.md)

2026-12-09，Phase 3/4 补测：真实 RT 捐赠与显式异步完成依赖。四组 24/24、3072 次捐赠恢复；有界 helper 派发显著改善原版 LockCoop 排队，未通过相对原生 PI 的联合门槛。保持可选。[源码、独立审查、指标和复算入口](evidence/proj63/2026-12-09-completion/README.md)

2026-12-09，明确共享DSQ普通唤醒的20ms等待根因。新预算和身份验证完成54次正式冷启；G相对原生改善P99但典型等待和CPU仍较高。[完整判定](evidence/proj63/2026-12-09-completion-next/README.md)
