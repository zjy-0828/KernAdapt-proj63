# 第 78 组中断记录与样本排除

**分段控制已完成 98 个完整区组。** 第一次运行完成前 77 组，在第 78 组 `long-read/blocks/10` 的 A 臂中断。续验保留前 77 组的结果，从第 78 组的观察阶段重新执行余下 21 组。中断组的观察、三份清单和 A 臂片段均排除。没有重复计算同一次启动。

| 记录 | 统计范围 |
| --- | --- |
| 本目录的三个压缩分片 | 仅用于核对中断现场。前 77 个区组含 14 个预检和 63 个正式区组。另留有文件描述符耗尽（`EMFILE`）的失败与恢复记录。 |
| [分段结果](../../../../docs/proj63/kernadapt-cooperation/holdout.md) | 14 个预检、84 个正式区组，正式区组按每种负载 9 组和 3 组分列。98 组各五次启动，另有三次故障检查。 |
| [连续结果](../../../../docs/proj63/kernadapt-cooperation/continuous.md) | 独立批次的 98 个区组。两个批次的宿主时钟和统计结果分开。 |

## 复核中断边界

[原始登记清单](SHA256SUMS)是第 78 组续验方案固定的输入，五项记录原样保留。前三项是本目录的数据分片，最后两项是归档的排版材料，仅保留摘要。复核数据时使用[三分片清单](control.sha256)，在完整检出的本目录执行以下命令。

~~~bash
set -euo pipefail
head -n 3 SHA256SUMS | cmp - control.sha256
sha256sum -c control.sha256
out=$(mktemp -d)
cat control.tar.zst.part-{000,001,002} | zstd -dc | tar -xf - -C "$out"
printf '%s\n' "$out"
~~~

将 `control/plan.json`、各组的 `committed.json`、`closed.json` 及客体收据与[最终归档](../held/index.json)比对。详见[分段重放步骤](../../../../docs/proj63/kernadapt-cooperation/replay.md#如何复核中断前后的两段记录)。
