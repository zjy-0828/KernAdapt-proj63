# #19 重试与 PID 1 输出变更的独立复核

第二版只新增文件。旧 [check.py](check.py)、首靴记录与 SHA256SUMS 保持原样。本次没有触发构建、启动或压测。所有核验均离线完成，Codex 辅助编写。

## 已完成范围

[前六靴回执](prefix6.json) 记录了 7 次尝试中的 6 次有效启动。两臂各 1 次 pair、1 次 old、1 次 compat，合计 1 对普通 mutex 的 14 个场景、12 个 rwsem 场景、6 个旧线程态争用、12 项原生契约、2 次兼容。22 个内存负例全部按预期被拒绝。7 次尝试的宿主单调时间满足同一启动、起止递增和区间不重叠。四个内核均为 NR_CPUS=8，SCHED_CLASS_EXT 未编译。原协议差异仍见 [首版说明](README.md)。

第 7 次尝试位于 `legacy01/boots/v5-01-A`。原串口 SHA-256 为 `5fde2ee27913ce27a65a1f54548b4b2605a0d7e308b2e192a104ac3c0f85caeb`。P63RUN_TRIGGER_BEGIN 被内核打印拆开，实际观察到 P63RU、P63TR_START 和 N_TRIGGER_BEGIN。即使 QEMU 状态成功，仍以 `row order P63RUN_TRIGGER_BEGIN` 拒收。检查器固定原串口和八个原始文件的合并摘要，不拼接输出。该次计入尝试和时间轴，不计入有效分母。未读后续实测记录。

## 指定重试映射

| 类别 | 有效记录路径 | 使用的 initrd |
|---|---|---|
| pair 与 compat | boots 原名 | 上级 busy.cpio，共 46 靴 |
| old 第 1 轮 | boots 原名 | 原 off/old.cpio 和 on/old.cpio 各 1 靴 |
| old 第 2–10 轮 | boots 原名 | framed/old.cpio，共 18 靴 |
| V5 第 1 轮 A | retries/v5-01-A | framed/v5.cpio，1 靴 |
| V5 其他项 | boots 原名 | framed/v5.cpio，5 靴 |

[check2.py](check2.py) 在内存核对 newc 归档、清单和 SHA。两份新版 init 在 P63_GUEST 与两条 P63RUN_TRIGGER 标志的 echo 末尾各增加到 /dev/kmsg 的重定向。运行入口、参数与 KA_GUEST_DONE 保持不变。清单新增字符设备 dev/kmsg，权限 0600，主次设备号 1、11。newc 各成员修改时间归零，BusyBox 内容、原成员相对次序、权限和设备号保持一致。rt.cpio 单独核对摘要，没有进入任何一靴的有效输入。

## 离线命令

```bash
cd ~/ka-stage3-1220
set -eo pipefail
(cd team6/legacy && sha256sum -c SHA256SUMS && sha256sum -c SHA256SUMS2)
python3 -IB team6/legacy/selftest2.py
python3 -IB team6/legacy/check2.py legacy01 --prefix 6 | cmp - team6/legacy/prefix6.json
```

六项自测包含原见证检查函数的语法树一致性、计划及路径、原始交错串口不可替换和改标识后仍拒收。完整实测归档后执行 `python3 -IB team6/legacy/check2.py legacy01`。默认严格检查 73 次尝试和 72 个有效启动，核对磁盘分母、双向轮次、25 个内存负例和同一宿主的单调时钟次序。只在完整模式下接收整批结论。可选参数 `--primary` 后接主控提供的同一长度有效记录 JSON 数组，逐项对照名称、内核、initrd、串口和分母。
