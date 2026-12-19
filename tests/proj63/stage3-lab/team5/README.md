# 第 5 名交接 · 普通 rwsem 压力与联合稳测

Zhou 的 Ubuntu-22.04，2026-12-20 北京时间 05:15:45 起。工作目录为 `~/ka-stage3-1220/team5`。AI 辅助脚本及审查，待队员复核。沿用仓内 `docs/proj63/stage3/pressure.md`、`tests/proj63/stage3/guest.py`、`pressure_check.py` 和 `joint.c`。本目录不改锁协议，不执行构建。交接时本组未启动任何客体。

## 主控执行 #23

序列在 05:18:46 固定到 [schedule.tsv](schedule.tsv)，当时第一臂尚未构建成功。六个区组按 NWR、WRN、RNW、NRW、RWN、WNR 依次运行模式 3，之后 R 单臂补六靴模式 2。原窗每臂六靴，扩展窗 N/W 各六靴、R 十二靴。每次冷启动只用一次。预期固定 H 请求总计 116,736，压力窗共 264 个。原窗及扩展窗的受测时长合计至少 402 秒，另有固定交接、启动、串口打印与排空。

先检查，以下命令均在 WSL 内执行。前缀必须显式指定为 `press03`。为保持已交接脚本字节不变，脚本默认值仍指向构建失败的旧批。

```bash
S=$HOME/ka-stage3-1220
E=$S/team5
export KA_PRESS_PREFIX=press03
bash "$E/pressure.sh" plan
bash "$E/pressure.sh" check
python3 -B "$E/image-audit.py"
```

主控独占 `host-heavy.lock` 且保留 fd 9 时运行。先通过首靴，再接续余下预排。禁止与其他构建、客体或正式计时混跑。

```bash
set -e
bash "$E/pressure.sh" run --through 1
bash "$E/pressure.sh" run
```

- 单靴路径为 `team5/press03/01-B1-N` 等。每靴保留 identity、result、串口、stderr、QMP、绑核前后快照及旁置的启动器 .rc。首靴通过后再次执行 run 会核验并复用已完成记录。单靴失败或中断直接停止，原件保留，不覆盖或替补。
- 完整复算前保留环境变量与原文件。首次运行会持久化 `inputs.json`、宿主 boot ID 与顺序。脚本检查当前 guest.py、pressure_check.py、pressure.c、stage.sh、debug.config、latency16/boot.py、schedule.tsv、镜像及依赖的摘要。若其中一项变化，按实际输入对照，不改写已记录身份。
- `partial` 只复算连续完成的前缀。若存在已失败的目录则报错，先读取该靴 result 和串口，再按故障处理。只有 `replay` 成功和完整的 matrix.json 可以生成下列 24 靴表。失败分母还应保留主控作业日志与所有中断记录。

```bash
bash "$E/pressure.sh" replay
python3 -B "$E/report.py" "$E/press03/matrix.json" > "$E/press03/observations.md"
```

[report.py](report.py) 独立读取每靴 H 行重排全部 1,024 个请求，比对逐靴 P99，并列出四分位、极值、方向、单线程吞吐、压力窗口、跨截止恢复及 60 ms、30% 目标。可用 [history.py](history.py) 重算历史表格，程序只读取仓内归档。

## #24 宿主和联合稳测

由主控选择新路径，沿用 joint03 六 vCPU 的同一调试镜像。下例按 1,801 s 设置，主控已有相同作业时复用原件。guest.py 默认 120 s 会中止长测，应留足宿主监管时间。

```bash
T=$S/repo/tests/proj63/stage3
J=$S/joint03/soak01
python3 -B "$E/host.py" > "$E/host-soak-before.json"
rc=0
python3 -B "$T/guest.py" "$S/joint03/bzImage" "$S/busy.cpio" "$J" 6 ka_joint=1801 'KA_JOINT END' --timeout 2200 || rc=$?
python3 -B "$E/host.py" > "$E/host-soak-after.json"
if (( rc )); then exit "$rc"; fi
```

第 6 名在其他短测中报告过宿主墙钟回拨。保留同一 boot ID 的前后 monotonic_ns、realtime_ns 与客体 elapsed_ns。前后快照包括引导和退出成本，只能作外层耗时交叉检查。QMP 或墙钟异常需作为独立问题保留。

运行时另开同一用户的只读命令。等 `schedstat.before.json` 完成后、`result.json` 写出前执行。按实际路径替换。脚本只读 QEMU 任务号、亲和性、调度策略、频率视图与运行统计，不干预运行。

```bash
python3 -B "$E/host.py" "$J" > "$E/host-soak-live.json"
```

结束时用第 6 名的完整审计作为主判据。间隔程序补充相邻心跳的耗时和轮数、尾段与 QEMU 各线程调度增量。运行中未采实时数据时省略 `--live`，并如实列明实时策略缺测。

```bash
python3 -B "$S/team6/review_joint.py" "$S" --soak soak01 --seconds 1801
python3 -B "$E/intervals.py" "$J" --live "$E/host-soak-live.json"
```

[host-initial.json](host-initial.json) 是交接前 WSL 静态快照。[intervals-joint.json](intervals-joint.json) 仅覆盖短测。跨宿主、不同客体或不同镜像不可替代本靴记录。完整审查与证据局限见 [audit.md](audit.md)。
