# 双槽读者版本 R 的功能与证据边界

[写者预约 Q](final.md) 在 R 上改变写者预约条件。下列记录定位 R 的基线行为，性能比较使用各自批次的同期对照。

## 构建与配置

`3bb97c3` 的 32 个补丁包含读者在 guard 内重读准入、可杀等待的信号处理、UDF 凭据锁的线程态适配。联合测试核摘要为 `ba03e6538728c5a80654ca23eacb9ee9d70f74b961cce5860993e1001029557c`。对照[源码顺序](../../../kernel/patches/stage3/README.md)、[配置矩阵](../../../evidence/proj63/2026-12-20-stage3/matrix-48.json)和[联合检查](../../../evidence/proj63/2026-12-20-stage3/joint-check.json)。

`W=1` 编译保留 8 条警告。`virtio_ring.c` 和 `tick-oneshot.c` 的 7 条来自文档参数，另一条来自 `synaptics_init_ps2` 的空指针格式检查，均位于未修改路径。完整的配置、告警与启动归属于各自的镜像。

## 能核对哪些结果

| 对象 | 技术结论与范围 | 记录 |
| --- | --- | --- |
| 读者登记与取消 | 受控晚发布从 4,000 降到 0。4,000 轮获捐，6,000 轮匿名读者仍挡写。匿名持有不保证任务级 PI。 | [登记模型](model.md) · [锁序与恢复](validation.md) |
| UDF 凭据锁 | 仅迁移已审计的可睡眠实例，显式类型默认关闭。IRQ、BH 与上下文未知路径沿用原生语义。 | [调用点](callsites.md) · [诊断判据](udf.md) |
| 写者进展 | R 的短窗仍出现零服务和截止未决。不同协议、期限及写者身份分别统计。 | [压力协议](pressure.md) · [原始窗口](pressure-results.md) · [独立复算](../../../evidence/proj63/2026-12-20-stage3/pressure-independent.json) |
| 构建与复验 | 核对补丁顺序、配置、镜像身份、关宏行为和原批启动记录。仅覆盖所列环境。 | [输入与摘要](../../../evidence/proj63/2026-12-20-stage3/README.md) · [复验步骤](../../../tests/proj63/stage3/README.md) |

## UDF 同次启动核验

pair02 保持 UDF 显式类型不变，仅切换线程态写者和读者 PI。关闭时底层为原生自旋 `rwlock_t`，开启时为双槽。两组各 20 次冷启动，逐次核对 QMP、绑核、只读块盘、对象地址、串口及独立内核消息。13,356 条消息序号连续，其中 12,476 条来自内核，880 条来自 PID 1。该批构建、串口及完整内核记录未见告警，其他批次的警告独立保留。

[同次启动记录](../../../evidence/proj63/2026-12-20-stage3/udf-full.json) · [交叉核验](../../../evidence/proj63/2026-12-20-stage3/udf-independent.json) · [输入清单](../../../evidence/proj63/2026-12-20-stage3/udf-seal.json)

真实重挂载由 `s_umount` 串行化。写等写及 try、可杀等待的结果只描述同对象诊断接口，不能外推到所有文件系统调用。R 与 Q 的 UDF 记录分开计算。
