# KernAdapt-PI 资料索引

新疆大学 -xju- 队 · Proj63「Linux 锁优先级传递」

从[项目首页](../README.md)查看六页演示与视频状态。[作品设计文档](../proj63-Linux锁优先级传递.md)说明锁实现、配置、测量和分工。[赛题原件](../evidence/proj63/2026-12-06-route-review/official/live-topic.json)与[逐项核对](../evidence/proj63/2026-12-16-latency/acceptance/topic.md)区分题面目标和团队选择。

## 复现与验收

[评审速查](proj63/JUDGE_QUICKSTART.zh.md)给出只读命令。[环境配置](环境配置与复现.md)、[测试判据](测试与验收说明.md)与[适用范围](已知问题与适用范围.md)说明如何核对成功、拒绝和退化。每行使用该批自己的镜像、负载与基线。

| 核对对象 | 实现与复现 | 证据与限制 |
| --- | --- | --- |
| 写者预约 Q | [补丁顺序和回退](../kernel/patches/stage3/Q.md) · [专项测试](../tests/proj63/stage3-final/) | [最终技术验收](proj63/stage3/final.md) · [同期四臂结果](../evidence/proj63/2026-12-20-final/Q.md) |
| 双槽 R 与 UDF 适配 | [设计与取消](proj63/stage3/validation.md) · [历史复验](../tests/proj63/stage3-lab/README.md) | [R 验收](proj63/stage3/acceptance.md) · [压力分布](proj63/stage3/pressure-results.md) · [配置与原始索引](../evidence/proj63/2026-12-20-stage3/README.md) |
| 跨锁传递与取消 | [Mixed 11 夹具](../tests/proj63/mixed-vm/fixture.c) · [容器复现](proj63/MIXED11_REPRODUCE.md) | [传递方向](proj63/普通mutex与rwsem跨锁传递.md) · [优先级快照](../log/mixed/docker-11/container-boot/snapshots.csv) |
| 原生锁时延 | [锁层实现](../kernel/patches/latency16/README.md) · [六项复算](../tests/proj63/latency16/review/from_git.py) | [原表与代价](原生锁时延原表.md) · [原始统计](../evidence/proj63/2026-12-16-latency/acceptance/showcase.csv) · [计时资格与其他负载](../evidence/proj63/2026-12-16-latency/acceptance/qualified.md) |
| 同锁协同与动作消融 | [身份核验](proj63/kernadapt-cooperation/same-lock.md) · [复现实验](../tests/proj63/kernadapt-cooperation/README.md) | [全表](proj63/kernadapt-cooperation/tables/README.md) · [验收清单](proj63/kernadapt-cooperation/acceptance.md) · [拒收和负例](proj63/kernadapt-cooperation/failures.md) |
| 连续控制与回退 | [策略约束](proj63/kernadapt-cooperation/policy.md) · [独立复算](proj63/kernadapt-cooperation/continuous-replay.md) | [三臂结果与后台代价](proj63/kernadapt-cooperation/continuous.md) · [七种负载](proj63/kernadapt-cooperation/continuous-tables.md) · [逐组记录](../evidence/proj63/2026-12-20-control/results/tables/) |

- **取消方向**　Mixed 11 验证 mutex → rwsem 和 rwsem → mutex 的正常传递。信号取消验证的是前一方向。高优先级等待者退出后，末端持锁者保留中间任务的捐赠，有效优先级从 19 恢复至 59，交接后恢复至 89。
- **预约与代价**　4 ms 是 Q 触发预约等待的期限。同期 R 有 39/128 个压力窗口未服务低优写者，Q 为 0/128。Q 的最长完整等待为 7.524 ms，107 个窗口截止时仍有请求，随后排空。短窗高优等待 P99 和 H0 后台完成 P99 分别上升 10.87% 和 8.98%。两秒窗口中 R 已有服务的 7 对里，Q 的服务频率配对中位下降 49.74%。这些窗口来自有限次启动，不能推断通用时延上界。
- **实验分界**　原生锁六项在关闭 sched_ext 的镜像上测得。独立 FIFO 负载中，自适应 C 的写者等待 P99 相对默认 PI（A）下降 44.35%，相对固定增强（B）上升 0.43%。上述结果不计为 Q 复测。数据来自 x86-64 客体，指定架构适用性仍须单独核实。

## 工程、来源与作者

[代码与脚本索引](代码与脚本索引.md)连接[内核](../kernel/)、[调度器](../scheduler/)、[宿主控制器](../src/agent/lock_batch.py)、[容器配方](../Dockerfile)和[回归测试](../tests/regression/)。[日志目录](../log/README.md)与[实验档案](../evidence/proj63/)保留不同阶段的原始记录。

| 材料 | 阅读入口 |
| --- | --- |
| 团队职责与工具使用 | [团队分工与 AI 使用说明](AI辅助开发说明.md) · [原始开发记录](AI辅助开发记录.md) · [职责与交叉复核](../proj63-Linux锁优先级传递.md#sec15) |
| 署名与许可 | [原作与本届增量](原作与本届增量说明.md) · [代码来源](../ATTRIBUTION-PROJ63.md) · [署名](../NOTICE.md) · [原作引用](../CITATION.cff) · [根许可证](../LICENSE) · [第三方来源与许可](第三方来源与许可证.md) |
| 社区投稿 | [Patchwork 编号、投稿截图与邮件归档](社区投稿.md) |
| 历史材料 | [原作与演示归档](../archive/upstream/README.md) · [历史实验路径](历史报告路径.md) · [早期计划](../archive/proj63/development/README.md) · [版本记录](CHANGELOG.md) · [原作论文](../papers/README.md) |
| 使用指南 | [英文索引](README.en.md) · [原作控制面演示](../demo/README.md) · [原平台实验](实验结果来源.md) · [构建工具](构建与运行.md) |

原作的 MariaDB、OpenHarmony、RK3568 及早期数据库实验用于追溯设计与兼容性。它们不计入本届三锁时延成绩。分工表记录职责，实际贡献需对照代码、实验和个人复核记录。
