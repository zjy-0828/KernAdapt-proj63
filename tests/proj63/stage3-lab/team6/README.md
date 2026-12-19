# 第三阶段独立复核记录

2026-12-20，Zhou 的 WSL2 Ubuntu-22.04，Codex 辅助离线核查。首次读取时间为北京时间 05:16:31，见 [START](START)。起始检出为 `research/ka-stage3-1220` 的 `d5adce93414b351a5fba018cf00f0c3b3cb16bd7`。复核对象为 `prepare03` 和 `joint03` 留存的干净提交 **`3bb97c39578cfba1c37c04f6898d26776f151a53`**。实验主控有后续提交。本文按每批实际输入分别核账，所有原始相对路径从 `~/ka-stage3-1220` 起算。没有代队员签署，没有启动内核构建、客体、压测或推送。

| 任务 | 本次查到的证据 | 保留边界 |
|---|---|---|
| #05 | 原版稀疏文件正反向还原，历史 V5、P0、F、三片增量各有独立核对。另有 [规范化评审稿](format/README.md) | 实测原栈仍有样式错误。独立稿排除签名检查后零错误，未经编译或运行，不能替换实测身份 |
| #19 | 同一内核的一次短测。共同回归 28 行，MS、SM、单读者线程锁共 100 轮，24 个错误副本全部拒绝 | 原夹具完整分母由主控另验。本页只记录本批观察，不作默认合并或完整冻结结论 |
| #24 | 6 vCPU KVM 短测、启动前后绑核和退出通过。完成版检查器和内存语法自测可用 | 本记录落笔时没有 30 分钟长稳结果。另查主控实际批次是否生成完整长稳回执 |
| #29 | [设计及证据对照](design.md) 区分原作、历史 F、诊断和本轮候选 | 不代替根设计稿审定、外部平台答复或人工验收 |

## #05 如何复查各代差分

[源文件复算](source.json) 用原版 `linux-6.18.tar.xz` 的 SHA-256 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。只提取必要的 21 项原文件，覆盖 P0 的 17 项和 UDF 的 4 项。提取到本目录临时副本，所有补丁均读取冻结提交的 Git 原件，历史原件不变。

1. `kernel/locking/rwlock/linux-6.18-v5.patch` 对照同目录 `postimage.json` 得到 18/18。原补丁新增 5,671 行，`kernel/Kconfig.locks.orig`、`kernel/locking/rwbase_rt.c.orig`、`kernel/locking/rwsem.c.orig` 三个备份贡献 2,616 行。移除三段后补丁字节等于 P0 的 v5-clean，独立应用后 15/15 同摘要。两份快照均逆向还原原件。
2. [V3 分母](v3.json) 从原 ZIP 按字节读取，未运行附件程序。门禁日志 12 项包含 10 个功能片、v5-clean 和旧 V5。ZIP 有 11 个 .patch，缺旧 V5。两种快照不能相叠。附件 clean 为 110,649 B，3,454 处 CRLF 换为 LF 后为 107,195 B，摘要正好等于 P0 的 `d817e76f…`。原脚本对证据快照将 R3–R7 降为提示。28 条中有 1 处行尾空白、23 处长行、4 处 blocker 调用。R5 仅跟踪预处理条件，无法识别运行条件中的 IS_ENABLED。6.18 的 `include/linux/hung_task.h` 第 40–90 行为开宏提供实际函数，关宏提供空内联函数。四处提示不直接证明链接失败。脚本 R1 尝试在文件头行末识别 .orig，而旧快照路径后还带时间戳。本次直接解析路径并比对全量终态。
3. 正式试验路径为 `kernel/patches/p0-1215/patches.sha256` 五片、`kernel/patches/latency16/series` 24 片、`tests/proj63/stage3/{claim,signal,udf}.patch` 各一次。P0、F 分别核对 28 项。三片影响 6 处，其中两处与 F 重合，故终态 32 项。GNU patch 按零模糊应用，历史行偏移详列于 `source.json` 的 offsets。逐片逆序还原时，每一步都与相应正向状态一致。终态文件和补丁目标都无 .orig 或 .rej。
4. `candidate/lock-files.sha256` 属 F，`candidate/functional.sha256` 只覆盖增量 6 处。两表按后者覆盖前者取并集。共享工作树可追加其他测试对象，Makefile 的功能基底取 `candidate/Makefile.F`，实际联合测试的四个对象单独复核。不得对正在插桩的 UDF 共享源码作静态终态判定。
5. Linux 6.18 严格 checkpatch 的排除签名口径下，原 32 片独立检查有 401 个错误，其中 v5-clean 396，0005-restore-vm-fixtures 5。三片新补丁合计 0 错误、2 警告、0 CHECK。claim 和 signal 各缺一次提交说明，udf 已有说明。重排稿详见 [逐条警告](format/diagnostics.tsv)，保留旧栈与新稿各自的身份。

## #19 联合内核与 100 轮短测

