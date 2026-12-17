# 纯锁构建与独立诊断客体

[完整配置](selected-core.config) · [24 个补丁和输出源码摘要](selected-core.json) · [锁归档成员](selected-core-members.txt) · [构建产物摘要](selected-core.sha256) · [诊断原件摘要](selected-raw.sha256)

纯锁镜像的 SHA-256 为 8d2fc77b958a7f508af5d1834df6c72a505b6881a420bca337b07136c3c20f67。x86-64、GCC 11.4、CONFIG_PREEMPT、SMP、HZ=1000，配置最多 8 CPU，启动 6 个 vCPU。与普通 F 计时镜像的配置文件和 candidate.json 完全相同。kernel/locking 的对象清单逐项核对，纯锁镜像少一个 p63bench.o。仅在带夹具的客体中执行测量，纯锁构建用于核对可独立编译和链接。

## F 的实测回归

[主诊断摘录](selected-diag.txt) · [三优先级摘录](selected-diag-tiers.txt) · [完整串口](serial/selected-diag.log.gz) · [三优先级原件](serial/selected-diag-tiers.log.gz)

| 观察点 | 实际结果 |
|---|---|
| 非 RT 原生 rwlock_t | 读写排他、抢占、irqsave、BH 和状态恢复通过 |
| mutex 和 rwsem 取消 | 两者返回 -EINTR，优先级轨迹同为 120 → 59 → 24 → 59 → 120 |
| rwsem 写降读 | 降级后允许另一读者，最终恢复写排他 |
| 读者等待和取消 | GUARD 四例及匿名末读者通过，32 次竞争出现 8 次取消和 24 次获取 |
| 链式 PI | CHAIN 检查持有者和桥接线程，最高捐赠撤销后保留次高捐赠，最终恢复 |
| 最后一次读释放 | WAKE 分别检查在 guard 上睡眠、转为等物理计数、匿名读者。REL 32 轮均防止在公布物理退出前切走 |
| 混合准入和恢复 | MIXED、ADMIT 通过，检查单次让行、有效期、取消、实际获取顺序和重用 |
| 显式服务 | 两类锁在 CPU2 或 CPU5 各连续运行 4 个周期，检查两条 PI 依赖、槽复用和静止停止 |
| 持续竞争 | FAIR 6/6 及 TIERS 4/4 通过两窗进展、恢复和排他。本机有限时长结果无法证明无条件无饥饿，性能代价见[进展试验](../pressure/) |

诊断启用了故意拉长竞争窗口的钩子，其耗时不能用于性能排名。主诊断早于新增的信号与待发唤醒交叉试验，后者单列。各诊断均有独立原始行核对。正式数据另以每条记录的锁对象、线程、CPU、工作校验和、物理持有区间和最终优先级为准。

### 从客体串口检查撤销与进展

下面两张真实 XTerm 截图分别从主诊断和三优先级诊断的原始串口提取。相同启动的串口原文以 gzip 无损压缩保存在 [serial/](serial/)。解压后的摘要应与[原始记录](selected-raw.sha256)中相应的 serial.log 条目一致。

![取消、写降读、链式撤销、原生自旋语义与保护退出回归](recovery.png)

两个 `rc=-4` 表示请求因信号取消。`120,59,24,59,120` 的倒数第二个值说明撤销较高捐赠后保留了另一条仍有等待者的依赖。原生 rwlock 一行同时记录读写、禁抢占、IRQ、BH 与恢复结果。

![持续竞争下写者在两个观测窗口内均有进展](progress-summary.png)

第二张截图只提取各个用例的 case 和 DONE 行。两个观察窗分别看 low_first 和 low_second。TIERS 还需要看 mid_first 和 mid_second。每一行 both、restored、exclusive 均为 1，四条 TIERS 都有 timeout=0。另存[两名读者场景的逐任务记录](progress.png)，完整数字以串口为准。

仅检出仓库时可以运行以下命令复核三份诊断串口。

```bash
cd evidence/proj63/2026-12-16-latency/checks
gzip -dc serial/selected-diag.log.gz | grep -E 'P63(CHECK|CHAIN case=|.* PASS)'
gzip -dc serial/selected-diag{,-tiers}.log.gz | grep -E 'P63(FAIR|TIERS) (case|DONE)'
gzip -dc serial/notify-cancel.log.gz | grep -E 'P63(WAKECANCEL |ASSIST cycle=4 )'
```

从仓库根目录核对本地原件。

```bash
e=$(realpath evidence/proj63/2026-12-16-latency/checks)
r=results/dec16
(cd "$r/images/selected-core/C" && sha256sum -c --quiet "$e/selected-core.sha256")
(cd "$r" && sha256sum -c --quiet "$e/selected-raw.sha256")
cmp "$r/images/notify/C/.config" "$r/images/selected-core/C/.config"
cmp "$r/images/notify/C/candidate.json" "$r/images/selected-core/C/candidate.json"
python3 -B tests/proj63/latency16/general_check.py --diagnostic \
 "$r/raw/selected-diag" "$r/raw/selected-diag-tiers"
```

