# KernAdapt-PI 更新日志

## 2026-12-26　多读者与公平性增强

- 保留默认 Q 和 RC1。增加[公平准入与有界交接](../kernel/patches/stage4-enhanced/README.md)、[独立测试](../tests/proj63/stage4-enhanced/README.md)和两份[单独选用的 Linux 修正](../kernel/patches/stage4-upstream/README.md)。
- [专项报告](proj63/第四阶段专项研发报告.md)区分末位写者和逐读者进展，附[可复算记录](../evidence/proj63/2026-12-26-stage4/README.md)。性能验收仍为 HOLD。同步更新设计开发文档、技术报告和答辩稿，视频保留录制版本。
- [补充实验](../evidence/proj63/2026-12-26-stage4/supplement/README.md)核对 Q 与关闭扩展的 Q-OFF，保留 32 次串行启动的 26 次在线通过与 6 次失败。发布构建 5 个可执行节相同，实测性能保持 HOLD。

## 2026-12-25　资料索引与终审记录

补充候选标签入口，区分默认 Q 的两名登记读者与可选组锁的多读者验证范围。项目负责人已确认候选交付范围，第四阶段仍为 HOLD。详见[人工终审](proj63/stage4-hold.md#人工终审)。

## 2026-12-25　[proj63-v1.1.0-rc1](https://gitlab.eduxiji.net/T2026107559913807/project3328627-428799/-/tags/proj63-v1.1.0-rc1)

- 保留 Q 默认构建，新增可选的多读者同时继承、可睡眠线程态读写锁增强和任务上下文非睡眠读写锁。
- 新增[独立构建与复核方法](proj63/stage4-scoped.md)。第四阶段默认关闭，[验收记录](proj63/stage4-hold.md)单独列出检测器告警和性能限制。

## 2026-12-24　华为鲲鹏 ARM64 跨架构功能验证

- 增加[主视频与补充视频的章节索引](演示/README.md)。鲲鹏专项记录 12 月 23 日的三批测试，分别通过 6/6 次启动。
- 在[独立复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)解压后的 `arm64-kunpeng` 目录运行 `python3 -IB verify.py --all`，可核对每次锁交接的优先级和日志反例。
- [原作展示与协作材料](archive/upstream/README.md)按固定提交归档，当前演示目录保留本届 25 页答辩稿。

## 2026-12-20　KernAdapt-PI 的两批独立验证

- [写者预约 Q](proj63/stage3/final.md)记录受控 UDF 迁移、取消与恢复、同期压力结果及后台代价。
- [连续控制](proj63/kernadapt-cooperation/continuous.md)使用共同基线，保留选策、执行、评价和下一次启动的确认。

## 2026-12-18　proj63 锁优先级传递与协同调度

- 保留 Linux 6.18 三类锁、优先级传递和撤销的已有实现及[六项原生锁时延结果](../README.md)。独立的六核 KVM 环境开启 sched_ext。
- 在原 LockCoop 上核对锁、真实等待和任务代际，区分 PI 捐赠、额外时间片与选核。加入两名登记读者的受限协同与原控制面的批间配置。详见[设计与实验](proj63/kernadapt-cooperation/README.md)。
- 提供[离线复算与现场重测](../tests/proj63/kernadapt-cooperation/README.md)、[来源说明](proj63/kernadapt-cooperation/inputs.md)及图表。保留因热锁预检失败退出评定的[完整首轮档案](../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)。

## 稳定版与历史记录

- [x86-64 正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0) · [Q 专项验证](proj63/stage3/final.md)

## 原作 · 统一项目材料

- 更新 57 页项目演示、逐页讲稿与配音视频，补充章节跳转。
- 提供 90 页作品说明书和 14 页开发设计文档。
- 整理材料入口及章节导航。

## 原作 · 项目文档与协作入口

- 增加中英文项目首页、离线体验、架构与环境说明。
- 将性能结果连接到具体实验文件，说明不同批次与统计口径。
- 增加软件引用、研究资料导航和问题反馈表单。
- 完善贡献指南及维护方式，提供清晰的项目材料入口。

## 原作 · oa2026-submission — 2026-10-31

首个公开提交版本，包含 KernAdapt 控制面、LockCoop 与 FlowCausal 实现、构建脚本、实验数据、项目报告、演示文稿和视频。

[历史版本及演示资料](archive/upstream/README.md)