[回执](joint.json) 记录镜像 SHA-256 `ba03e6538728c5a80654ca23eacb9ee9d70f74b961cce5860993e1001029557c`。源码、配置、System.map、Module.symvers、Makefile 和镜像与 `joint03/files.sha256` 对齐。对照 `logs/freeze03.sh`、`logs/freeze03.log`、`logs/freeze03.rc`，确认退出 0、无额外注入对象。解析 x86 启动协议的 payload_offset 和 payload_length，核对压缩载荷、解压后的内核 ELF 与 `obj/arch/x86/boot/compressed/vmlinux.bin{,.gz}`，内嵌 IKCONFIG 与实际配置逐字节相同。另记未压缩 vmlinux 及归档成员。客体启动横幅记录 GCC 11.4.0。以上只验证留档间的一致性，严格 W=1 和异机重建仍需单验。

客体为 Linux 6.18.0 x86-64 SMP PREEMPT、非 RT，开五个 PI 宏、LOCKDEP、PROVE_LOCKING、DEBUG_RT_MUTEXES、DEBUG_MUTEXES、DEBUG_RWSEMS 和 DEBUG_ATOMIC_SLEEP。QMP 初始暂停，KVM 已启用，6 个 vCPU 映射 WSL 逻辑 CPU 2、4、6、8、10、12，主进程为 0。核对前后调度统计、启动命令、退出和唯一的 KA_GUEST_DONE。未发现锁序、原子睡眠、panic 或 Oops 告警。串口有 ACPI 创建 genetlink family 失败消息，启动参数 nokaslr 未识别，故锁地址以实际 System.map 对照为准。

- GUARD 的四个定序场景核对结果码及下一写者顺序。匿名末读者还在时，写者必须继续等待。读者计数取消后，下一名写者必须重新入睡再由末读者唤醒。随机 32 轮中 2 次取消、30 次授予。
- CHAIN 的两个普通 mutex 场景核对 11 行等待边。最高捐赠取消后第二捐赠仍有效时为 44，第二人也撤销后回 79。CHECK 单独核对原生 rwlock 抢占、irqsave、BH，以及 mutex 和 rwsem 的 120→59→24→59→120、降级、各 256 次读写、双读者 79/74→24→79/74。
- JOINT 的第 1 轮可直接对照 PID 260、261、262 及四个锁地址。两条跨锁路径均见 `rc=-4 l2=19,59,89 clean=1`，显式线程态路径见 owner=260、donor=262、restored=89。末行汇总 100 轮，客体 elapsed_ns 为 49,083,008。串口只打印了一个完整的轮次样本，后 99 轮依赖相同夹具的逐轮断言和最终汇总，不可编造逐轮轨迹或据此给出 P99。
- 校验器在内存分别改动受信镜像、initrd、QEMU、BIOS、启动标识、对象、持有者、捐赠者、撤销顺序、返回码、清理、共同回归、退出码、KVM 和 CPU 掩码等，24/24 拒绝。详细项在 `joint.json` 的 rejected。长稳解析器自测单列，全部为内存测试，未生成假启动记录。

看板另要求普通 mutex 20 对、rwsem 40 靴/240 场景、旧线程态 20 靴/60 争用/120 原生契约、两轮 V5 A/B/C 和两类兼容各 3 靴。可共享启动但不能重复计冷启动分母。原框架与新批次按主控相应证据单独判断。原作 29/40 相关测试口径与 openEuler 的 140 个历史样本、28 个历史案例都不计入此处。

## 三组原始记录的交叉复核

[复核脚本](review_peers.py) 单独读取构建信息、QMP、调度记录及串口，不调用原启动器。[结果](peers.json) 列出 150 份可解析的功能记录，分属 UDF 42、晚发布 4、共同回归 1 和取消相关 103。包含能完整记录原缺陷的诊断启动。每次启动的原始串口摘要和启动标识都去重。不能将不同配置、不同夹具的记录相加充当 #19 任何一组分母。

### Team 1　UDF 与显式线程态接口

对照 F 的 199 行调用点记录、其中 6 处 UDF 相关引用、介质 512 个不同 ICB 和 4 臂诊断内核。smoke03 各臂各 1 靴，paired03 仅 reader 和 spin 各补 19 靴。两批 init 二进制及源码相同，cpio 摘要不同，分别记 1+19。每靴核对 10 次统计、9 个操作和 5 条边，另核对权限和清理。

- 真实 remount 与读并发、两个实际冷读者与 remount 的顺序捐赠都可定位。制造第二个同对象写者的场景含诊断调用。两个真实 remount 在外层 s_umount 串行，不能宣称实际调用点上已有两个真实写者同时争用同一内锁。
- 突发段每靴 248 文件、248 目录和 32 次重挂。每类 4,960 次观察中，reader 的 B 权限文件 0、目录 2，spin 的 B 权限文件 3、目录 2。A 占绝大多数，不能宣称两种权限状态均衡覆盖或证明性能获益。
- smoke01 编译失败，smoke02 发生 KA12_PAIR 与 STAT 交错而无法按格式验收。后者即使客体退出成功也保留作失败记录。