## 取消与服务线程的独立核验

[新增信号试验摘录](notify-cancel.txt) · [完整串口](serial/notify-cancel.log.gz) · 启动身份 `results/dec16/raw/notify-cancel/identity.json`

selected-diag 和 notify-cancel 的 24 个补丁的清单及 32 µs 观察参数均与 F 对应。为控制释放与唤醒的相对次序，两台诊断内核在 rwsem.c 和 rwbase_rt.c 另有诊断点。其余五个输出文件与冻结版相同。这些客体只用于正确性。计时镜像核对过链接对象，没有编入这些诊断用例。

- 在待发唤醒与信号交叉时，控制信号与唤醒的先后顺序，分别观测到返回值 −4 和 0。两者的排空、恢复和实例重用均为 1。保护退出窗口的 32 轮额外检查全部通过。
- CPU2、CPU5 分别运行两种锁的服务。每种组合重复 4 次。平行阶段两个读者的内核优先级为 19 和 49，分别来自 H 和额外的 FIFO50 服务。形成汇合链后为 19 和 19，最后恢复至 89 和 89。各组均在第 4 次完成后正常停止。数值越小代表实际内核优先级越高。
- F 的 TIERS 直接记录中，两种锁、有无持续读者的四个场景全部通过。FIFO10 与 FIFO25 各自在每个一秒窗至少获取 466 次。另有 FAIR 六例。这里使用冻结版的单次诊断结果。历史[多轮预约实验](../pressure/README.md)测的是中间实现，其成功次数独立列示。由此无法推断任意任务数下的等待上界，也没有用服务机制的功能验证替代多人持续竞争。

[一键核验](../reproduce.md)会读取三次诊断启动的原件，校验摘要、重放全部行，并检查上述串口信号。

## 五项 PI 配置全部关闭

我们在冻结的锁源码上关闭五项 PI 配置，单独编译 Z 镜像，用 QEMU/KVM 启动客体。Z 与默认配置 F 的 24 个补丁和 7 份输出源码逐一相同。核对编译参数时使用同为 GCC 11.4.0（Ubuntu 22.04.5）的 N、F 和 Z 三份镜像。三者的通用配置与归一化编译命令一致。Z 仅用于兼容性验证。六项代表性时延对应的工具链记录见[镜像清单](../acceptance/six/six-images.csv)。

![宏关闭后从构建记录和客体请求复核兼容性](disabled.png)

| 检查项 | 实测结果 |
|---|---|
| 配置与链接 | `MUTEX_PI`、`RWSEM_PI` 均关闭，其余三项依赖开关未启用。实际串口为 `pi=00000`，未启动服务线程。链接成员中没有 `ww_rt_mutex.o`，未发现被检查的项目 PI 实现符号 |
| 请求覆盖 | 28 个场景、52 个场景与工作量组合。43,072 条正式请求和 416 条预热记录全部通过结构与工作量校验 |
| 三类普通锁 | 22 个竞争场景、两档工作量，每档 64 次测量加 8 次预热。共 3,168 条记录，持锁者在释放前后的内核优先级均为 89。双读者时同时检查两名读者 |
| 原生 rt_mutex | 原生参考锁仍保留自身的优先级继承。反转场景的 144 条记录均观测到有效值由 19 恢复至 89 |

[生效配置](disabled.config) · [镜像与构建核验](disabled-image.json) · [客体完整串口](serial/release-off.log.gz) · [校验输出](disabled.txt) · [原件摘要](disabled-raw.sha256) · [校验程序](../../../../tests/proj63/latency16/disabled.py)

使用完整工作区时，在仓库根目录执行 `python3 -B tests/proj63/latency16/disabled.py` 复核归档镜像和逐条记录。重新构建可用 `bash tests/proj63/latency16/disabled.sh release-off-repro`，输出目录名须未被使用。本组只验证五项同时关闭时的兼容性，尚未穷举所有开关组合。

## 历史功能实验的回归

[七项回放记录](legacy-replays.txt)保留了正常样本和故意提供的失败输入。普通 mutex 的 40 次冷启动、280 个场景均能从历史记录复算，跨锁回放拒绝了丢失捐赠、错误持有者、取消后保留过期捐赠等 8 类异常。

调度协同检查专门验证旧的加载失败、事件丢失、信号超时和异常退出能否被识别。[回放脚本](../../../../tests/cooperation/replay.sh)要求这些输入返回失败。因此输出中的 `serial_rejected` 和 `FAIL` 行对应被拒绝的原始负例。以下命令的所有目标均返回成功。历史数据与本次 KVM 等待时延分开统计。

~~~bash
make replay-p0 replay-rwsem-abba
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
~~~
