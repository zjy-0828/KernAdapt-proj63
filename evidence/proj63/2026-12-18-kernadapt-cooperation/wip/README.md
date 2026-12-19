# 历史记录 · 第 78 组中断现场

> 本页保留提交 `e4a3b7a` 时的进度。后续 21 组已按原顺序完成，见[分段复核结果](../../../../docs/proj63/kernadapt-cooperation/holdout.md)和[最终证据](../README.md)。下方历史预览及未完成状态只对应当时的快照。

2026-12-19（北京时间）按要求暂停新增实验，保存已有工作。此分支供接续研发和复核，未完成最终验收。原开发基准为 `cd8fd1f21c1cbea006d4436ff505e80a8b135623`。

- [六项原有 P99](../../2026-12-16-latency/README.md)及锁层记录保留。[同锁协同专项](../../../../docs/proj63/kernadapt-cooperation/README.md)的八组消融已跑完 560 次启动并做过复算。原始数据、预登记、计时未通过的项目和首轮撤回记录均保留在[上级目录](../README.md)。
- 七种独立输入的控制面验证为 **WIP**。98 组计划中 77 组有 `closed.json`，含 14 组预检和 63 组正式区组。第 78 组 `long-read/blocks/10` 仅完成观察，含未完成目标启动的现场文件。另有 EMFILE 加载失败与恢复记录。不可将部分结果作为完整样本，未完成启动不可计入。控制器与当时的客体进程已暂停。
- 完整留出统计、独立重建、专项总清单、完整离线重放及最终整包验收均未完成。首页、文档和脚本里的完整复核流程说明预期用法，本快照缺少后续输入。`make verify-coop`、`make verify-coop-quick` 和 `make verify-coop-data` 不能作为已通过的验收。队员分工和参赛使用范围待本人核实。
- `working-notes.tar.gz` 保存草稿、汇总和排版脚本，`report-preview.pdf` 为未完成的本地报告预览。草稿可能引用尚未生成的文件，完整实验以已归档的原始记录为准。

## 提取快照

在本目录执行，解包到新目录。`SHA256SUMS` 只覆盖这里的归档与预览。

~~~bash
set -eo pipefail
sha256sum -c SHA256SUMS
out=$(mktemp -d)
cat control.tar.zst.part-* | zstd -dc | tar -xf - -C "$out"
tar -xzf working-notes.tar.gz -C "$out"
printf '%s\n' "$out"
~~~

继续工作前保留现有目录和顺序，以 `control/plan.json`、各组的 `committed.json`、`closed.json` 和实际客体收据核对边界。避免覆盖部分启动或改动预登记条件。
