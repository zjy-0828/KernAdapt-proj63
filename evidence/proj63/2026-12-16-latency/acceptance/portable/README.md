# 用仓库中的时间戳复算六项锁等待时延

在仓库根目录运行以下命令。只需 Python 3.10 或更新版本的标准库，无需编译内核或启动虚拟机。

```bash
python3 -B tests/proj63/latency16/review/from_git.py
python3 -B tests/proj63/latency16/review/from_git.py --case 18
```

第一条命令显示六项 P99 等待时延。第二条命令展开编号 18 的计算过程。两条命令都会先核验全部六项，`--case` 只改变展示范围。命令退出码为 0 表示复算结果与存档一致。若程序报错，请先检查输入文件与校验清单。

## 如何读结果

终端以 Linux 6.18 原生锁 **N** 为基准，前五项对照项目默认实现 **F**，第六项对照启用辅助服务的实现 **L**。F 与 L 使用相同的锁层代码。降幅为正表示项目实现缩短了等待。星号表示该对照未通过全部计时门槛，结果仅供描述。

![从时间戳复算的六项原生与项目对照](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/six-git.png)

| 编号 | 场景与复算截图 | 批次 | 每名持有者的递推次数 | 展示对照 |
|---|---|---|---:|---|
| 1 | [mutex 优先级反转](../case-1.png) | stress | 480 万 | N → F |
| 2 | [mutex 多等待者](../case-2.png) | stress | 480 万 | N → F |
| 3 | [mutex 链式传递加干扰](../case-3.png) | extra | 160 万 | N → F |
| 11 | [rwsem 写等写加干扰](../case-11.png) | stress | 480 万 | N → F |
| 12 | [rwsem 双读者双干扰](../case-12.png) | stress | 480 万 | N → F |
| 18 | [线程态 rwlock 读写混合](../case-18.png) | backend | 160 万 | N → L |

将 `--case` 后的数字换成表中任一编号，即可查看第一区组的第一条实测请求（`seq=256`）、该次启动的时延分布和 12 个正式区组的配对结果。编号 18 的 L 版本在 2 次预检和 12 次正式启动中均记录 `jobs=0`。该场景启用了服务，但没有派发服务任务，不能将降幅归因于辅助线程执行了工作。

## 从请求到配对结果

1. **核对文件和启动环境。** [核验程序](../../../../../tests/proj63/latency16/review/from_git.py)先检查 [SHA-256 清单](SHA256SUMS)，再从 [serial.jsonl.gz](serial.jsonl.gz) 逐次还原串口日志，核对 [stress](../../stress/raw.sha256)、[extra](../../extra/raw.sha256) 和 [backend](../../backend/raw.sha256) 的原始摘要。每行 JSON 的 `study`、`stage`、`boot` 标识一次启动。`serial` 以 UTF-8 编码后与原始 `serial.log` 逐字节相同。程序还核对时钟、线程编号、CPU、FIFO 优先级和服务记录。
2. **计算单次等待。** [requests.csv.gz](requests.csv.gz) 中的 `study,stage,boot,id,loops,seq` 唯一标识一条请求。`screen` 表示预检，`run` 表示正式测量。高优先级线程 H 的等待时间为 `got − attempt`，应与 `wait_ns` 相等。时间戳来自同一客体的 `ktime_get_ns()`，单位为纳秒。不同启动的绝对时间戳不能相减。
3. **计算每次启动的分布。** 每个场景先预热 256 次（`warmup=1`），再将 1,024 条实测等待从小到大排序。第 512、973、1,014 条分别为 P50、P95、P99，最后一条为最大值。程序逐项核对 [252 个场景与启动组合](../six/six-boots.csv)。
4. **检查计时条件。** 同一版本两次预检的 P50 之差取绝对值，除以较小值后须不超过 5%。每次启动取 6,144 对连续读钟的最大间隔 G，每条实测等待 D 都须满足 `D // 100 > G`。配对双方的预检和正式测量均须通过相应检查。
5. **计算区组降幅。** 以 P99 为例，先在每个区组中计算 `100 × (原生 P99 − 项目 P99) / 原生 P99`，再取 12 个百分比的中位数。程序同时核对逐组降幅、改善次数、持平次数、四分位距和最差、最佳结果。详见[分位数与配对结果](../showcase.md)。

## 数据范围与审计记录

终端只展示原生与项目的对照。为保留完整审计记录，每批还收录一个中间版本 P。三个批次各含三个版本，每个版本预检 2 次、正式冷启动 12 次，共 **126 次启动**。四个 stress 场景共享同一批启动记录，因此六项共对应 **252 个场景与启动组合**。每个组合 1,280 条请求，共 **322,560 条**，其中预热 64,512 条、预检实测 36,864 条、正式实测 221,184 条。每个场景的每个版本有 12,288 条正式实测请求。

每项的三个版本两两配对，共三组对照。程序在后台核对六项的 P50、P95、P99 和最大值，共 [72 个配对统计量](../six/six-paired.csv)，并保留未通过计时门槛的记录。

请求字段可用于核对线程和锁对象。`hpid`、`hcpu`、`aftercpu`、`obj` 分别记录 H 的线程编号、尝试和获得锁时所在的 CPU、目标锁地址。`lpid0/1`、`lobj0/1` 标识持有者及其锁，`l0_end`、`l1_end` 记录解锁前的工作结束时刻。`xpid`、`xobj`、`xtry`、`xgot` 记录先发起请求的线程 X、目标锁和请求、获锁时刻。未参与的角色对应字段为 0。链式场景中 H 请求桥接锁，X 请求低优先级线程持有的另一把锁。

## 查阅串口原文

以下命令从仓库文件提取[终端截图](../six-serial.png)中的客体串口记录。整个过程离线运行。

```bash
python3 -B - <<'PY'
import gzip, json, re
path = 'evidence/proj63/2026-12-16-latency/acceptance/portable/serial.jsonl.gz'
with gzip.open(path, 'rt', encoding='utf-8') as records:
    log, = [v['serial'] for v in map(json.loads, records)
            if (v['study'], v['stage'], v['boot']) == ('backend', 'run', '01-L')]
for line in log.splitlines():
    if re.search(r'P63(BEGIN|ACT |DONE id=18 |JOBS id=18 |DUMP)', line):
        print(line)
PY
```

## 用完整实验原件复核

仓库中的逐次表只摘录复算六项等待所需的字段。若要检查工作量校验和、优先级恢复和互斥关系，还需本地完整实验记录。[完整复核程序](../../../../../tests/proj63/latency16/review/six.py)读取每条含 57 个字段的 `rows.bin`，并核对启动身份、串口、镜像及补丁摘要。保留完整工作区时，可运行 `bash tests/proj63/latency16/accept.sh six`。另见[复核记录](../six/six-review.txt)、[原件索引](../sources.md)和[复现步骤](../../reproduce.md)。

从本机完整原件重新提取本目录的数据可执行下述命令。输出子目录必须尚未存在。导出程序验证 rows.bin 与串口摘要、逐段边界及预排启动顺序。压缩字节取决于 Python 和 zlib 版本，跨平台时以解压后的内容为准。

```bash
d=$(mktemp -d)
t=tests/proj63/latency16/review
e=evidence/proj63/2026-12-16-latency/acceptance/portable
python3 -B "$t/export_portable.py" "$d/export"
for f in requests.csv.gz serial.jsonl.gz; do
  cmp <(gzip -dc "$e/$f") <(gzip -dc "$d/export/$f") || exit 1
done
```