### Team 2　读者先计数后声明

按 4 和 6 vCPU 各 5 个注入点，每点 1,000 轮。f01 合计 10,000 轮，晚发布 4,000、匿名 2,000、发生继承 4,000。c01 的 10,000 轮分别为 0、6,000、4,000，两者恢复均为 10,000。读者在关门前计数、在写者访问槽后才声明，会落到匿名路径。修复消除已定位的晚发布，继承覆盖在这组注入中没有扩大。c01/regress 另核对 28 行，32 个竞争结果中取消 5、授予 27。

离线重跑原模型并比对 team2 的归档，F 的最短反例 6 步。候选探索 14,305 个状态、39,742 个转移。另重跑 team2 的独立枚举。模型只覆盖限定对象、槽数和顺序一致交错，未证明弱内存下的行为或一般活性。

### Team 3　取消、释放及进展

cancel01/smoke 中运行读者组两次信号至返回为 1,511,315,398 和 1,971,562,453 ns，超出 100 ms 目标。cancel02 对应两项为 35,958 和 28,454 ns。后者同时含 claim 与 signal，无法根据两次采样单独归因。

1. 定序 800 次，其中取消 400。竞争 20 靴，每靴三组各 50 次。run、sleep、reuse 分别取消 17、457、222 次。两类共 3,800 次，获锁 2,704，取消 1,096，后者全部在 100 ms 内返回，按最近秩取 P99 为 190,958 ns、最大 1,232,861 ns。重获 3,800。上述分位数只取取消样本，300 个无信号对照留在总分母。
2. 2、4、6 vCPU 各 20 靴，每靴 10,000 次多读者释放。600,000 次均为慢路径，取消 300,000。三种配置的单靴 P99 范围依次为 2,776–20,438、19,286–60,455、17,914–69,191 ns，各组最大为 558,871、471,746、1,611,230 ns。只有分靴汇总，不能由此还原合并 P99。DEBUG 配置没有覆盖快路径和延迟唤醒路径。
3. progress-4-20 在进入夹具前收到 SIGTERM，缺 result.json，不能按外层状态码计通过。progress-4-21 补测。21 次尝试中 20 次完整，末读者、计数取消、降级各 20,000，空锁试取 60,000。本项只覆盖一组调试配置，#15 全部配置仍需分列。

### 时钟与 #24

team1/paired03/spin/spin-1797715058756334149-004 和 cancel02/progress-4-2 的 QMP 事件墙钟分别回拨 476,289,000 ns 和 137,880,000 ns。前者 result 起止差为负。保留事件次序与客体结果，不据此估算宿主耗时或排除跨批重叠。

长稳检查器默认接受同一镜像、6 vCPU、ka_joint=1801。逐组对照 MS、SM、线程态读者与心跳，要求 61 组、轮次及时间递增、末行客体 elapsed_ns ≥ 1,801,000,000,000 和完整退出。若存在对应的 logs 批次，匹配 team5 的三次快照、同一启动 ID、QEMU 线程与调度计数，核验外层单调时钟跨度。外层跨度含启动和退出，只作交叉检查。没有匹配快照时，必须通过 QMP 墙钟覆盖检查。另查 team5 的间隔、频率与宿主资料。以上是待测标准，不能把短测或内存自测折算成长稳。

## 复验入口

依赖原环境留档，含冻结 Git 对象、candidate、各组目录和原工具链。执行位置为 WSL 的原路径。源码复算会读取原压缩包，耗用单核，应避开计量窗口。所有命令只做离线校验。临时提取仅在 team6 下进行。

```bash
cd ~/ka-stage3-1220
set -eo pipefail
(cd team6 && sha256sum -c SHA256SUMS)
python3 -IB team6/review_v3.py /mnt/c/Users/zhoujingyi/Desktop/学长建议/proj63-v3-delivery.zip | cmp - team6/v3.json
nice -n 18 python3 -IB team6/review_source.py . | cmp - team6/source.json
nice -n 18 python3 -IB team6/format/normalize.py . | cmp - team6/format/review.json
python3 -IB team6/review_joint.py . | cmp - team6/joint.json
python3 -IB team6/test_joint.py .
python3 -IB team6/review_peers.py . | cmp - team6/peers.json
python3 -IB team2/readers_sc.py | cmp - team2/readers_sc.json
python3 -IB repo/tests/proj63/stage3/model.py --serial {f01,c01}/late-{4,6}/serial.log | cmp - team2/model.replay.json
```

长稳客体退出且 after 文件落盘后，运行 `python3 -IB team6/review_joint.py . --soak soak01 --seconds 1801`。该命令只读既有 joint03/soak01 并将 JSON 输出到标准输出。由主控归档新回执，不覆盖本次 [短测](joint.json)。
