# 本地原件索引

**仅用 Git 检出文件即可复核六项。** [便携数据](portable/README.md)含对应 126 次启动的串口原文及 322,560 行请求。还可直接查看[六项复算截图](six-git.png)和[各实现分布](showcase.md)。完整工作校验需要本机每行全部 57 个字段。

完整原件根目录为 [results/dec16](../../../../results/dec16/)，留在 WSL 工作区。下表指向该目录的链接只在原工作区可用。Git 保存代码、报告、逐靴与配对汇总、图像、摘要和展示场景所需的上述字段。全部二进制、其他场景的完整串口、逐次表和客体镜像仍在本机，需与同机的 Linux 6.18 归档和 QEMU 运行目录一并保留。

## 冷启动对照

每批的预检和正式试验分开存放。各臂字母只在本批有效。表格按用途排列。每个子目录（如 01-F）含 serial.log、rows.bin、identity.json、result.json、qmp.jsonl、stderr.log 等原件。参数、镜像摘要和顺序见 plan.json，逐靴返回状态见 outcomes.jsonl。逐次表由相应 rows.bin 导出，保留预热标识。[逐次表摘要](csv.sha256)和每批的原件清单用于核对完整性。

| 批次 | 用途 | 预检 | 正式原件 | 两阶段逐次表 | 摘要 |
|---|---|---|---|---|---|
| [stress](../stress/all.md) | 原始长档，保留供电切换和 10-N 异常 | [预检](../../../../results/dec16/stress-check/) | [正式](../../../../results/dec16/stress12/) | [预检 CSV.gz](../../../../results/dec16/stress-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/stress12-stats/timestamps.csv.gz) | [原件](../stress/raw.sha256) |
| [accept](../accept/all.md) | 冻结后一次五场景独立核验 | [预检](../../../../results/dec16/accept-check/) | [正式](../../../../results/dec16/accept12/) | [预检 CSV.gz](../../../../results/dec16/accept-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/accept12-stats/timestamps.csv.gz) | [原件](../accept/raw.sha256) |
| [brief](../brief/all.md) | 默认空闲，3.2 万和 32 万次 | [预检](../../../../results/dec16/brief-check/) | [正式](../../../../results/dec16/brief12/) | [预检 CSV.gz](../../../../results/dec16/brief-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/brief12-stats/timestamps.csv.gz) | [原件](../brief/raw.sha256) |
| [final](../final/all.md) | 默认空闲，32 万和 160 万次 | [预检](../../../../results/dec16/final-check/) | [正式](../../../../results/dec16/final12/) | [预检 CSV.gz](../../../../results/dec16/final-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/final12-stats/timestamps.csv.gz) | [原件](../final/raw.sha256) |
| [extra](../extra/all.md) | 早到请求、链式与多写者 | [预检](../../../../results/dec16/extra-check/) | [正式](../../../../results/dec16/extra12/) | [预检 CSV.gz](../../../../results/dec16/extra-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/extra12-stats/timestamps.csv.gz) | [原件](../extra/raw.sha256) |
| [readerorder](../readerorder/all.md) | 未启用服务的读者次序，含 F | [预检](../../../../results/dec16/readerorder-check/) | [正式](../../../../results/dec16/readerorder12/) | [预检 CSV.gz](../../../../results/dec16/readerorder-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/readerorder12-stats/timestamps.csv.gz) | [原件](../readerorder/raw.sha256) |
| [mutexowner](../mutexowner/all.md) | 中优干扰下的持有者观察，含 F | [预检](../../../../results/dec16/mutexowner-check/) | [正式](../../../../results/dec16/mutexowner12/) | [预检 CSV.gz](../../../../results/dec16/mutexowner-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/mutexowner12-stats/timestamps.csv.gz) | [原件](../mutexowner/raw.sha256) |
| [readerexit](../readerexit/all.md) | 两种实验性服务策略，无交付 F | [预检](../../../../results/dec16/readerexit-check/) | [正式](../../../../results/dec16/readerexit12/) | [预检 CSV.gz](../../../../results/dec16/readerexit-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/readerexit12-stats/timestamps.csv.gz) | [原件](../readerexit/raw.sha256) |
| [backend](../backend/all.md) | 原生、可睡眠后端、读者 PI 及服务 | [预检](../../../../results/dec16/backend-check/) | [正式](../../../../results/dec16/backend12/) | [预检 CSV.gz](../../../../results/dec16/backend-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/backend12-stats/timestamps.csv.gz) | [原件](../backend/raw.sha256) |
| [main](../main/all.md) | 接手版开关与早期候选 | [预检](../../../../results/dec16/main-check/) | [正式](../../../../results/dec16/main12/) | [预检 CSV.gz](../../../../results/dec16/main-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/main12-stats/timestamps.csv.gz) | [原件](../main/raw.sha256) |
| [short](../short/all.md) | 早期候选的短工作段 | [预检](../../../../results/dec16/short-check/) | [正式](../../../../results/dec16/short12/) | [预检 CSV.gz](../../../../results/dec16/short-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/short12-stats/timestamps.csv.gz) | [原件](../short/raw.sha256) |
| [v5](../v5/README.md) | 原始布局，宿主时序失败，整批不作验收 | [预检](../../../../results/dec16/v5-check/) | [正式](../../../../results/dec16/v512/) | [预检 CSV.gz](../../../../results/dec16/v5-check-stats/timestamps.csv.gz) · [正式 CSV.gz](../../../../results/dec16/v512-stats/timestamps.csv.gz) | [原件](../v5/raw.sha256) |

