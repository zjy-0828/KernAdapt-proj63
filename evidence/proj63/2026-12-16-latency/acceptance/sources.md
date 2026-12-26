# 原始数据与复算索引

**从仓库检出后即可复算六项代表性成绩。** [复算数据](portable/README.md)包含 126 次启动的串口原文和 322,560 条请求记录，涵盖预检、预热和正式测量。可对照[复算终端截图](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/six-git.png)和[各场景的等待分布](showcase.md)检查计算结果。

[固定负载与退化样本](fixed/README.md)另附 112 份启动日志和 1,039,360 条请求。可从原始记录复核供电切换时期的读钟异常、独立复验的两档结果及两项退化。两套数据包含同一批次的部分相同请求，不能把记录数直接相加。[终端截图](fixed.png)与[完整核验输出](verification.txt)可供对照。

完整原件根目录为 `results/dec16`，留在 WSL 工作区。下表各本机路径均相对这一目录。表内的批次报告与摘要可直接在仓库打开。仓库另存各次启动的统计结果、配对数据和校验清单。所有批次的原始二进制、逐请求时间戳、完整串口和客体镜像均在本机留存。核验全部任务的实际工作量时，需要读取本机每条记录中的 57 个字段。

## 冷启动对照

每批的预检和正式试验分开存放。配置代号按批次定义。表格按用途排列。每个子目录（如 01-F）含 serial.log、rows.bin、identity.json、result.json、qmp.jsonl、stderr.log 等原件。参数、镜像摘要和顺序见 plan.json，各次启动的返回状态见 outcomes.jsonl。逐次表由相应 rows.bin 导出，保留预热标识。[逐次表摘要](csv.sha256)和每批的原件清单用于核对完整性。

| 批次 | 用途 | 预检 | 正式原件 | 两阶段逐次表 | 摘要 |
|---|---|---|---|---|---|
| [stress](../stress/all.md) | 原始长档，保留供电切换和 10-N 异常 | `stress-check/` | `stress12/` | `stress-check-stats/timestamps.csv.gz` · `stress12-stats/timestamps.csv.gz` | [原件](../stress/raw.sha256) |
| [accept](../accept/all.md) | 冻结后一次五场景独立核验 | `accept-check/` | `accept12/` | `accept-check-stats/timestamps.csv.gz` · `accept12-stats/timestamps.csv.gz` | [原件](../accept/raw.sha256) |
| [brief](../brief/all.md) | 默认空闲，3.2 万和 32 万次 | `brief-check/` | `brief12/` | `brief-check-stats/timestamps.csv.gz` · `brief12-stats/timestamps.csv.gz` | [原件](../brief/raw.sha256) |
| [final](../final/all.md) | 默认空闲，32 万和 160 万次 | `final-check/` | `final12/` | `final-check-stats/timestamps.csv.gz` · `final12-stats/timestamps.csv.gz` | [原件](../final/raw.sha256) |
| [extra](../extra/all.md) | 早到请求、链式与多写者 | `extra-check/` | `extra12/` | `extra-check-stats/timestamps.csv.gz` · `extra12-stats/timestamps.csv.gz` | [原件](../extra/raw.sha256) |
| [readerorder](../readerorder/all.md) | 未启用服务的读者次序，含 F | `readerorder-check/` | `readerorder12/` | `readerorder-check-stats/timestamps.csv.gz` · `readerorder12-stats/timestamps.csv.gz` | [原件](../readerorder/raw.sha256) |
| [mutexowner](../mutexowner/all.md) | 中优干扰下的持有者观察，含 F | `mutexowner-check/` | `mutexowner12/` | `mutexowner-check-stats/timestamps.csv.gz` · `mutexowner12-stats/timestamps.csv.gz` | [原件](../mutexowner/raw.sha256) |
| [readerexit](../readerexit/all.md) | 两种独立的辅助服务策略 | `readerexit-check/` | `readerexit12/` | `readerexit-check-stats/timestamps.csv.gz` · `readerexit12-stats/timestamps.csv.gz` | [原件](../readerexit/raw.sha256) |
| [backend](../backend/all.md) | 原生、可睡眠后端、读者 PI 及服务 | `backend-check/` | `backend12/` | `backend-check-stats/timestamps.csv.gz` · `backend12-stats/timestamps.csv.gz` | [原件](../backend/raw.sha256) |
| [main](../main/all.md) | 早期 PI 开关与候选实现 | `main-check/` | `main12/` | `main-check-stats/timestamps.csv.gz` · `main12-stats/timestamps.csv.gz` | [原件](../main/raw.sha256) |
| [short](../short/all.md) | 早期候选的短工作段 | `short-check/` | `short12/` | `short-check-stats/timestamps.csv.gz` · `short12-stats/timestamps.csv.gz` | [原件](../short/raw.sha256) |
| [v5](../v5/README.md) | 原始布局，宿主时序失败，整批不作验收 | `v5-check/` | `v512/` | `v5-check-stats/timestamps.csv.gz` · `v512-stats/timestamps.csv.gz` | [原件](../v5/raw.sha256) |

