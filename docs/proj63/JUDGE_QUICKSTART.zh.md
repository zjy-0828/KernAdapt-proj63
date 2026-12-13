> 版本说明　下文记录 12 月 12 日原候选，当时容器尚未验证。12 月 13 日已用固定编译器从原包重建 Mixed 11，宿主与容器各启动一次。请优先使用[当前复现手册](../环境配置与复现.md)和[新增证据](../../log/mixed/docker-11/)。历史上下文及首版 Docker 命令仅供对照。

# proj63 评审速查：从一段串口记录看锁优先级传递

**先看取消用例。** 低优先级线程拿着内层锁，中优先级线程拿着外层锁、等待内层锁，高优先级线程又等在外层锁上。高优先级线程取消等待时，内层持锁者不能立即恢复基础优先级：中优先级线程还在等。这个例子同时检验跨锁传递、撤销捐赠以及剩余捐赠是否保留。

## 1. 手核一条链，再回放全部三项

以下相对路径以仓库根目录为准。使用包含本页的私有候选提交即可；若使用早先的 ZIP，则需在基线 `ffac872eced4a772b3ded8cf881b64a84d1b9949` 上按说明叠加，ZIP 并非完整仓库。已有 Linux / Bash 环境即可读证据，离线回放另需 Python 3、GNU Make 和 coreutils；不需启动虚拟机、安装 Docker 或提交比赛。

```bash
E=evidence/proj63/2026-12-12-mixed11
grep -nE 'P63M case=cancel phase=(base|middle|chain|cancelled|transfer) |P63M_ACT case=cancel role=H event=cancel_eintr ' < "$E/01-11.serial.txt"
make replay-proj63-mixed11
```

第一条命令直接读[原始串口](../../evidence/proj63/2026-12-12-mixed11/01-11.serial.txt)。`e2` 是内层持锁者的有效优先级；在本记录中，数字越小优先级越高：

| 串口行 | 观察 | 说明 |
|---:|---|---|
| 249 → 251 | `e2=89 → 59` | 中优先级线程开始等待内层锁。 |
| 253 | `e1=19, e2=19` | 高优先级沿外、内两把锁传到两个持锁者。 |
| 254 → 255 | 高优先级等待返回 `rc=-4`；`e2=59` | 高优先级捐赠已撤销，中优先级捐赠仍保留，并非直接退回 89。 |
| 259 | `e2=89` | 锁已交接，原内层持锁者恢复基础优先级。 |

第二条命令不是性能测试。它从归档输入重算[动作](../../evidence/proj63/2026-12-12-mixed11/actions.csv)、[快照](../../evidence/proj63/2026-12-12-mixed11/snapshots.csv)和[汇总](../../evidence/proj63/2026-12-12-mixed11/summary.csv)，与现场保存的三个 CSV 逐字节对照，并确认分析器会拒绝八种被故意改坏的记录。预期正例输出为 `1/1 boots; 3/3 scenarios`；八个负例指八种输入损坏，不是另外八次开机。见[离线复验收据](../../evidence/proj63/2026-12-12-mixed11/offline-replay.json)。

## 2. 证据索引：不要混用版本、基线与分母

