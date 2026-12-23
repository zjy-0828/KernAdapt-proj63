# KernAdapt-PI 评审速查

[正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0) · [项目首页](../../README.md) · [作品文档](../../proj63-Linux锁优先级传递.md) · [演示视频与答辩稿索引](../演示/README.md) · [资料索引](../README.md)

在仓库根目录执行 `python3 -IB scripts/review_release.py`，可从表格核对配置、预约窗口、控制决策与四项性能代价。[可用命令与输入范围](../复核入口与证据范围.md)

## 先核对当前锁层

[Q 联合验收](stage3/final.md#功能与工程复核)记录了 12 种可达 PI 开关组合 × 4 种调试状态，[48/48](../../evidence/proj63/2026-12-20-final/matrix.json) 通过。联合调试核单次长稳 153,063 轮。两条实测跨锁取消链的末端任务均从 19 恢复到 59，交接后回到 89。[压力窗口](../../evidence/proj63/2026-12-20-final/Q.md)另行统计，4 ms 是预约触发期限。

在 Linux 或 WSL 的仓库根目录执行下列离线命令。使用 Python 3.10 及以上版本和 GNU Make，临时空间建议预留 2 GiB。无需网络或启动客体。

| 命令 | 可核对的内容 |
| --- | --- |
| `python3 -IB kernel/patches/stage3/prepare.py --input review` | R 底座补丁与回执。Q 还要按[独立路线](../../kernel/patches/stage3/Q.md)应用 first4.patch |
| `python3 -B tests/proj63/latency16/review/from_git.py` | 关闭 sched_ext 的原生锁六项对照 |
| `make verify-control-continuous` | 连续批 98 个区组的归档、时钟、决策、配对和回退 |

## 鲲鹏 ARM64 补充验证

[补充片 06:24 与 07:18](../演示/README.md#鲲鹏-arm64-补充片)对照 X 释放 A 后的同一处读数。[录制串口](../../evidence/proj63/arm64-kunpeng/recording/1-chaincheck.serial)中 `case=0` 保留 44，`case=1` 恢复到 79。

```bash
python3 -IB evidence/proj63/arm64-kunpeng/verify.py --all
```

[正式、复跑和录制三批](../../evidence/proj63/arm64-kunpeng/README.md)各 6/6 通过。09:00 的反例仅改临时副本，判定程序须准确检出 `FAIL handoff`。也可直接下载[独立复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)。

## 再按取消后的等待关系读记录

Linux 内部优先级数值越小，优先级越高。

| 批次 | 取消后的观察 | 证据 |
| --- | --- | --- |
| 早期 Mixed 11 | 正常传递覆盖两个方向。信号取消只测 mutex → rwsem。H 退出后 L1 仍等内锁，L2 保留 59 | [原始快照](../../log/mixed/docker-11/container-boot/snapshots.csv) |
| 后期 Q | mutex → rwsem 写、rwsem 写 → mutex 两条取消链分别检查剩余捐赠和交接 | [联合夹具](../../tests/proj63/stage3/joint.c) |
| 同锁协同 K4 | H 取消对 B 的等待，X 与 L 从 19 恢复到 120。X 仍等待 L 的 A | [诊断事件](kernadapt-cooperation/qualification.md) · [串口截图](../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.png) |

`python3 -B tests/proj63/kernadapt-cooperation/show.py trace` 读取 K4 第 0 轮。L 的可用片额增加 1.8 ms。X 已被派往 vCPU 1，仍要等后台 M 运行结束才首跑。选核、首次运行、获锁分别记录。

## 对齐基线和代价

| 实验 | 对照与结论 |
| --- | --- |
| [原生锁六项](../原生锁时延原表.md) | N 对 F 或 L。六项各改善 12/12 对。线程态 rwlock 混合竞争的 L 实际派发为零，41.87% 只描述该配置 |
| [独立连续控制](kernadapt-cooperation/continuous-tables.md) | FIFO 下自适应 C 的写者等待 P99 相对默认 PI（A）下降 44.35%，相对固定增强 B 上升 0.43%。长读段的后台 M1 完成 P50 相对 A 增加 142.04%，12 组均在下一次启动回退 |
| [Q 同期对照](stage3/final.md) | 低优写者零服务窗口从 R 的 39/128 降为 Q 的 0/128。Q 的 107 个窗口截止时仍有未决请求，随后排空。最长完整等待 7.524 ms |

每个时延比较先按同一区组的两次启动计算相对变化，再取配对变化的中位数。前两批没有复测 Q。[其他负载和计时限制](../已知问题与适用范围.md)按实验分列。

## 向下追溯

- [六核同锁协同](kernadapt-cooperation/README.md)按动作核对调度资格、预算与实际运行。[分段批](kernadapt-cooperation/holdout.md)的 9＋3 组与[连续批](kernadapt-cooperation/continuous.md)分别统计。
- [离线核对细节](../测试与验收说明.md#审查配对与后台代价)列出请求去重、联合代价和回放命令。[构建说明](../环境配置与复现.md)另列现场重建的依赖。
- [团队职责与 AI 使用](../AI辅助开发说明.md) · [来源与许可](../../ATTRIBUTION-PROJ63.md) · [独立自测试投稿](../社区投稿.md)
