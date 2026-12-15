# Dot 本地集成与复验

可以把本分支交给队友复核原始记录。正式封版仍需补做同版功能矩阵、并发与性能验收、异机复建和人工核签。先在现有 Linux 6.18、x86_64 非 RT 环境推进。赛题对显式线程态接口和平台的接受范围待官方确认。

## 从干净 checkout 开始

仓库根目录需要 Python 3.10+ 和 GNU Make。使用完整 Git 历史、保持原始换行和 Linux 符号链接。建议使用 `git -c core.autocrlf=false clone` 进行新检出。旧实验含绝对路径，离线检查无需访问原机器。以下命令不需要网络、root、QEMU、Docker 或已编译内核。

~~~bash
git rev-parse HEAD
git status --short --branch
make replay-p0
make replay-rwsem-abba
make verify-dot
~~~

| 入口 | 预期输出及可核对的原件 |
|---|---|
| `make replay-p0` | [三次云端启动](../../evidence/proj63/2026-12-15-p0/guest/status.json)共用一套新镜像。输出每次 UUID、用例数 6/3/2 和原始行号。 |
| `make replay-rwsem-abba` | [独立宏关、开、开、关](../../evidence/proj63/2026-12-15-p0/abba/rwsem-abba-once/evidence/)共四次普通 rwsem 启动，24 个功能用例、316 个事件。输出 `recorded IDs only`。 |
| `make replay-p0-history` | 先读[旧 WSL 记录](../../evidence/proj63/2026-12-15-p0/wsl/)，再读云端三次启动。旧 mutex 没有客体 UUID。独立 Mixed 11 中 L2 的有效优先级依次为 89、59、19、59、89。 |
| `make test-p0` | [检查脚本](../../tests/proj63/integration/)核对输入、反例、读者模型和诊断记录。预期先拒绝 24、17、6、3 组负例，再独立检查三槽归档。诊断中保留的失败会明确显示。 |
| `make verify-dot` | 组合历史、ABBA 和 `test-p0`，核对 258 份交接原件，并从固定 Git 基线复算历史数据。末行含 `0.169203 0.942873 0.755412`。这一步需要 Git。 |

`verify-dot` 对当前目录中的交接原件做字节校验。随后从明确的历史提交读取 `log/SHA256SUMS` 列出的 490 项，按 Git 中记录的 14 个链接核对目标字节。临时目录中用原始脚本复读 V5 共 12 次启动并拒绝错误 C 镜像，核对旧 C 的生命周期和负载收据，再检查 SQLite 四个区组共八次 CPU 放置。只校验各自历史提交的记录，无法据此判断当前镜像的状态。

Windows 的换行转换与符号链接占位符会影响旧目录的直接校验。这里调用旧生命周期解析器读取已核对的字节，保留 Linux 现场加载器的文件检查。`verify-dot` 不包含旧 Linux 命令的全套环境验证。完整的 `make verify` 和 `make test-all` 仍按[Linux 复现手册](../环境配置与复现.md)执行。

只要复读三次启动，可直接执行 `python3 -X utf8 -IB tests/proj63/integration/demo.py replay-cold`。Windows 已安装 MinGW Make 和 Python 的环境可用 `mingw32-make verify-dot PYTHON=python`。完整构建和启动限 Linux。

### 如何读优先级

内核有效优先级数值越小，优先级越高。先核对持有者、锁和触发时序，再读取数值。

- [普通 rwsem](../../evidence/proj63/2026-12-15-p0/guest/evidence/rwsem/serial.txt) 第 243、246、249、251、253 行的同一持有者为 79 → 39 → 19 → 39 → 79。高优先级等待者取消后仍有一份捐赠，最后恢复到基础值。另批 ABBA 宏关时五个点均为 79。
- [显式线程态读写锁](../../evidence/proj63/2026-12-15-p0/guest/evidence/rwlock/serial.txt) 第 224、226、227 行为 79 → 19 → 79。调用方必须能睡眠并显式迁移。原生非 RT `rwlock_t` 的无争用检查不能证明 IRQ/BH 上的 PI。
- [双槽读者 C](../../evidence/proj63/2026-12-15-p0/guest/evidence/cboot/serial.txt) 第 242、247、252 行为不同任务。两个登记读者先后达到 19，第三名匿名读者保持 120，仍约束写者准入。此批未联合启用 LockCoop。
- 以上 11 个功能用例分属三次启动。Mixed 11 另有[测量批次](../../evidence/proj63/2026-12-12-mixed11/)和[Docker 记录](../../log/mixed/docker-11/)。Docker 已独立复建 Mixed 11，全套三锁和调度器的无缓存构建仍待验证。

ABBA 回放用已有观察记录里的 FIFO 身份核对封存摘要。只有原机保留原目录、管道和 inode 时才可执行 `python3 -X utf8 -IB tests/proj63/integration/demo.py audit-site /原监督目录`。该路径应包含 `rwsem-abba-once` 和两份外部记录。复制件无法通过现场核验，请勿重建 FIFO 充当原件。

