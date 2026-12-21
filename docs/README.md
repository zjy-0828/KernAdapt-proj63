# KernAdapt-PI 资料索引

新疆大学 -xju- 队 · Proj63「Linux 锁优先级传递」

[项目首页](../README.md) · [作品文档](../proj63-Linux锁优先级传递.md) · [评审速查](proj63/JUDGE_QUICKSTART.zh.md) · [赛题原文](../evidence/proj63/2026-12-06-route-review/official/live-topic.json)

## 从结论查到实验

三类锁在 x86-64 Linux 6.18 客体中验证。各行采用独立的镜像与比较基准。显式线程态 rwlock 仅用于允许睡眠的调用点。

| 核对问题 | 看哪组记录 | 核对依据 |
| --- | --- | --- |
| 取消后保留谁的优先级 | 早期 Mixed 11 正向取消后，L2 先保留 59，交接后回到 89。Q 联合调试核的两条取消链均为 19→59→89 | [Mixed 11 快照](../log/mixed/docker-11/container-boot/snapshots.csv) · [Q 夹具](../tests/proj63/stage3/joint.c) · [联合验收](proj63/stage3/final.md#功能与工程复核) |
| 能否提前写入 | 两个登记槽逐个传递优先级，匿名读者仍计数。Q 覆盖 12 种可达配置和 4 种调试状态 | [读者与写排他](proj63/stage3/validation.md) · [配置矩阵](../evidence/proj63/2026-12-20-final/matrix.json) |
| 低优写者是否获服务 | 同期 128 个压力窗口中，R 有 39 个窗口零服务，Q 为 0 个。4 ms 是预约触发期限 | [Q 设计与边界](proj63/stage3/final.md) · [压力原表](../evidence/proj63/2026-12-20-final/Q.md) |
| 锁层等待变化 | 关闭 sched_ext，六项各取 12 对冷启动，与 Linux 6.18 原生锁比较 | [逐项原表](原生锁时延原表.md) · [计时资格](../evidence/proj63/2026-12-16-latency/acceptance/qualified.md) · [请求复算](../tests/proj63/latency16/review/from_git.py) |
| 调度动作何时生效 | 同锁核验后分别记录加片、选核、首跑和获锁 | [事件顺序](proj63/kernadapt-cooperation/qualification.md) · [八组消融](proj63/kernadapt-cooperation/tables/README.md) |
| 自适应策略何时回退 | 独立连续批中，FIFO 干扰下写者等待 P99 相对默认 PI 下降 44.35%。长读段因后台成本回退 | [三臂对照与代价](proj63/kernadapt-cooperation/continuous-tables.md) · [逐组记录](../evidence/proj63/2026-12-20-control/results/tables/) |

## 复现与限制

[代码与脚本](代码与脚本索引.md) · [构建环境](环境配置与复现.md) · [测试判据](测试与验收说明.md) · [性能代价与适用范围](已知问题与适用范围.md) · [英文索引](README.en.md)

Q 的[构建与回退](../kernel/patches/stage3/Q.md)使用独立补丁顺序。原生锁、协同消融、[分段记录](proj63/kernadapt-cooperation/holdout.md)和[连续控制](proj63/kernadapt-cooperation/continuous-replay.md)均使用各批的输入，不作为 Q 复测。

## 成员、工具与来源

- [三人职责](AI辅助开发说明.md)与[成果对应表](../proj63-Linux锁优先级传递.md#sec15)按岗位列示。本人确认与同伴复核记录单独保存在团队的内部交付材料中。
- [原始开发记录](AI辅助开发记录.md)保留当时的核对状态。Codex 直接参与 BPF、加载器、控制面和测试夹具的编写，参与实验编排、复算、图表与设计稿。另见[第三阶段工具分工](proj63/stage3/team.md)。未统计统一的代码或工时占比。
- [既有工作与本届增量](原作与本届增量说明.md) · [组件来源](../ATTRIBUTION-PROJ63.md) · [署名](../NOTICE.md) · [适用许可](第三方来源与许可证.md) · [独立 futex 投稿](社区投稿.md)
