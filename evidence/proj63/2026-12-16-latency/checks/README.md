# 纯锁构建与独立诊断客体

[完整配置](selected-core.config) · [24 片补丁和输出源码摘要](selected-core.json) · [锁归档成员](selected-core-members.txt) · [构建产物摘要](selected-core.sha256) · [诊断原件摘要](selected-raw.sha256)

纯锁镜像的 SHA-256 为 8d2fc77b958a7f508af5d1834df6c72a505b6881a420bca337b07136c3c20f67。x86-64、GCC 11.4、CONFIG_PREEMPT、SMP、HZ=1000，配置最多 8 CPU，启动 6 个 vCPU。与普通 F 计时镜像的配置文件和 candidate.json 完全相同。kernel/locking 的对象清单逐项核对，纯锁镜像少一个 p63bench.o。仅在带夹具的客体中执行测量，纯锁构建用于核对可独立编译和链接。

## F 的实测回归

[主诊断摘录](selected-diag.txt) · [三优先级摘录](selected-diag-tiers.txt) · [完整串口](../../../../results/dec16/raw/selected-diag/serial.log) · [三优先级原件](../../../../results/dec16/raw/selected-diag-tiers/serial.log)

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