## 从表格定位原始请求

1. 在[六项展示表](showcase.csv)或[固定负载表](key-cases.csv)中读取 study、id、loops 和臂。查该批的 boots.csv 确认 block。以 accept、ID 17、4,800,000、F、区组 01 为例，原始数据为 [01-F/rows.bin](../../../../results/dec16/accept12/01-F/rows.bin)，身份见 [identity.json](../../../../results/dec16/accept12/01-F/identity.json)，时钟和边界见 [serial.log](../../../../results/dec16/accept12/01-F/serial.log)。
2. 在该批 timestamps.csv.gz 中匹配 boot、id、loops、seq。正式样本在每个场景内从序号 256 开始。二进制布局为 57 个小端 uint64，按[字段顺序](../../../../tests/proj63/latency16/stats.py)读取。单次等待是 got 减 attempt。二进制和串口共同解释一次启动，逐次时间戳写在数组里。
3. 复核该靴 P50、P95、P99 和最大值。再查[六项配对表](six/six-paired.csv)或[固定负载配对表](key-effects.csv) 的 each_pct，按第 01 至 12 区组排列。各场景逐靴分位数、原始读钟间距、失败组号均随相应报告保留。[复现步骤](../reproduce.md)

## 构建、正确性和诊断

- stress 和 accept 两批 N、P、F、L 镜像来自 [separate/N](../../../../results/dec16/images/separate/N/)、[separate/P](../../../../results/dec16/images/separate/P/)、[notify/C](../../../../results/dec16/images/notify/C/)、[notify-service/C](../../../../results/dec16/images/notify-service/C/)。依次查 .config、compile.h、commands、source.sha256、members.txt、System.map 和 bzImage。夹具由 [fixture.sh](../../../../tests/proj63/latency16/fixture.sh) 生成。extra 和 backend 也按各自的实际镜像验收。[六项展示用镜像](six/six-images.csv)逐批列出版本与参数。
- [纯锁构建](../../../../results/dec16/images/selected-core/C/)、[主诊断](../../../../results/dec16/raw/selected-diag/)、[受压进展](../../../../results/dec16/raw/selected-diag-tiers/)、[待发唤醒与信号交叉](../../../../results/dec16/raw/notify-cancel/)、[关宏构建](../../../../results/dec16/images/release-off/Z/)、[关宏启动](../../../../results/dec16/raw/release-off/)、[关宏逐次 CSV.gz](../../../../results/dec16/raw/release-off/timestamps.csv.gz)与[回归结论](../checks/README.md)。诊断耗时不参加性能比较。
- 历史进展试验的每次运行和失败证据在 [pressure](../pressure/README.md)。早期 T 与 D 是中间组合。版本重复性见 [G/A/I 同一实现](../repeatability/version.md)，其中包括停止第二次试验的原件。

## 失败与未入选路径

- 工具链升级中出现[混用版本的无效先导](../toolchain/README.md)，保留所有 16 靴。原始 [V5](../v5/README.md) 的启动次序不能通过审核。两个问题分别由同工具链和单调时序的独立试验补充，不合并原有数据。
- [先导总表](../pilots/README.md)包含早期读者登记、退出、转交、唤醒、调度及预约策略。另列[读者次序](../pilots/order/README.md)、[服务派发](../pilots/assist/README.md)、[选择协助](../pilots/selection/README.md)、[服务通知](../pilots/notify/README.md)、[读者退出](../pilots/retire/README.md)、[汇合期限](../pilots/budget/README.md)、[持有者观察](../pilots/owner/README.md)、[链式等待](../pilots/stretch/README.md)、[混合准入](../pilots/mixed/README.md)与[锁交接](../pilots/handoff/README.md)。各批原件清单与未选入组合保留在相应目录。
- [原长档](../stress/README.md)包含预检超限、供电切换、79 ms 以上的真实极值及 10-N 读钟异常。[独立复验](../accept/all.md)只补五项，未剔除或替换原批。[冻结范围](freeze.md)解释未执行的后续设想。

[返回总报告](../README.md)
