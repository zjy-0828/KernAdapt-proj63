> 本页说明 R 的构建输入。Q 在合并差分上另加 [first4](Q.md)，对应[功能与计时记录](../../../docs/proj63/stage3/final.md)。

# Linux 6.18 第三阶段锁补丁

下列输入对应 `3bb97c3` 功能基线。源码来源见[组件说明](../../../docs/ATTRIBUTION-PROJ63.md)，各项职责见[团队确认页](../../../docs/AI辅助开发说明.md)。命令在独立目录准备源码，不安装宿主内核。

| 输入方式 | 使用哪一份清单 | 适用证据 |
|---|---|---|
| series | [按顺序列出的 32 片](series) 和 [32 项源码终态](series.sha256) | 四夹具联合核、功能开关和各诊断核的基础。按实验另加专用测量代码。第三阶段增量顺序为 claim、signal、udf |
| review | [单份评审差分](../../../tests/proj63/stage3/review/review.patch) 和 [独立终态](review.sha256) | 用于源码审查和无探针构建。五个历史夹具只调整排版，另 27 项源码（含 UDF 和锁实现）逐字相同。见[差分与文件摘要](../../../tests/proj63/stage3/review/review.json) |

两种方式互斥。共同起点为 pristine Linux 6.18，归档 SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。回退时保留旧镜像和证据，将旧配置与旧内核一起重新启动。不要原位混换对象或复用结构布局不同的模块。

从仓库根执行。只查输入可省去 --output。准备源码时输出必须指向全新的目录，脚本拒绝已有目录，验证 21 个原文件、正向结果和在副本上逆向恢复的目录清单，留下 receipt.json。重建时使用主机独占锁避免并行任务影响。

```bash
set -euo pipefail
mkdir -p "$HOME/.cache/kernadapt-proj63"
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -n 9 || exit 75
workspace=$(mktemp -d)
python3 -IB kernel/patches/stage3/prepare.py --input series --output "$workspace/series"
python3 -IB kernel/patches/stage3/prepare.py --input review --output "$workspace/review"
```

复现联合核请使用 [独立构建流程](../../../tests/proj63/stage3/README.md)。[plain.sh](plain.sh) 按原实验环境运行，保留 W=1 构建日志和未带诊断钩子的实际 UDF 读写选择。它依赖已有 UDF 只读介质、KVM 和测试运行器。该批结果仅覆盖原实验环境。

所有实验中的功能增量仅含三项。登记后重读闸门、可杀等待使用信号可见路径、UDF 按超级块选择锁类型。首次预约 P、扩展 try 和可杀接口、三槽原型、测量钩子及任何辅助策略均不在此交付差分中。
