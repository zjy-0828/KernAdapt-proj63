# 补丁与基线

[P0 五片候选](p0-1215/)可用 `make replay-p0` 先核对原件。请按[仓内构建说明](../../docs/交接/Dot本地集成.md)从仓库根目录操作。该目录中的原包说明采用独立解压时的相对路径。请勿与下表中的其他路线叠加。

| 目标 | 顺序 |
|---|---|
| 三类锁时延冻结版 F | Linux 6.18 → [P0 五片](p0-1215/patches.sha256) → [本轮增量清单](latency16/series) · [构建、边界和复验](latency16/README.md) |
| mutex 双锁回归 | [ordinary-mutex-pi](../../patches/proj63/ordinary-mutex-pi.patch) → [fixture-build](../../tests/proj63/mutex-vm/fixture-build.patch) → 安装 proj63_fixture.c |
| Mixed 11 | ordinary-mutex-pi → [ordinary-rwsem-pi](../../patches/proj63/ordinary-rwsem-pi.patch) → [追加 Kconfig](../../docker/mixed11/Kconfig.append) 与 Kbuild 条目 → 安装 mixed-vm/fixture.c |
| Stage 3 rwsem | 依照[历史构建器](../../tests/proj63/route-stage3/rebuild-kernels.sh)的顺序与 EOF 处理，输入来自该批 inputs.tar.gz |
| V5 A/B/C | 对干净 6.18 仅应用 [linux-6.18-v5.patch](../locking/rwlock/linux-6.18-v5.patch) 一次，以零 fuzz 和逐文件 postimage 约束源码；不得先叠加旧 Stage 4 或普通 rwsem 补丁 |

[历史系列](../../patches/proj63/)保留原字节，服务原构建器和归档核验。V5 合并差分只用于该目标，历史 .orig 项按来源保留，不参与编译。
