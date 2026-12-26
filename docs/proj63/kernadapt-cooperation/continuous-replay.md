# 连续控制面测量的复核与复测

> 下文全量命令适用于完整工程。使用参赛精简版时，请先看[离线复核与恢复指南](../../精简版复核.md)。

[实验结论](continuous.md) · [分位数、配对与成本](continuous-tables.md) · [冻结协议](../../../tests/proj63/kernadapt-cooperation/control-protocol.md) · [数据目录](../../../evidence/proj63/2026-12-20-control/)

## 从原始记录复核

在保留 LF 换行的完整源码树中执行。使用 Linux 或 WSL、GNU Make 和 Python 3.10 以上标准库，需要 Python 的 lzma 支持。临时目录建议留 2 GiB 空间。无需网络、管理员权限、Git 历史或 KVM。

~~~bash
make verify-control-continuous
~~~

[复核入口](../../../tests/proj63/kernadapt-cooperation/continuous/verify.py)只解包本次连续记录。脚本从旧版读取已登记的输入、资格摘要、先导摘要和串口标识，核对新旧两批互不重叠。它不解包旧版实验，也不启动客体。

1. 校验数据清单、归档分片、合并摘要、解包后的文件集合和逐文件内容。核对启动前登记的 9 份代码或协议文件、运行版本、先导支持集和镜像身份。
2. 依次读取每个区组的画像、三臂预先批准的清单、执行记录、决策和确认。检查同一宿主启动身份、同一组绑定核、连续严格递增的宿主单调时间及唯一串口。故障演练独立检查。
3. 主程序重放原始记录。独立解析器 [recount.py](../../../tests/proj63/kernadapt-cooperation/recount.py) 从串口和 QMP 导出的数组按索引核对预热边界、读钟开销、动作、请求与进展，复算最近秩分位数和最大值。[表格核查](../../../tests/proj63/kernadapt-cooperation/continuous/check_tables.py)依据每次启动的记录重算时钟资格、配对分母、方向和计数。
4. [独立决策核查](../../../tests/proj63/kernadapt-cooperation/verify_decisions.py) 从先导和目标执行前的画像重建选择及回退。重建的表格、恢复记录和 [数据页](continuous-tables.md) 与归档逐字节比对。

[旧版复核说明](replay.md)中的 `make verify-coop` 和 `make verify-coop-data` 仍对应 12 月 18 日的机制实验和原段加续段。`make verify-proj63` 复核锁层与消融。三者均不替代上面的连续批次核查。

## 使用同一套构建另行测量

只有需要产生新数据时才启动客体。先按[宿主与构建准备](physical.md)配置 Linux x86-64、KVM 和原版本 QEMU。以下命令适用于已有同一批构建、诊断和先导工作目录的机器。将 `BASE` 设为包含 `build`、`qa3`、`pilotB` 的目录。目录名不同时调整变量。缺少这些材料时先按[原构建说明](../../../tests/proj63/kernadapt-cooperation/README.md)准备，不能用本次归档的结果替代启动输入。

在没有其他编译和客体测量的时段运行。本次用时约两小时，建议接电并使用能跨终端断开继续运行的本地会话。以下绑核对应本次主机，所选七个逻辑 CPU 来自七个独立的物理核心。不同拓扑需单独登记。命令在仓库根目录的 Bash 中执行。

~~~bash
set -euo pipefail
T=tests/proj63/kernadapt-cooperation
BASE="$HOME/ka-coop-1218/v2"
export KA_LAB="$BASE/build" KA_MAIN_CPU=0 KA_CPUS=2,4,6,8,10,12
out=$(mktemp -d "$HOME/ka-control-XXXXXXXX")
echo "$out"
mkdir -p "$HOME/.cache/kernadapt-proj63"
(
  flock -n 9
  python3 -B "$T/preflight.py" --out "$out/host.json" --pins
  taskset -pc 16 "$BASHPID" >/dev/null
  python3 -B "$T/control.py" prepare "$out/control" --qa "$BASE/qa3" --pilot "$BASE/pilotB"
  python3 -B - "$out/control/plan.json" <<'PY'
from pathlib import Path
import json, sys
reg = Path('evidence/proj63/2026-12-20-control/registered')
a = json.loads((reg/'plan.json').read_bytes())
b = json.loads(Path(sys.argv[1]).read_bytes())
if b != dict(a, host=b['host'], ts=b['ts'], utc=b['utc']):
    raise SystemExit('Different inputs. Review the new study separately.')
PY
  python3 -u -B "$T/control.py" run "$out/control" >"$out/control.log" 2>&1
  python3 -B "$T/control_stats.py" "$out/control" "$out/report"
  python3 -B "$T/continuous/check_tables.py" "$out/control" "$out/report"
  python3 -B "$T/verify_decisions.py" "$out/control" "$BASE/pilotB" "$out/choices.csv"
  python3 -B "$T/recovery.py" "$out/control" "$out/recovery.json"
) 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
~~~

`prepare` 离线检查既有诊断和先导并登记新的宿主及时间。`run` 自带 3 次故障与恢复启动，随后按登记顺序执行 98 组。每组在 `closed.json` 写入后才算完成。若发生宿主重启、启动失败或正确性拒绝，应原地保留现场，单列失败，不能跨启动周期补齐连续计时。新批次的登记摘要、宿主身份和原始文件必然变化，不能用本批专用的身份常量替代新登记。
