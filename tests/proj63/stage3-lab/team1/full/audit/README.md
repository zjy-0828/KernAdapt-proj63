# #12　pair02 同靴独立复核

**显式线程态 UDF 的开关对照各 20 靴，40 靴均通过本地功能复核。** 范围限于 Linux 6.18.0 x86-64、非 RT、四 vCPU KVM 与临时诊断镜像。核对 [运行汇总](../../../logs/verify01/full.json) 与 [批次原件](../pair02) 后，独立重算得到 [结果](results.json)。Codex 辅助复核，未代替队员签认，未重启客体。

两组均开启 PROJ63_UDF_CRED_RWLOCK，将同一超级块的声明、初始化及读写成组切到显式类型。两组有效配置仅差 PROJ63_RWLOCK_PI 和 PROJ63_RWLOCK_READER_PI。spin 的普通读写与 try 通过包装器使用原生 rwlock_t，未测试未经迁移的 UDF 声明。spin 的 killable 由 write_trylock、致命信号检查和一拍休眠重试组成。reader 的 killable 走 down_write_killable。详见 [后端](../pair02/lab/linux/include/linux/proj63_thread_rwlock_reader.h) 和 [可选接口](../pair02/src/original/ops.h)。

| 场景 | 实际入口及边界 |
|---|---|
| 读等写 | 真实只读重挂载持写，冷查 f0004 等读。reader 取写门的捐赠及恢复均符合 89 → 19 → 89 |
| 写等双读 | 冷查 f0005 和 d0005 同持读，真实重挂载等写。reader 的 20 靴均先槽 0 后槽 1，未涵盖反向顺序 |
| 写等写 | 首名为真实重挂载，次名通过 ctl(50) 在原对象获取和释放写锁。两次真实重挂载单列，等待的是外层 s_umount |
| try 与取消 | [附加接口夹具](../pair02/src/udf-ops.c) 的两名内核线程在首挂同一对象上操作。读 try 成功 80、失败 40，写 try 成功 80、失败 160。80 次取消均为 -EINTR，随后 80 次无竞争 killable 获取成功。未测信号与成功同时到达，未使真实重挂载可取消 |

**最慢取消为 222.137 微秒**，见 [reader 第 1 靴](../pair02/boots/pair02-reader-01-001/serial.log)。从 send_sig 前计至控制线程收到等待者完成通知后，包含调度和通知开销，持有者此时尚未放行。reader 读持有和写持有的最大值分别为 222.137、160.916 微秒，spin 分别为 207.755、199.780 微秒。结果文件另列探针取锁前至进入临界区的时差。受控忙等、诊断放行和单机样本限制了性能外推。

- 共核对 40 个唯一启动号、QEMU PID 与 QMP 流，以及 360 条 ACT、200 条 EDGE、400 条 STAT 和 80 条 KA_OPS。原始串口和内核记录中的测量行逐一相同。13,356 条 kmsg 记录逐靴从序号 0 连续至终止采集。12,476 条内核记录仅含 5 至 7 级。另有 880 条 PID 1 的 LOG_USER 记录，优先级字段 12。未见内核警告、构建警告、时钟倒序或不完整启动。两组均保留锁调试，NET 与 VIRTIO_CONSOLE 开启，NETDEVICES、SCHED_MC_PRIO、X86_AMD_PSTATE 关闭，未接网卡。
- 后台重配置 1,280 次，19,840 次查找中 A 组 19,823 条、B 组 17 条。只有 reader 的 5 靴与 spin 的 7 靴同时看到两组权限。后台逐次判断依据 PID 1 累计值，未记录每条查找的原始时间。
- 结论绑定提交 273d6043、批次配置和 [临时补丁](../pair02/src/supplement.patch)。这组证据未覆盖原生 IRQ/BH 透明 PI、未迁移实例、无探针正式内核或其他架构。早期 42 靴及其告警、时钟异常未并入本次统计。

在原机 team1/full/audit 目录运行以下命令。复核脚本只依赖标准库，不加载原调度器或验收器。

```bash
sha256sum -c audit.sha256
set -o pipefail
python3 -IB check.py | cmp - results.json
```
