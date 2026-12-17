# 在原工作区复算与从干净源码重做

## 先读原件

所有命令在 Ubuntu-22.04 的仓库根目录以 Bash 执行。已有结果不需要重新编译。大文件留在这台机器的 results/dec16，未纳入 Git。提交中的表格、图、脚本和摘要可以定位到具体客体。只复制 Git 仓库无法取回这批原始样本。

```bash
cd /home/zhoujingyi/kernadapt-dot-ab926dd-isolated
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

独立复算直接读取 rows.bin 和串口，不从已算好的分位数反推原始等待。独立程序复验时钟和统计，行为与结构资格来自原始行回放。复算输出保存在新的目录中。若需复算其余批次，调整 name，并根据该批镜像名、编号和次数调整 sample.py 参数。主统计从二进制重新生成 CSV 和配对表的例子如下。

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

上面六个配对适用 NPFL。其他组合见 [study.py](../../../tests/proj63/latency16/study.py) 内的 CASES 和各目录的 run-plan.json。原始布局 v5 的时序审核失败记录单独保留，不要用新一批替换。extra 和 aged 没有双读者，省略 reader_cost.py、join_cost.py 和 ledger.py 的 --readers 参数。mixed-order.csv 由 grant_timing.py 从二进制重新提取。

## 时延口径与证据

- 单次 H 等待为同一个高优先级线程取得同一锁后减去尝试前的 ktime_get_ns()，单位 ns。链式 H 等桥接锁，X 等主锁。每个角色的实际对象、PID、CPU 和优先级独立核验。用工作校验和、低优持有者到场与退出次序、独占计数、进展和最终恢复检查负载。
- 计时段无串口逐次打印。serial.log 保留时钟、场景边界和原始数组地址。QMP 停机后完整导出 rows.bin，每行 57 个小端无符号 64 位整数。字段顺序在 [stats.py](../../../tests/proj63/latency16/stats.py) 的 COLUMNS 和 EXTRA。正式启动每档预热 256 次，另测 1,024 次争用或 10,000 次单次无竞争。原始二进制和 timestamps.csv.gz 保留预热行。QMP 操作和亲和性见 qmp.jsonl、result.json。
- 每靴内分位数的秩为向上取整的 n × p。表中 P50、P95、P99 对 12 靴等权取中位数。最大值列是所有计时请求的最大值。paired.csv 的 median_pct 先在同一区组内计算 100 × (基准 − 候选) / 基准，再汇总 12 个结果。iqr_pct 取排序后上下六个数各自的中位数之差。improved 计严格改善，worst_pct 是最小降幅，ratio_of_medians_pct 单独用两个中位数相除。最大值的配对变化用各靴最大值。
- 预检每臂两靴、顺序互逆。P50 绝对差除以较小值须不超过 5%。六核在测量前后各取 512 对连续读钟，F 取整靴 6,144 对的最大间隔。每个请求的等待时长 D 都须满足 D // 100 > F。F 在此处为间隔上界，与实验臂 F 的代号无关。另查时钟源、高精度状态、回退、设置序号、CPU 和原件完整性。任何一靴未通过都会标出对应对照，所有原值照常参与描述统计。没有用总体吞吐量、去除交接或去尾代替真实等待。
- 四臂用预排平衡顺序，每四区组为一轮，每个位置各一次，12 个区组共 48 次冷启动。以独立预检和正式计划为准。额外 rt_mutex 参考来自 N 中单独的工作项，与原生普通 mutex 使用不同锁对象和测试次序。

## 实验环境与夹具

AMD Ryzen 9 8945HX，WSL2 可见 32 个逻辑处理器，内核 6.18.58.1-microsoft-standard-WSL2-scx。QEMU 6.2.0，pc,accel=kvm，host CPU，6 个 vCPU，512 MiB 内存，无图形设备。QEMU 主线程固定在 WSL CPU0。客体 CPU0 至 5 分别绑定 WSL CPU2、4、6、8、10、12，启动前与结束后复验。只能约束 WSL 的逻辑处理器，无法固定 Windows 底层的物理运行位置。实验串行，计时期间无其他内核构建或客体。

客体 Linux 6.18 x86-64，PREEMPT、SMP、HZ=1000，非 PREEMPT_RT。使用 kvm-clock。默认空闲和 idle=poll 为分开的实验，后者可能增加 CPU 占用。CPU0 协调，CPU1、2 的持有者 FIFO10，CPU3 的 H 为 FIFO80，CPU4 的 X 为 FIFO20，M 与对应持有者同核、FIFO40。显式启用的辅助线程占 CPU2 的 FIFO50 优先级。每名角色的工作段从 1 开始执行相同递推，乘 1664525、加 1013904223、按 32 位回绕。干扰、调度、解锁和交接均保留在实际时间中。

GCC 11.4.0、GNU ld 2.38。KBUILD_BUILD_USER=p63、HOST=kvm、版本 1、时间戳固定为 2026-12-16 00:00:00 UTC。内核来自本地 linux-6.18.tar.xz，SHA-256 为 9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b。每个快照保存实际 .config、System.map、镜像、夹具、命令行与锁对象清单。完整运行命令和文件摘要在各靴 identity.json。普通和服务组核心相同的批次另外校验 candidate.json。原生未启用任何一项项目 PI 选项。

## 从源码构建同批次

以下用于没有对应 results 快照的干净环境。保留已有证据，构建脚本遇到同名镜像或日志即退出。编译依赖 GCC、GNU make、binutils、bc、flex、bison、libelf-dev、libssl-dev、patch、xz、Python 3。QEMU 目录依照 boot.py 放置，/dev/kvm 可访问。仅在隔离客体启动，不执行安装。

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

main 和最早的 v5 使用第一条 suite 的镜像，可分别用 run_formal.sh main 或 run_formal.sh v5 重做。首轮的 C 仅到 17，与 F 的 24 片不同。当前诊断脚本额外执行新增的取消检查。新产生的启动时间、身份和时延自然会变化。

若已保留原镜像，只要另起有唯一前缀的新批次，可跳过构建。以下会独占客体计时资源，先完成所有构建，且不与其他测试并行。

```bash
prefix="recheck-$(date -u +%Y%m%d%H%M%S)-"
for action in check run; do
 taskset -c 28,30 python3 -B "$t/study.py" final "$action" --prefix "$prefix"
