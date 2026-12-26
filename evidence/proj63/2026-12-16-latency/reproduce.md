# 三类锁等待时延的复算与复现

复算六项展示结果只需仓库文件和 Python 3.10 或更新版本的标准库。核验完整二进制记录需要保留原实验工作区。重新测量才需要 KVM。以下命令均从仓库根目录执行。

## 一、从仓库文件复算六项结果

```bash
python3 -B tests/proj63/latency16/review/from_git.py
python3 -B tests/proj63/latency16/review/from_git.py --case 12
```

第一条命令给出六项 P99 结果，第二条展开编号 12 的首条实测请求、单次启动分布和 12 个区组的配对降幅。`--case` 可选 1、2、3、11、12 或 18。终端以 Linux 6.18 原生锁 **N** 为基准，编号 1、2、3、11、12 对照项目默认实现 **F**，编号 18 对照启用辅助服务的实现 **L**。F 与 L 使用相同的锁层代码。编号 18 的 L 版本在全部 14 次启动中均未派发服务任务。

两条命令都会核验完整的[六项数据](acceptance/portable/README.md)。三个批次各保留三个版本，包括供审计的中间版本 P。共 126 次启动、252 个场景与启动组合、322,560 条请求（含预热）。程序从时间戳逐次计算等待，核对串口摘要、线程与锁对象、时钟及计时门槛。每项的三个版本两两配对，后台核对 P50、P95、P99 和最大值，共 72 个配对统计量。终端仅展示 N 与 F 或 L 的对照。

