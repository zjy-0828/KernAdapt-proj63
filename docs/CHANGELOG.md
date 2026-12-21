# 版本记录

## 2026-12-20　KernAdapt-PI 的两批独立验证

- [写者预约 Q](proj63/stage3/final.md)记录受控 UDF 迁移、取消与恢复、同期压力结果及后台代价。
- [连续控制](proj63/kernadapt-cooperation/continuous.md)使用共同基线，保留选策、执行、评价和下一次启动的确认。

## 2026-12-18　proj63 锁优先级传递与协同调度

- 保留 Linux 6.18 三类锁、优先级传递和撤销的已有实现及[六项原生锁时延结果](../README.md)。独立的六核 KVM 环境开启 sched_ext。
- 在原 LockCoop 上核对锁、真实等待和任务代际，区分 PI 捐赠、额外时间片与选核。加入两名登记读者的受限协同与原控制面的批间配置。详见[设计与实验](proj63/kernadapt-cooperation/README.md)。
- 提供[离线复算与现场重测](../tests/proj63/kernadapt-cooperation/README.md)、[来源说明](proj63/kernadapt-cooperation/inputs.md)及图表。保留因热锁预检失败退出评定的[完整首轮档案](../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)。
- 五份根目录研发记录、Mixed 11 早期复核页和旧版材料提纲移至 [archive/proj63/development](../archive/proj63/development/README.md)，以下条目继续记录上游版本。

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

[历史版本及演示资料](../archive/upstream/README.md)