done
```

## 图表和截图

使用 [comparison.py](../../../tests/proj63/latency16/comparison.py) 核验每区组分位数、配对百分比与资格文件，对照图使用相同数据。用 gdk-pixbuf-thumbnailer 生成 PNG，Noto Sans CJK SC 排版。XTerm 截图使用 Xvfb、ImageMagick 和 DejaVu Sans Mono。

```bash
python3 -B "$t/comparison.py" "$r/final12-stats" F 1600000 "$dest/primary" \
 '三类锁在竞争中的等待时延' 'Linux 6.18　·　每名持有者 160 万次递推' 1 2 6 9 14 17
gdk-pixbuf-thumbnailer -s 1680 "$dest/primary.svg" "$dest/primary.png"
"$t/terminal.sh" "$dest/sample.png" python3 -B "$t/sample.py" "$r/final12/01-F" 1 1600000
```

## 编译器升级后的对照镜像

新一轮先导使用 Ubuntu 11.4.0-1ubuntu1~22.04.5。旧批的 22.04.4 快照仅用于各自的内部对照。[变更记录和失效先导](toolchain/README.md) 保留升级前后实际输入。已有快照保留，以下为无同名输出时的复现顺序。

```bash
"$t/trials.sh" refresh aligned5
"$t/trials.sh" refresh-xm xm5
for a in check check-watch build; do "$t/order.sh" "$a"; done
for a in default idle-only poll; do taskset -c 28,30 "$t/order.sh" "$a"; done
```
