# Phase 1 冻结前回归定位记录

候选 e52b53f，学长原版使用本地 GitCode origin/main 快照 c69ae749。实验环境为四核 x86_64 QEMU TCG、Linux 6.18。运行目录为 ~/proj63-vm-stage1/phase1-final.TBtum6。原始串口、启动参数、镜像身份和失败输出见 raw.tar.gz。前两轮历史仍在各自的 evidence 目录。

## mutex 回归

使用上一轮归档的两份内核、最终工具与 initramfs，按上一轮 README 的 run.py --retry 重新冷启动 12 次。按 route-stage1/audit.py 的 inspect 逐靴复判，11/12 通过。07-pi-trace 的普通 EXT trial=2 失败。owner=230，tick 事件在 3704132270 ns 加片 500000 ns；第一条同锁同 owner 的合格等待记录在 3704211230 ns。相差 78960 ns。地址、后端、优先级、动作位置及增量均符合，失败项是动作时尚无可关联的 pending。Astra 已从串口独立复核。这个失败阻止冻结。

## 原有模块分别对照

从原版 git archive 编译组合调度器，用现有构建脚本相同的三个 WSL ABI 名称适配，保存了构建差异。原版和候选通过原有组合入口使用 futex/short，各在宏关和宏开内核运行。候选宏开时还打开 --mutex-pi。原版没有此选项。每格一靴、八轮原 FIFO 加相同 owner_progress_bench pthread convoy。下表为整靴最终计数。

| 版本／内核宏 | LockBoost 短加片 | LockNest locality 命中 | LockNest 回退 |
|---|---:|---:|---:|
| 原版／关 | 20 | 467 | 156 |
| 候选／关 | 24 | 457 | 140 |
| 原版／开 | 18 | 424 | 134 |
| 候选／开 | 68 | 455 | 194 |

四靴正常退出。本对照验证在同一原负载下短加片路径和 Nest 放置选择、回退均仍可触发。计数不能证明性能等价、每次选择后的实际 CPU 或覆盖所有 profile。候选的严格逐事件 LockBoost 归因仍有上述阻断项。

## 待批准的最小方案

在 scx/lockcoop_mutex_pi.bpf.h 的 lc_mutex_begin 中，普通等待分支当前先 add_waiter 发布压力，再经 anchor 和统计后记录 LC_PI_WAIT。另一 CPU 可在这两者之间进行 tick。这是与实测顺序相符的假设，单条记录不能证明该次动作的因果来源。建议先在原夹具诊断模式对同锁、等待者、owner 记录压力发布时间界限和 tick 的实际压力来源，区分新等待、既有压力或来源缺失。若证实仅是取证先后差异，调整观测时间点，并区分等待已确认与压力已生效；若发现无有效压力却加片，单列调度缺陷重新审批。保留当前严格判据，增加拒绝无关联加片的负控，复跑相同预设矩阵。未实施任何修复。
