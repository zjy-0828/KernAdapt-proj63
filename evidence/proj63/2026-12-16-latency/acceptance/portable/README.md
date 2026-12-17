# 从 Git 中的逐次时间戳复算六项结果

只需要 Python 3.10 或更新版本的标准库。在仓库根目录运行。两条命令均重新校验全部输入，第二条展开 rwlock 混合场景的第一条实测和第一区组分布。

```bash
python3 -B tests/proj63/latency16/review/from_git.py
python3 -B tests/proj63/latency16/review/from_git.py --case 18
```

[核验程序](../../../../../tests/proj63/latency16/review/from_git.py)先核对 [SHA-256 清单](SHA256SUMS)，再按启动逐份还原串口，匹配各批次的原始摘要。程序重算每次等待、分位数、最大值、预检差距、读钟条件及区组降幅，核对 [252 个启动内单元](../six/six-boots.csv)与 [72 条配对结果](../six/six-paired.csv)。报错或命令退出值非零时，不应引用输出。星号表示计时门槛未通过。

![无须客体镜像即可复算的六项结果](../six-git.png)

## 选取范围与检索方法

| 场景编号 | 批次与工作量 | 实现 | 第一区组实测与十二组配对截图 |
|---|---|---|---|
| 1 | stress 480 万 | N、P、F | [mutex 优先级翻转](../case-1.png) |
| 2 | stress 480 万 | N、P、F | [mutex 多等待者](../case-2.png) |
| 3 | extra 160 万 | N、P、F | [mutex 链式传递加干扰](../case-3.png) |
| 11 | stress 480 万 | N、P、F | [rwsem 写等写加干扰](../case-11.png) |
| 12 | stress 480 万 | N、P、F | [rwsem 双读者双干扰](../case-12.png) |
| 18 | backend 160 万 | N、P、L | [线程态 rwlock 读写混合](../case-18.png) |

- [requests.csv.gz](requests.csv.gz) 包含六项全部三臂、每臂 2 次反序预检与 12 次正式冷启动。每个场景和启动组合含 256 条预热及 1,024 条计时，共 322,560 条，其中预热 64,512 条。只看正式区组的非预热请求时，共 221,184 条。每个场景每个实现正式样本为 12,288 条。四个 stress 场景共享同一次启动。
- [serial.jsonl.gz](serial.jsonl.gz) 每行是一个 JSON 对象，含 study、stage、boot、serial。serial 为未经裁剪的串口原文，按 UTF-8 编码后与原 serial.log 逐字节相同。126 个启动分别来自 3 批 × 3 臂 × 14 靴。摘要见 [stress](../../stress/raw.sha256)、[extra](../../extra/raw.sha256) 与 [backend](../../backend/raw.sha256)。
- 每行请求由 `study,stage,boot,id,loops,seq` 唯一定位。stage 的 screen、run 分别代表预检和正式区组。seq 从 0 起，低于 256 时 warmup 为 1。`got - attempt = wait_ns`，均为同一客体内 `ktime_get_ns()` 读数或其差值。不同启动的绝对时间戳不可相减。
- hpid、hcpu、aftercpu、obj 是 H 的线程 ID、尝试及获锁 CPU、目标锁地址。lpid0/1、lobj0/1 对应持有者。l0_end、l1_end 是工作结束时间，仍在解锁前。xpid、xobj、xtry、xgot 是早到请求者 X 的对应信息。无此角色时字段为 0。链式场景 H 请求桥接锁，X 请求低优先级任务持有的另一把锁。
- `--case` 后可以填上表任一编号。程序显示第一区组各实现的 seq=256，随后显示**该次启动**分布和**十二组配对**结果。计算细节见[报告第 4 节](../../README.md)及[分位数和最坏组](../showcase.md)。

以下命令从仓库文件提取与[真实终端截图](../six-serial.png)相同的 guest 串口行。整个过程离线运行。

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

## 与原始二进制的关系

这里只保留六项的等待复算字段。危及工作量一致性的反例还需要角色的完整时间、工作校验和、优先级和排他记录来判断。[完整复算器](../../../../../tests/proj63/latency16/review/six.py)读取本机每条 57 字段的 rows.bin、实际启动身份、镜像和候选摘要。运行 `bash tests/proj63/latency16/accept.sh six` 可重放这层核对，已保存[结果](../six/six-review.txt)。其他工作档、负例和失败批次见[原件索引](../sources.md)。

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
