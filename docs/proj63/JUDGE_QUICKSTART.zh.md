# KernAdapt-PI 评审速查

[项目首页](../../README.md) · [作品文档](设计开发报告.md) · [技术参考](../KernAdapt-PI-技术报告.md) · [演示视频与答辩稿](../演示/README.md) · [资料索引](../README.md)

**默认交付版本 Q** 支持跨锁优先级继承、登记读者依次继承和写者预约。[可选扩展](stage4-hold.md)支持多名登记读者同时继承，需另行应用补丁并启用相应接口。两者的验证记录分开保存。

**关闭增强的一致性**　当前 Linux 6.18 x86-64 发布构建中，Q-OFF 与 Q 的 686 项生效配置、8 种关键结构大小及 5 个可执行节的内容和地址一致。整份镜像仍有差异。历史调试构建 43 条行为记录一致。32 次串行补测中 26 次在线通过，等待与吞吐双方共同过筛分别为 1/7 与 4/5。[设计报告附录](KernAdapt-PI-设计开发文档.pdf#page=53) · [补测复核](../../evidence/proj63/2026-12-26-stage4/supplement/README.md)

**逐读者复核**　原 GROUP 中末位写者在 384 窗均获锁，仍有 84 窗至少一名读者未获锁。另测增强候选时，读者零服务由 204/1,236 变为 0/1,236。扩展默认关闭，性能验收 HOLD。[专项报告](第四阶段专项研发报告.md) · [PDF](KernAdapt-PI-第四阶段专项研发报告.pdf) · [独立补丁](../../kernel/patches/stage4-enhanced/README.md) · [复算说明](../../evidence/proj63/2026-12-26-stage4/README.md)

## 在参赛版中离线复核

在 Linux 文件系统中检出或解压参赛版，保留符号链接、执行权限和原始换行。Windows 检出请先看 [TAR 导出与 WSL 解包](../精简版复核.md#windows-与-wsl)。准备 Python 3.10 或更高版本、Git、GNU Make 和 GNU coreutils，在仓库根目录运行以下命令。

```bash
make review
```

也可运行 `python3 -IB scripts/check_compact.py`。成功时末行以 `Compact review passed.` 开头。该检查使用仓库内的记录复算时延、重建结果表并检查判定程序，不启动新内核。可选扩展的启动测试需按[独立构建步骤](stage4-scoped.md#复现)执行。

## 先核对当前锁层

| 核对问题 | 判读方法 | 记录 |
| --- | --- | --- |
| 内核开关是否能组合使用？ | 五项优先级继承（PI）开关受依赖约束。12 种可达组合分别在 4 种调试状态下验证，48 项全部通过。联合调试内核另在单次启动中完成 153,063 轮测试。 | [配置矩阵](../../evidence/proj63/2026-12-20-final/matrix.json) · [联合验收](stage3/final.md#功能与工程复核) |
| 多名读者持锁时，谁能获得提权？ | Q 最多登记两名读者，写者依次传递优先级。未登记的读者仍计入实际读计数，最后一人退出后写者才能进入。 | [读者登记与写排他](stage3/validation.md) |
| 八名读者能否同时继承？ | 八读者测试中，同一观测时刻获得提权的读者在 Q 下为 1 人，在可选组锁 GROUP 下为 8 人。该指标只描述继承范围。 | [可选扩展验收记录](stage4-hold.md#已验证的范围) |
| 可睡眠的读写锁用于哪里？ | Q 已提供显式线程态接口。GROUP 扩展该接口，SPIN 另提供任务上下文的非睡眠接口。原生 `rwlock_t` 保持原语义。 | [调用条件与限制](stage4-scoped.md#接口边界) |

## 在 UDF 中核对线程态读写锁

[作品文档第 6.2 节](设计开发报告.md#62-udf-凭据锁的迁移与挂载验证)记录了 UDF 载入 inode 和重挂载时如何共用 `s_cred_lock`。先看[整把锁的迁移补丁](../../tests/proj63/stage3/udf.patch)，再核对[启动摘要](../../evidence/proj63/2026-12-20-final/udf.json)中的 `counts` 和 `strict_20_each`。自旋与双槽后端（`spin` 和 `reader`）各有 20 次冷启动，`strict_20_each` 为 `true`。

在[写者等两名读者](stage3/udf.md#竞争判据)的双槽用例中，第一名读者退出后，第二名读者仍持有读权。写者必须等到第二名读者也退出才能进入。另见[无探针文件系统检查](stage3/final.md#功能与工程复核)。离线命令校验已保存的摘要，逐次重放还需原始串口日志。

## 再按取消后的等待关系读记录

**高优先级线程 H 取消请求后，末端持锁者为什么先恢复到 59？** 在早期跨锁用例中，L1 持有互斥锁 A，同时等待 L2 释放读写信号量 B。H 等待 A 时，L2 经 L1 继承了 H 的优先级 19。H 取消后，L1 仍等 B，L2 因此保留 59。直到 B 交给 L1，L2 才恢复到基础值 89。Linux 内核的优先级数值越小，优先级越高。

| 用例 | 复核要点 |
| --- | --- |
| [早期 Mixed 11 快照](../../evidence/log/mixed/docker-11/container-boot/snapshots.csv) | 查看 `chain`、`cancelled`、`transfer` 三行的 L2 有效值。正常传递验证了两种锁顺序，信号取消仅测互斥锁在外的方向。 |
| [Q 联合测试](../../tests/proj63/stage3/joint.c) | 互斥锁与读写信号量写锁互换内外顺序后，两条取消链均记录到 19 → 59 → 89。 |
| [双互斥锁协同 K4](kernadapt-cooperation/qualification.md) | 另一组实验中，H 取消后 X 和 L 都从 19 恢复到 120，X 仍要等待 L 释放 A。恢复普通优先级后，锁依赖仍然存在。 |

对照 [K4 第 0 轮串口截图](../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.png)，L 的可用时间片增加 1.8 ms。X 被派往 vCPU 1 后，仍要等后台任务 M 完成才首次运行。选核、首次运行和获锁是三个不同的时刻。

## 对齐基线和代价

**原生锁对照与连续控制实验均未复测 Q。** 前者测量锁层等待，后者比较调度策略。写者预约专项单独统计低优先级写者获得服务的机会。

| 实验与对照 | 主要结果 | 同时核对的代价 |
| --- | --- | --- |
| [六项原生锁对照](../原生锁时延原表.md) · 原生 N 对 F 或 L | 关闭 `sched_ext`。前五项用 F，末项用 L。六个场景各 12 对冷启动，等待 P99 均缩短，配对降幅中位数为 41.87% 至 71.49%。 | 读写混合场景中，L 启用了辅助服务但实际派工为零。写者等待 P99 降低 41.87%，所有任务完成时间 P99 上升 13.83%。 |
| [连续控制](kernadapt-cooperation/continuous-tables.md) · 默认 PI（A）、固定增强（B）、自适应（C） | FIFO 干扰下，C 的写者等待 P99 比 A 低 44.35%，比 B 高 0.43%。B 和 C 都使用了专用辅助服务。 | 长读段中，后台任务 M1 的完成时间 P50 比 A 增加 142.04%。12 组均在下一次启动回退，本次延迟仍计入结果。 |
| [写者预约](../../evidence/proj63/2026-12-20-final/Q.md) · 同期双槽对照 R 与 Q | 低优先级写者一次也未获锁的窗口从 R 的 39/128 减至 Q 的 0/128。 | Q 有 107 个窗口在截止时仍有请求未完成，随后全部完成。4 ms 为预约触发期限，实测最长完整等待为 7.524 ms。 |

时延变化先在每个区组内按对应基线计算，再取各组变化率的中位数。[Q 的逐窗口数据](../data/q-windows.csv)中，同一次启动可产生多个窗口。128 个窗口不能当作 128 次独立启动。核查原始 Q 专项包另需[团队保存的原件](../复核入口与证据范围.md#q-专项的逐窗复核)。

## 鲲鹏 ARM64 补充验证

在鲲鹏 ECS 上原生编译 Linux 6.18，通过 QEMU TCG 启动 ARM64 客体。对照[补充视频 06:24 与 07:18](../演示/README.md#鲲鹏-arm64-补充片)，观察 X 释放 A、仍持有 B 的时刻。[录制串口](../../evidence/proj63/arm64-kunpeng/recording/1-chaincheck.serial)中，仍有线程等待 B 时保留 44（`case=0`），两名等待者均撤销时恢复到 79（`case=1`）。

```bash
python3 -IB evidence/proj63/arm64-kunpeng/verify.py --all
```

[正式、复跑、录制三批](../../evidence/proj63/arm64-kunpeng/README.md)各有 6 次启动通过。视频 09:00 的反例只修改临时副本。判定程序应检出 `FAIL handoff`，复核脚本确认拒绝该副本后返回 0。此处验证跨架构功能，第四阶段扩展仍待 ARM64 实机验证。

## 向下追溯

下列命令均从对应工程根目录执行。若需回放完整启动记录，先按[恢复指南](../精简版复核.md)取得完整研究工程。恢复后离线回放建议另留 2 GiB 临时空间。

| 材料 | 命令 | 用途 |
| --- | --- | --- |
| 参赛版 | `python3 -IB scripts/review_release.py` | 核对配置、预约窗口、控制决策与四项代价。正值表示数值增加。 |
| 参赛版 | `python3 -IB tests/proj63/latency16/review/from_git.py` | 复算六项原生锁等待 P99。正的降幅表示等待缩短。 |
| 参赛版 | `python3 -IB kernel/patches/stage3/prepare.py --input review` | 检查 R 基础补丁。构建 Q 还须按[构建说明](../../kernel/patches/stage3/Q.md)应用 `first4.patch`。 |
| 完整工程 | `python3 -B tests/proj63/kernadapt-cooperation/show.py trace` | 查看 K4 第 0 轮调度事件。 |
| 完整工程 | `make verify-control-continuous` | 回放 98 个区组，含 14 个预检区组和 84 个正式区组，复核计时、决策、配对与回退。 |

- **实验范围**　[六核调度协同](kernadapt-cooperation/README.md) · [分段实验](kernadapt-cooperation/holdout.md) · [连续控制](kernadapt-cooperation/continuous.md) · [计时与负载限制](../已知问题与适用范围.md)
- **复核与构建**　[输入范围](../复核入口与证据范围.md) · [配对与后台代价](../测试与验收说明.md#审查配对与后台代价) · [构建环境](../环境配置与复现.md)
- **发布附件**　[x86-64 正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0) · [鲲鹏专项](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-arm64-20261223) · [鲲鹏独立复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)
- **成果归属**　[团队职责与 AI 使用](../AI辅助开发说明.md) · [来源与许可](../ATTRIBUTION-PROJ63.md) · [独立自测试投稿](../社区投稿.md)