| 证据 | 可以验证什么 | 边界 / 证据位置 |
|---|---|---|
| **本轮 Mixed 11，功能** | Linux 6.18 x86-64，QEMU TCG，2 vCPU。新编译的内核和 initramfs 冷启动 **1 次**；`mutex_rwsem`、`rwsem_mutex`、`cancel` **3/3 通过**。11 表示普通 mutex PI、rwsem PI 同开。 | [构建收据](../../evidence/proj63/2026-12-12-mixed11/build-verification.json) · [本次启动](../../evidence/proj63/2026-12-12-mixed11/01-11.json) · [清单](../../evidence/proj63/2026-12-12-mixed11/SHA256SUMS)。没有在这一轮测试宏关组、在线 LockCoop 或性能。 |
| **独立 B/C，显式线程态读写锁** | 同源宏关／开对照，两读者和三读者用例各组均 2/2。开启时四次选中读者提升并恢复（120→19→120）；未选中的第三读者不获捐，写者仍需等它退出。 | [候选 README 的支持范围](../../README.md)。这不是对非 RT 原生 `rwlock_t`、硬中断或 BH 承诺透明任务级 PI；B/C 不能与 Mixed 11 合算通过率。 |
| **历史 256 KiB，暖文件读取** | 冻结 V4-U 对原生 PI（E），6 对、12 次启动、1,632 条请求校验。正例高优先级线程等锁 P99 六对均降，六个候选/原生比值的中位数为 **0.169203×，下降 83.08%**；正例 CPU/请求为 0.942873×，普通正例的中位等锁时延比值却为 0.996461×（仅 3/6 更低）。 | 每臂 128 个正例独立排序取第 127 项，不把各次启动混成一组。负例较慢后台角色工作率为 0.755412×，BG1 最大进展间隔从约 2.4–3.4 ms 增至约 21.1 ms。[历史摘要](../../README.md)；原始 12 靴并非本页所链 Mixed 11 证据。 |
| **历史 16 KiB，文件服务** | 冻结旧版本 K（臂 F）对原生 E；6/6 正例 P99 更低、比值中位数约 0.11263×，但正例 CPU/请求约 1.6286×，较慢后台角色工作率约 0.94946×。两阶段 CPU 合计为 4.1046×。 | **不是当前 V4-U 的 16 KiB 补测。** 旧的页服务夹具也不是把 256 KiB 的真实暖文件读取简单换成 16 KiB，不能由两行推断请求大小对性能的因果影响。 |

[下载历史 256 KiB 的六行 P99 配对摘要](HISTORICAL_256K_P99.csv)。它是从已核验结果转录的可复算小表，不是原始请求，也不包含独立重建时钟、后台或正确性门槛所需的串口。要核对降幅，在仓库根目录运行：

```bash
python3 -c 'import csv,statistics,sys; from fractions import Fraction as F; a=list(csv.DictReader(sys.stdin)); r=[F(x["V4_U_p99_ms"])/F(x["native_E_p99_ms"]) for x in a]; print(f"{sum(x<1 for x in r)}/{len(r)}, median U/E={float(statistics.median(r)):.6f}")' < docs/proj63/HISTORICAL_256K_P99.csv
```

预期输出 `6/6, median U/E=0.169203`。若获提供历史完整独立证据包，请以 `manifest.json` 的 SHA-256 `e82aad815e1b3ea281447568a6d0bc00cc5d7634283c8348013c9f8bcf7d08a2` 识别 86 件输入，以原六行 `paired-comparison.csv` 的 SHA-256 `d03d366b300358bba50d1063cac3bc653f2092af2f4da3767daa0e62a9814db4` 区分它和这里的精简转录。两阶段总耗时配对比值中位数为 0.829817×，总 CPU 为 0.946135×，均不含阶段间隔。内部动作计数仍未闭合，故不据此归因改进机理。

## 3. 构建、来源与正式交付

- [复建说明和本地生成物指纹](MIXED11_REPRODUCE.md)：本地干净构建、启动及离线回放是三件不同的事。Docker 流程已写好，但尚未实际完成容器重建；不能写成“Docker 复建通过”。现有 x86-64 实测不等于官方目标架构验收。
- [本届增量与代码来源](../../ATTRIBUTION-PROJ63.md)：原 KernAdapt 的 LockCoop、LockBoost、LockNest、FlowCausal 和控制面与本届锁路径增量分列；保留各文件 SPDX 及上游署名，不将原作成绩记作本届新增。
- 正式提交视频（百度网盘）：**待补**。本页及候选包不是正式比赛提交，不占用提交机会。
