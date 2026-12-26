# 两项可选的 Linux 6.18 修正

两份补丁均取自本地研发快照，目录名表示修正针对 Linux 原有代码，不代表 Linux 上游已经接收。它们独立于 GROUP 与 SPIN，未列入任何默认构建或增强补丁序列。

| 研发记录 | 补丁 | 范围 |
| --- | --- | --- |
| 第二轮 `ad979485827fb8922b9f18c64188a8c813ee15b6` | [调试 rwlock 快照](rwlock-debug-snapshot.patch) | 在 `kernel/locking/spinlock_debug.c` 用 `READ_ONCE` 读取 `owner` 和 `owner_cpu` 两个调试字段。两次读取不构成原子快照。 |
| 第三轮 `f6e2db88f50c30835f647bfe5fb4c675e3a9030a` | [PS/2 ACK 条件](ps2-ack-port-lock.patch) | 在 `drivers/input/serio/libps2.c` 使用已有端口锁读取等待条件，与接收回调同步。 |

从仓库根目录执行以下命令可显式复核两份补丁。源码包和工具要求见[增强补丁说明](../stage4-enhanced/README.md)。

```bash
set -euo pipefail
work=$(mktemp -d)
(cd kernel/patches/stage4-upstream && sha256sum -c check.sha256)
bash kernel/patches/stage4-enhanced/check.sh "$work/check" with-upstream
```

脚本先验证首轮增强源码，再按 [SHA256 清单](check.sha256) 应用 rwlock、ACK，逆序撤回 ACK、rwlock，继续回退验证。单独使用时先校验摘要，在独立未构建的 Linux 6.18 树根执行 `patch -p1 --batch --fuzz=0 --forward < "$patchfile"`，其中 `patchfile` 指向选中的补丁绝对路径。回退时把 `--forward` 换成 `-R`。如需构建，按原内核配置执行常规构建，分别标记启用的修正，不混用首轮构建回执或验收结果。