## 从表格定位原始请求

1. 在[六项展示表](showcase.csv)或[固定负载表](key-cases.csv)中读取实验批次、场景编号、递推次数和配置代号。查该批的 boots.csv 确认 block。以 accept、ID 17、4,800,000、F、区组 01 为例，原始数据为 `accept12/01-F/rows.bin`，身份见 `accept12/01-F/identity.json`，时钟和边界见 `accept12/01-F/serial.log`。
2. 在该批 timestamps.csv.gz 中匹配 boot、id、loops、seq。正式样本在每个场景内从序号 256 开始。二进制布局为 57 个小端 uint64，按[字段顺序](../../../../tests/proj63/latency16/stats.py)读取。单次等待是 got 减 attempt。二进制和串口共同解释一次启动，逐次时间戳写在数组里。
3. 复核这次启动的 P50、P95、P99 和最大值。再查[六项配对表](six/six-paired.csv)或[固定负载配对表](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/key-effects.csv)的 each_pct，按第 01 至 12 区组排列。各场景各次启动的分位数、原始读钟间距、失败组号均随相应报告保留。[复现步骤](../reproduce.md)

## 构建、正确性和诊断

- stress 和 accept 两批 N、P、F、L 镜像来自 `images/separate/N/`、`images/separate/P/`、`images/notify/C/`、`images/notify-service/C/`。依次查 .config、compile.h、commands、source.sha256、members.txt、System.map 和 bzImage。夹具由 [fixture.sh](../../../../tests/proj63/latency16/fixture.sh) 生成。extra 和 backend 也按各自的实际镜像验收。[六项展示用镜像](six/six-images.csv)逐批列出版本与参数。
- `images/selected-core/C/`、`raw/selected-diag/`、`raw/selected-diag-tiers/`、`raw/notify-cancel/`、`images/release-off/Z/`、`raw/release-off/`、`raw/release-off/timestamps.csv.gz` 分别保存构建、诊断与兼容性数据。详见[回归结论](../checks/README.md)。诊断耗时不参加性能比较。
- 历史进展试验的每次运行和失败证据在 [pressure](../pressure/README.md)。早期 T 与 D 是中间组合。版本重复性见 [G/A/I 同一实现](../repeatability/version.md)，其中包括停止第二次试验的原件。

## 失败与未入选路径

- 工具链升级中出现[混用版本的无效先导](../toolchain/README.md)，保留全部 16 次启动。原始 [V5](../v5/README.md) 的启动次序不能通过审核。两个问题分别由同工具链和单调时序的独立试验补充，不合并原有数据。
- [先导总表](../pilots/README.md)包含早期读者登记、退出、转交、唤醒、调度及预约策略。另列[读者次序](../pilots/order/README.md)、[服务派发](../pilots/assist/README.md)、[选择协助](../pilots/selection/README.md)、[服务通知](../pilots/notify/README.md)、[读者退出](../pilots/retire/README.md)、[汇合期限](../pilots/budget/README.md)、[持有者观察](../pilots/owner/README.md)、[链式等待](../pilots/stretch/README.md)、[混合准入](../pilots/mixed/README.md)与[锁交接](../pilots/handoff/README.md)。各批原件清单与未选入组合保留在相应目录。
- [原长档](../stress/README.md)包含预检超限、供电切换、79 ms 以上的真实极值及 10-N 读钟异常。[独立复验](../accept/all.md)只补五项，未剔除或替换原批。[冻结范围](freeze.md)解释未执行的后续设想。

[返回总报告](../README.md)