## 离线失败如何定位

| 现象 | 处理 |
|---|---|
| 缺少 `2b35893a…` 的 blob | 用 `git cat-file -e '2b35893a962987959c99762af96886c0fe455393^{commit}'` 检查。若当前目录是导出树或浅克隆，指定 `make verify-dot DOT_REFERENCE=/已有完整仓库`。脚本不会联网补取。 |
| 清单不匹配、文件缺失、事件顺序或 UUID 被拒绝 | 根据[原件索引](../../evidence/proj63/2026-12-15-p0/origin/files.tsv)核对路径与 SHA-256，先检查换行转换和是否混用不同批次。保留首个错误，勿重算摘要掩盖差异。 |
| 找不到镜像、输出目录已存在或工具链不符 | 按下节检查输入与实际版本。现场命令不会改用留存串口。`preflight-p0` 仅做静态核对，不能证明编译、打包、QEMU 版本或启动成功。 |

## 可选的内核源码检查与现场实验

以下步骤单独执行。原始[功能包说明](../../kernel/patches/p0-1215/README.md)假定包与仓库并排解压。**仓内集成请在仓库根目录用下列命令。** 五片顺序见[补丁摘要](../../kernel/patches/p0-1215/patches.sha256)。前两片来自固定基线，第三片去掉 V5 的备份区段，第四片隔离旧夹具，第五片恢复测试源。不得再叠加旧 SERIES、独立 rwsem 或 Mixed 11 系列。默认 V5 与旧演示入口保留。

### 只检查补丁

准备 GNU patch 与原版 Linux 6.18，源码包 SHA-256 应为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。两条命令任选一条。树模式只读清单内的 17 个原文件，不验证整棵 Linux 树。

~~~bash
make check-p0 LINUX=/data/linux-6.18.tar.xz
python3 -X utf8 -IB tests/proj63/integration/source.py --tree /data/linux-6.18
~~~

[本地源码收据](../../evidence/proj63/2026-12-15-p0/source-roundtrip.json)来自树模式。临时目录中零模糊应用五片，校验 28 个终态文件，逆序撤销后恢复原 17 个文件。该收据标明 `kernel_built=false`、`guests=0`。云端的[完整链接记录](../../evidence/proj63/2026-12-15-p0/build/link.txt)另存，镜像摘要以 `3d26942176f26bd1` 开头。

### 从零构建并启动

现场需获准使用的隔离 Linux x86_64 环境，普通账号、Python 3.11+、Git、GNU 工具及[固定工具链和依赖](../../kernel/patches/p0-1215/README.md)。参考[构建环境](../../evidence/proj63/2026-12-15-p0/build/toolchain.txt)使用 Debian 13、GCC 14.2.0-19、binutils 2.44、GNU Make 4.4.1。另需静态 glibc、对应的 QEMU 10.0.13 和 BIOS。构建使用 4 个并行任务，建议预留至少 6 GiB。选取仓库外无空格、父目录可写的两个新路径。

~~~bash
set -euo pipefail
export LINUX=/data/linux-6.18.tar.xz
export P0_BUILD=/data/p0-build-new
export P0_OUT=/data/p0-guests-new
make build-p0
cat "$P0_BUILD/artifacts.json"
sha256sum "$P0_BUILD/obj/arch/x86/boot/bzImage"
~~~

将本机镜像摘要与 `artifacts.json` 独立核对后，在同一 Bash 会话中输入该值。不要照抄云端摘要。下列 `demo-p0` 会新开三次 QEMU TCG，2/4/6 vCPU 各一次，每次 512 MiB，超时上限分别为 60/60/90 秒，另留强停时间。遇到首个失败即停。复读时保留本机输出和完整构建树。

~~~bash
read -r -p '已核对的本机 bzImage SHA-256 ' IMAGE_SHA
export IMAGE_SHA
make preflight-p0
make demo-p0
make replay-p0-local
~~~

交接请记录实际操作者、机器是否独立、工具链、提交、配置、启动参数、镜像与 initrd 摘要、逐次 UUID、串口和失败原件。仅同机更换操作者无法验收 #27。`make demo-p0` 仅覆盖 6/3/2。完整演示还需同版普通 mutex、双向跨锁、双读者及协同验证。

## 本轮仍须保留的反例