[六项复算截图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/six-git.png) · [三类锁分项截图](../../../docs/archive/proj63-Linux锁优先级传递.md#sec13) · [逐次字段与计时方法](acceptance/portable/README.md)

### 从仓库复核未达标和退化的对照

```bash
python3 -B tests/proj63/latency16/review/fixed.py
```

[固定负载数据](acceptance/fixed/README.md)另列原实验中受读钟异常影响的场景、独立复验的两档负载，以及 320 万次递推下的两项退化。该命令复核 112 份串口和 1,039,360 条请求，逐项计算 56 个对照的四个指标。星号表示该项未通过计时检验。表中两列时延分别对应配对代号的第一个和第二个配置。

## 二、核验本地完整实验记录

在 Ubuntu 22.04 的 Bash 中运行以下命令。省略参数时默认执行 `verify`，不会编译内核或启动虚拟机。每次执行都会在 `results/dec16/` 下创建独立的 `recheck-XXXXXXXX` 目录。命令结束时，`Results` 给出输出路径。

```bash
bash tests/proj63/latency16/accept.sh
```

| 目的 | 命令 | 前提与范围 |
|---|---|---|
| 离线核验完整记录 | `bash tests/proj63/latency16/accept.sh verify` | 需要完整的 `results/dec16`、Python 3.10 或更新版本、patch、GNU coreutils、taskset 和 Bash。 |
| 仅核验六项展示结果 | `bash tests/proj63/latency16/accept.sh six` | 从 126 次启动的原始二进制和串口记录复算，核对镜像、启动身份、18 组对照的资格、统计表与图。 |
| 使用原镜像重新测量 | `bash tests/proj63/latency16/accept.sh kvm` | 独占 KVM，按顺序完成 stress、extra、backend、accept 四批的预检和正式测量。 |
| 从干净源码构建并测量 | `JOBS=20 bash tests/proj63/latency16/accept.sh clean-kvm` | 构建诊断、原生、项目、宏关闭及其他对照镜像，再测量上述四批。遇到同名镜像或日志时停止，避免覆盖原件。 |

`verify` 先核对原始文件、逐次表和锁层构建产物的摘要，再检查诊断记录、优先级恢复、互斥、服务、进展和宏关闭配置。随后分别用仓库摘录与本地完整记录复算六项，并核对固定负载与退化样本的串口和时间戳。[独立复核程序](../../../tests/proj63/latency16/review/release.py)从二进制和串口重建主场景、服务场景及历史对照。[验收程序](../../../tests/proj63/latency16/acceptance.py)按区组重算降幅，并将输出的分布、资格、CSV、Markdown 和两张 SVG 与存档逐字节比较。命令成功表示复算与存档一致。计时条件未通过的对照仍保留星号。

`kvm` 和 `clean-kvm` 会启动新实验，可能耗时数小时。新批次使用独立目录前缀，整批应使用同一工具链。新测得的时延会随宿主调度与供电状态变化。原验收使用已保存的镜像及原始记录，未在版本冻结后重复整轮测量。Windows 端可用 PowerShell 运行 [power.ps1](../../../tests/proj63/latency16/power.ps1) 读取交流供电切换事件。

原实验使用逻辑 CPU 0、2、4、6、8、10、12、28、30。Linux 源包默认位于 `$HOME/proj63-runtime/cache/linux-6.18.tar.xz`，也可用 `LINUX_TAR` 指定摘要相同的文件。QEMU 根目录为 `$HOME/proj63-runtime/qemu`。请按 [boot.py](../../../tests/proj63/latency16/boot.py) 布置 `usr/bin/qemu-system-x86_64`、`usr/share/seabios/bios-256k.bin`、`usr/share/qemu` 和动态库。另见[内核配置](../../../tests/proj63/latency16/config)与[构建原件索引](acceptance/sources.md)。

## 三、复现终端截图

下列命令保留各次复核和历史实验的截图入口。前三种截图仅需仓库数据和截图工具，后续命令需本地实验记录。截图使用 Xvfb、XTerm、ImageMagick 和 DejaVu Sans Mono。SVG 转 PNG 另需 gdk-pixbuf-thumbnailer 和 Noto Sans CJK SC。

```bash
t=tests/proj63/latency16
r=results/dec16
mkdir -p "$r"
dest=$(mktemp -d "$r/terminal-XXXXXXXX")
TERM_COLS=86 "$t/terminal.sh" "$dest/six-git.png" python3 -B "$t/review/from_git.py"
for id in 1 2 3 11 12 18; do
  TERM_COLS=99 "$t/terminal.sh" "$dest/case-$id.png" python3 -B "$t/review/from_git.py" --case "$id"
done
TERM_COLS=104 "$t/terminal.sh" "$dest/fixed.png" python3 -B "$t/review/fixed.py"
TERM_COLS=96 "$t/terminal.sh" "$dest/six-replay.png" bash "$t/accept.sh" six
TERM_COLS=108 "$t/terminal.sh" "$dest/six-serial.png" grep -E 'P63(BEGIN|ACT |DONE id=18 |JOBS id=18 |DUMP)' "$r/backend12/01-L/serial.log"
TERM_COLS=130 "$t/terminal.sh" "$dest/recovery.png" grep -E 'P63(CHECK|CHAIN case=|.* PASS)' "$r/raw/selected-diag/serial.log"
TERM_COLS=182 "$t/terminal.sh" "$dest/progress-summary.png" grep -hE 'P63(FAIR|TIERS) (case|DONE)' "$r/raw/"{selected-diag,selected-diag-tiers}/serial.log
TERM_COLS=137 "$t/terminal.sh" "$dest/progress.png" grep -E 'P63TIERS row lock=typed readers=2 ' "$r/raw/selected-diag-tiers/serial.log"
TERM_COLS=109 "$t/terminal.sh" "$dest/six-sample.png" python3 -B "$t/sample.py" "$r/stress12/01-F" 1 4800000
TERM_COLS=96 "$t/terminal.sh" "$dest/six-terminal.png" python3 -B "$t/showcase.py" --display
TERM_COLS=104 "$t/terminal.sh" "$dest/stress-terminal.png" python3 -B "$t/view.py" stress NF 4800000 1 2 6 9 14 17 --terminal
TERM_COLS=104 "$t/terminal.sh" "$dest/final-terminal.png" python3 -B "$t/view.py" final NF 1600000 1 2 6 9 14 17 --terminal
TERM_COLS=82 "$t/terminal.sh" "$dest/disabled.png" python3 -B "$t/disabled.py"
TERM_COLS=106 "$t/terminal.sh" "$dest/terminal.png" python3 -B "$t/print_release.py"
TERM_COLS=109 "$t/terminal.sh" "$dest/sample.png" python3 -B "$t/sample.py" "$r/accept12/01-F" 17 4800000
```

`showcase.py --display` 和 `print_release.py` 显示已生成统计表。`sample.py` 读取一台客体的原始数据。`from_git.py` 从仓库时间戳重算六项。`accept.sh six` 逐份验证原始镜像、串口与二进制，最后比对独立计算结果。每次核验会新建不同名称的输出目录，截图不要求逐像素一致。

## 四、按批次复算历史记录

以下以 `final` 批次为例。先核验摘要，再查看一条请求，最后从完整二进制和串口记录独立重算分位数与计时门槛。两段命令应在同一个 Bash 会话中依次执行。

```bash
set -euo pipefail
t=tests/proj63/latency16
e=evidence/proj63/2026-12-16-latency
r=results/dec16
name=final
run="$r/${name}12"
pre="$r/$name-check"
stat="$run-stats"
idx=$(realpath "$e/$name/raw.sha256")
(cd "$r" && sha256sum --quiet -c "$idx")
python3 -B "$t/sample.py" "$run/01-F" 1 1600000
dest=$(mktemp -d "$r/review-$name-XXXXXXXX")
taskset -c 30 python3 -B "$t/independent.py" "$pre" "$run" "$dest" --stats "$stat"
python3 -B "$t/verify_images.py" "$run" > "$dest/images.json"
```

独立复算使用 `rows.bin` 和串口记录，行为与结构检查依据原始记录回放。下面的命令重新生成全部统计表与历史配对记录，并同独立复算结果交叉核对。

```bash
mkdir "$dest/stats"
python3 -B "$t/stats.py" "$run" "$dest/stats" --pairs NP NF NL PF PL FL
python3 -B "$t/replay.py" "$run" "$dest/stats"
python3 -B "$t/qualify.py" "$run" "$dest/stats" "$pre-stats/gaps.csv" \
 --pairs NP NF NL PF PL FL >"$dest/stats/qualification.json"
python3 -B "$t/independent.py" "$pre" "$run" "$dest" --compare-only --stats "$dest/stats"
python3 -B "$t/phases.py" "$run" "$dest/phases"
python3 -B "$t/reader_cost.py" "$run" "$dest/readers"
python3 -B "$t/ledger.py" "$run" "$dest/stats" --readers "$dest/readers" --stats "$dest/stats" --phases "$dest/phases"
python3 -B "$t/join_cost.py" "$run" "$dest/exit-order.csv"
```

以上配对参数仅适用于 NPFL。其他批次的版本、编号和工作量见 [study.py](../../../tests/proj63/latency16/study.py) 的 `CASES` 及对应的 `run-plan.json`。更换批次时，需同步修改 `name`、`sample.py` 参数和配对列表。extra 与 aged 不包含双读者场景，跳过 `reader_cost.py`、`join_cost.py`，并去掉 `ledger.py` 的 `--readers` 参数。混合竞争记录 `mixed-order.csv` 可用 `grant_timing.py` 从二进制提取。最早的 v5 时序审核失败记录单独保留。

## 五、时延定义与计时门槛

**单次等待。** 高优先级线程 H 尝试获取锁之前和获得锁之后，分别读取客体的 `ktime_get_ns()`。两次读数之差为等待时长，单位为纳秒，包含干扰、调度和锁交接。链式场景中 H 请求桥接锁，先到的线程 X 请求主锁。完整核验还检查锁对象、线程编号、CPU、优先级、工作校验和、持有与退出顺序、互斥、进展和优先级恢复。

**原始记录。** 计时期间不逐条打印请求。`serial.log` 保存时钟、场景边界和原始数组地址。通过 QMP 暂停客体后导出 `rows.bin`。每条记录包含 57 个小端无符号 64 位整数，字段顺序见 [stats.py](../../../tests/proj63/latency16/stats.py) 的 `COLUMNS` 和 `EXTRA`。每次启动的每个场景和工作量档次先预热 256 次，再测量 1,024 次争用请求或 10,000 次无竞争请求。`rows.bin` 和 `timestamps.csv.gz` 均保留预热记录。QMP 操作与 CPU 绑定信息见 `qmp.jsonl` 和 `result.json`。

**启动顺序。** 预检时每个版本冷启动两次，两轮顺序相反。正式实验每个区组依次启动四个版本，每四个区组为一轮，轮内各版本在每个位置各出现一次。12 个区组共 48 次正式冷启动。六项展示数据从各批完整计划中选取三个版本。另列的 `rt_mutex` 参考值来自 N 中的独立测试，与原生普通 mutex 使用不同的锁对象和测试顺序。

**分位数与最大值。** 每次启动将实测等待从小到大排序，分位数的秩为 `ceil(n × p)`。P50、P95、P99 分别取 12 次启动对应分位数的中位数。最大值取全部实测请求中的最大值。

**配对降幅。** 先在同一区组内计算 `100 × (基准值 − 对照值) / 基准值`，再取 12 个结果的中位数，即 `paired.csv` 的 `median_pct`。最大值的配对降幅使用每次启动的最大值。`iqr_pct` 为排序后上六项与下六项的中位数之差，`improved` 统计严格改善的区组数，`worst_pct` 为最小降幅。`ratio_of_medians_pct` 另按两组中位数计算降幅。

**计时门槛。** 同一版本两次预检的 P50 绝对差除以较小值，须不超过 5%。每次启动时，6 个客体 CPU 在测量前后各采集 512 对连续读钟，取全部 6,144 对的最大间隔为 G。每条实测等待 D 都须满足 `D // 100 > G`。同时检查时钟源、高精度状态、时钟回退、设置序号、CPU 和原件完整性。任一次启动未通过时，标记相关对照，所有原始值仍参与描述统计。12 个区组的结果仅描述本次实验。

## 六、实验环境与测试配置

宿主处理器为 AMD Ryzen 9 8945HX。WSL2 使用内核 `6.18.58.1-microsoft-standard-WSL2-scx`，可见 32 个逻辑处理器。QEMU 6.2.0 使用 `pc,accel=kvm` 和 `-cpu host`，为客体分配 6 个 vCPU 和 512 MiB 内存，关闭图形显示。QEMU 主线程固定在 WSL 的 CPU 0，客体 CPU 0 至 5 分别绑定到 WSL 的 CPU 2、4、6、8、10、12。每次启动前和结束后均核验绑定关系。该设置只能约束 WSL 的逻辑处理器，无法指定 Windows 底层的物理运行位置。实验按顺序执行，计时期间不并行构建内核或运行其他客体。

客体使用 Linux 6.18 x86-64，启用 PREEMPT、SMP 和 `HZ=1000`，未启用 PREEMPT_RT。时钟源为 `kvm-clock`。六项展示结果中，stress 使用 `idle=poll`，extra 与 backend 使用默认空闲策略。轮询可能增加 CPU 占用，各批次分别统计。

| 线程 | 客体 CPU | FIFO 优先级 |
|---|---|---:|
| 持有者 L0、L1 | 分别为 1、2 | 10 |
| 先发起请求的 X | 4 | 20 |
| 干扰线程 M0、M1 | 与对应持有者同核 | 40 |
| 辅助服务线程（仅 L 版本） | 2 | 50 |
| 高优先级请求者 H | 3 | 80 |

CPU 0 负责协调。各线程的工作段均以 1 为初值，重复计算 `x = (1664525 × x + 1013904223) mod 2³²`。实际等待保留干扰、调度、解锁和交接时间。

六项展示数据使用 GCC 11.4.0（Ubuntu 11.4.0-1ubuntu1~22.04.4）和 GNU ld 2.38。构建时设置 `KBUILD_BUILD_USER=p63`、`KBUILD_BUILD_HOST=kvm` 和 `KBUILD_BUILD_VERSION=1`，时间戳固定为 2026-12-16 00:00:00 UTC。内核源包 `linux-6.18.tar.xz` 的 SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。

每份快照保存生效的 `.config`、`System.map`、镜像、测试代码、构建命令和锁对象清单。每次启动的 `identity.json` 记录完整运行命令与文件摘要。F 和 L 的锁层实现通过 `candidate.json` 交叉核对。N 未启用项目的优先级继承选项。

## 七、从源码重建历史批次

在没有对应快照的干净工作区中执行以下步骤。构建脚本遇到同名镜像或日志即退出，以保护已有记录。编译依赖 GCC、GNU make、binutils、bc、flex、bison、libelf-dev、libssl-dev、patch、xz、Python 3。按 `boot.py` 的路径配置 QEMU，并确认当前用户能读写 `/dev/kvm`。测试内核只在隔离客体中运行，无需安装到宿主机。

```bash
t=tests/proj63/latency16
series=$(cut -c1-2 kernel/patches/latency16/series | paste -sd,)
export JOBS=20
"$t/trials.sh" suite apic1 apicservice
"$t/screen_next.sh" align
"$t/trials.sh" backend separate
SEPARATE_LINES=1 "$t/trials.sh" time notify "$series" 0
SEPARATE_LINES=1 "$t/trials.sh" time notify-service "$series" 3
SEPARATE_LINES=1 "$t/trials.sh" extra xm1 "$series"
SEPARATE_LINES=1 "$t/trials.sh" diag selected-diag "$series" 3 protected stress-tier
CORE_ONLY=1 "$t/build.sh" C
bash "$t/run_formal.sh" final extra brief stress backend short
```

历史批次 main 和 v5 使用 `suite` 生成的镜像，可分别运行 `bash "$t/run_formal.sh" main` 和 `bash "$t/run_formal.sh" v5`。早期版本 C 的补丁序列截至编号 17，默认实现 F 包含 24 个补丁。当前诊断脚本还会检查取消路径。重新测量会产生新的启动时间、标识和时延记录。

已有原镜像时，可用独立前缀新建测量批次，跳过构建。请在全部构建结束后执行，测量期间不与其他测试并行。

```bash
t=tests/proj63/latency16
prefix="recheck-$(date -u +%Y%m%d%H%M%S)-"
for action in check run; do
 taskset -c 28,30 python3 -B "$t/study.py" final "$action" --prefix "$prefix"
done
```

## 八、重建历史图表与截图

使用 [comparison.py](../../../tests/proj63/latency16/comparison.py) 核验每区组分位数、配对百分比与资格文件，对照图使用相同数据。用 gdk-pixbuf-thumbnailer 生成 PNG，Noto Sans CJK SC 排版。XTerm 截图使用 Xvfb、ImageMagick 和 DejaVu Sans Mono。

```bash
t=tests/proj63/latency16
r=results/dec16
dest=$(mktemp -d "$r/figure-XXXXXXXX")
python3 -B "$t/comparison.py" "$r/final12-stats" F 1600000 "$dest/primary" \
 '三类锁在竞争中的等待时延' 'Linux 6.18　·　每名持有者 160 万次递推' 1 2 6 9 14 17
gdk-pixbuf-thumbnailer -s 1680 "$dest/primary.svg" "$dest/primary.png"
TERM_COLS=109 "$t/terminal.sh" "$dest/sample.png" python3 -B "$t/sample.py" "$r/final12/01-F" 1 1600000
```

## 九、编译器升级后的对照镜像

新一轮先导使用 Ubuntu 11.4.0-1ubuntu1~22.04.5。旧批的 22.04.4 快照仅用于各自的内部对照。[变更记录和失效先导](toolchain/README.md) 保留升级前后实际输入。已有快照保留，以下为无同名输出时的复现顺序。

```bash
t=tests/proj63/latency16
"$t/trials.sh" refresh aligned5
"$t/trials.sh" refresh-xm xm5
for a in check check-watch build; do "$t/order.sh" "$a"; done
for a in default idle-only poll; do taskset -c 28,30 "$t/order.sh" "$a"; done
```
