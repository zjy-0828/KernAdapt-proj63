# 固定负载与退化场景的离线复算

在仓库根目录执行以下命令，可从逐请求时间戳与客体串口重算固定负载结果，并核验未通过计时检验的原实验和两项双读者退化。只需 Python 3.10 或更新版本的标准库。

~~~bash
python3 -B tests/proj63/latency16/review/fixed.py
~~~

![原实验、独立复验、读者次序实验及服务派发记录的真实终端截图](../fixed.png)

终端的 `NF` 比较原生锁 N 与默认配置 F，`NL` 比较原生锁 N 与辅助服务配置 L，`FL` 比较 F 与 L。每行的两列 P99 分别对应左侧和右侧配置，单位为 µs。正号表示等待缩短，负号表示等待延长。星号表示未通过计时检验。终端按用途展示部分配对，程序在输出前复核下表所涉及的全部 56 项配对、224 个统计量。

| 实验 | 持有者递推次数 | 包含场景与配置 | 归档规模 |
|---|---:|---|---:|
| [stress](../../stress/README.md) | 480 万 | 1、2、6、9、12、14、17、20，配置 N、F、L。保留第 10 区组的读钟异常 | 42 次启动，430,080 条请求 |
| [accept](../../accept/README.md) | 160 万和 480 万 | 6、9、14、17、20，配置 N、F、L。保留 160 万次档 rwsem 双读者超过 5% 的预检 | 42 次启动，537,600 条请求 |
| [readerorder](../../readerorder/README.md) | 320 万 | 9、20，配置 N、F。分别复核无干扰 rwsem 与双干扰线程态 rwlock 的退化 | 28 次启动，71,680 条请求 |

同一批次的各配置均包括两次预检及 12 次正式冷启动。每条场景与启动组合保留 256 条预热和 1,024 条实测请求，共 812 个组合、1,039,360 条记录。这里的 stress 样本与[六项代表性数据](../portable/README.md)有重叠，两套复算的启动数和请求数不可相加。

## 验证方法

1. 核对[摘要清单](SHA256SUMS)。[串口归档](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/fixed/serial.jsonl.gz)按实验、阶段与启动编号索引，逐条还原后与实验的 `raw.sha256` 一一核对。根据原始时钟记录检查六个 vCPU 的 6,144 对连续读数。核对任务、CPU、FIFO 优先级、PI 开关和工作量。
2. 从[逐请求 CSV](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/fixed/requests.csv.gz)读取 `attempt` 和 `got` 两个客体单调时钟时间戳，单位为 ns。按锁地址、任务身份、请求序号及持锁者工作结束时间检查等待关系。以 `got − attempt` 计算完整等待时间，不扣除调度和交接成本。字段含义见[六项数据说明](../portable/README.md)。
3. 从两次预检计算 P50 的相对差距，按每次启动的最大读钟间隔复核分辨率。每个正式区组分别计算 P50、P95、P99、最大值和相对变化。按[全部配对记录](../effects.csv)核验每个区组、配对中位数、四分位距、最差与最佳区组、改善和持平次数、直接相除的变化及计时判定。
4. `stress` 的编号 12 和 `accept` 的编号 20 另查辅助服务的实际派发次数。服务计数包括两档递推和各自的预热，按 12 次正式启动汇总。不能用这个总数推断单档每次请求是否发生派发。

## 从完整实验记录导出

[核验与导出程序](../../../../../tests/proj63/latency16/review/fixed.py)从本地 `rows.bin` 的 57 个字段中摘出复算所需字段。完整工作区保留所有字段、未列入表中的对照、镜像及校验记录。以下命令在新目录生成摘录，按解压后的字节比较，避免压缩库版本造成的差异。

~~~bash
set -e
d=$(mktemp -d)
python3 -B tests/proj63/latency16/review/fixed.py --export "$d/fixed"
for f in requests.csv.gz serial.jsonl.gz; do
  cmp <(gzip -cd "$d/fixed/$f") <(gzip -cd "evidence/proj63/2026-12-16-latency/acceptance/fixed/$f")
done
~~~

[固定工作量与极值](../distribution.md) · [原始记录索引](../sources.md) · [实验报告](../../README.md)