| 原任务 | 可追溯结果 | 验收缺口 |
|---|---|---|
| #05、#13 | [严格 W=1](../../evidence/proj63/2026-12-15-p0/diagnostics/w1-final.PTCzcdqD/link.txt)退出 2。[调整 KCFLAGS](../../evidence/proj63/2026-12-15-p0/diagnostics/w1-d2.DaUu0WnW/link.txt)后退出 0。 | 分离上游警告与新增警告，按相同编译策略复测。 |
| #08–10、#17、#18 | [有界模型](../../tests/proj63/integration/models/results.json)包含六步晚登记反例。[历史三槽](../../tests/proj63/integration/models/group-replay.json)为 20 份串口、60 个用例。 | 需要两槽内核定向交错，检查慢释放抢占、运行读者、同槽复用与信号竞争。模型不能确认真实内核已触发。 |
| #14 | [两份对象日志和中断记录](../../evidence/proj63/2026-12-15-p0/diagnostics/ww/)仅能确认 M0/M1 的 smoke 对象编译退出 0。M0 链接最后是心跳，退出码未知。M1 链接未开始。 | 新建两臂输出，保留镜像、完整串口与运行结果，再做 ww_mutex 矩阵。 |
| #19 | 上述四次普通 rwsem 的宏对照已能离线回放。 | 同一候选仍需三锁、跨锁取消、错误镜像和错误顺序等完整回归。 |
| #11、#20 | [两份轨迹](../../evidence/proj63/2026-12-15-p0/diagnostics/trace/)各有 21 对 PI 事件和 272/276 次加片，涉及的锁集合不相交。另有[定时 trampoline panic](../../evidence/proj63/2026-12-15-p0/diagnostics/transport_timed/01-2-trampoline.serial.txt)。 | 不能据此确认同锁捐赠中抑制加片。另行定位[历史多线程 TCG 异常](../../log/cooperation/workload-rwsem-mttcg.serial)，不要混作同一故障。 |
| #21–26 | [16 KiB 兼容组](../../evidence/proj63/2026-12-15-p0/diagnostics/n16_compat/u.serial)负例窗内一个后台线程工作量与 CPU 均为零。[顺序诊断末次](../../evidence/proj63/2026-12-15-p0/diagnostics/n16_order_c_run/execution/n16-order1-a1-u/serial)报告 TSC 和 sched_clock 不稳，当前时钟仍为 HPET。 | 合格计时配对为零。先固定计时健康、工作量、亲和性、配对与后台进展判据，再按预登记重测。 |

### 性能对照的适用范围

[复算程序](../../tests/proj63/integration/warm.py)从固定基线的 12 份历史 V4 串口按启动顺序配出 6 对 256 KiB 暖读拓扑 A。每次取 128 个正例锁等待的第 127 个有序值作为 P99，另有 8 个负例。先按对求 U/E，再取六个比值的中位数。E 为原生 PI，U 为依赖辅助组。高优先级锁等待比为 0.169203，六对均下降。正例 CPU/请求比为 0.942873，五对下降。负例较慢后台速率比为 0.755412，六对均下降。三次启动动作计数不闭合。保留[逐次数据](../../evidence/proj63/2026-12-15-p0/facts/warm256.json)及后台代价，不能外推到本候选或整体性能。

[KVM 预检](../../evidence/proj63/2026-12-15-p0/diagnostics/kvm_check/timed/)与 [skip_empty](../../evidence/proj63/2026-12-15-p0/diagnostics/skip_empty/timed/)各有六对解码收据，未收录配套全量串口。前者 on/native 的读速率比为 0.885557，W2 零进展各 3/6、0/6。后者 candidate/reference 读速率比为 0.863566，W2 零进展各 4/6、3/6。这些是收据复核，两批配置和对照各异。

## 来源与版本

Dot 交接时没有统一候选 HEAD。本地基于 `2b35893a962987959c99762af96886c0fe455393` 选择性集成。交接总包 `KernAdapt-proj63-handoff-20261215-small.zip` 的 SHA-256 为 `79c105c18b26702618258ec1a38c4edbd5f3bf3401beedc9d46ec3fd3a566eb2`。原始包与本分支的 Git 提交分别记录。来源索引只列选入的原件，未收录部分见[缺失表](../../evidence/proj63/2026-12-15-p0/origin/MISSING.tsv)和[大文件清单](../../evidence/proj63/2026-12-15-p0/origin/LARGE.tsv)。

- [交接原件映射](../../evidence/proj63/2026-12-15-p0/origin/files.tsv)逐份记录仓内路径、摘要和包内路径。`demo.py`、`negative.py` 改编自 `31-demo/proj63-resume-1215/demo/{demo,test_demo}.py`，本地增补便携回放、现场身份区分、路径绑定和反例。新增检查器与独立收据使用各自的 Git 身份。
- 文档基于 [03 号来源差分](../../evidence/proj63/2026-12-15-p0/origin/03-ai-origin-signoff.patch)及 [04 号设计差分](../../evidence/proj63/2026-12-15-p0/origin/04-README与设计稿.patch)修订。旧稿 01/02 不重复叠加。独立原型、临时构建树及大镜像未作为正式实现导入。
- [历史事实索引](../../evidence/proj63/2026-12-15-p0/facts/claims.md)的行号对应固定基线。复核覆盖 30 条记录的 50 处引用、480 行历史 CSV、48 个统计值及四图摘要。抽样重算只复核原抽样过程。[103 个历史目录](../../evidence/proj63/2026-12-15-p0/facts/archive-103.md)按原提交计数，未逐目录复跑。
- 后续按[评审清单](评审清单.md)和[来源说明](../../ATTRIBUTION-PROJ63.md)逐项签核。开发记录、队友复验、平台正式存档各自留证。
