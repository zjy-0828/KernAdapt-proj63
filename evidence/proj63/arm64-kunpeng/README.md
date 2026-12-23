# 鲲鹏 ARM64 上的锁优先级传递与恢复

[补充片章节与实录说明](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/research/ka-cooperation-1218/docs/演示/README.md#鲲鹏-arm64-补充片) · [独立复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip) · [录制批次的原始串口](recording/1-chaincheck.serial) · [判定程序](formal/judge.py)

在华为云鲲鹏 ARM64 ECS 上用原生 GCC 编译带 KernAdapt-PI 锁层补丁的 Linux 6.18.0，再用 QEMU TCG 启动 ARM64 客体。正式实验、同镜像复跑和视频现场运行分别通过 **6/6**。每批三轮，每轮单独启动一次锁回归和一次双互斥锁等待链测试。

## 对照两种撤销结果

线程 X 持有 B，等待另一线程释放 A。两个等待者先后请求 B，优先级经 X 传至 A 的持有者。内核优先级数值越小，优先级越高。X 的原值为 79，两个等待者的值分别为 44、19。

[测试代码](sources/chain_check.c#L153-L164)在 X 获得并释放 A 后、释放 B 前读取 `current->prio`。两种情况都在这一位置比较 `x_after_a`。

| 视频位置 | B 上的等待者 | 两人都已等待后，A 的持有者与 X 的数值变化 | X 释放 A 后 | B 的交接 |
| --- | --- | --- | --- | --- |
| 06:24 | 19 退出，44 仍等待 | 19 → 44 | **44** | 剩余等待者取得 B，`second_order=2` |
| 07:18 | 19 和 44 依次退出 | 19 → 44 → 79 | **79** | 第二名等待者已撤销，`second_order=0` |

[两条路径](sources/chain_check.c#L359-L387)均验证优先级恢复、队列清理和锁复用。可在[第一轮串口](recording/1-chaincheck.serial)查找 `P63CHAIN edge` 和 `P63CHAIN case`。同一用例中的两条 `phase=4` 分别记录最高优先级等待者退出前后的状态。

[锁回归串口](recording/1-check.serial)中，普通 mutex 和 rwsem 写锁均记录 **120 → 59 → 24 → 59 → 120**。显式线程态 rwlock 的两名登记读者依次继承写者的优先级，最终恢复至 79 和 74。[回归程序](sources/regress.c)还检查读写信号量降级、读写各 256 次，以及原生读写锁的抢占和中断状态。

## 离线复核

在本目录执行以下命令。只需 Python 3.9 或更高版本的标准库，Windows 可将 `python3` 换为 `py -3`。复核不联网，不编译内核，也不启动客体。

```bash
python3 -IB verify.py --all
```

[复核脚本](verify.py)核对文件摘要、构建输入摘录、配置、启动参数和优先级轨迹，再用原判定程序读取临时目录中的串口记录和退出码。各批生成的 `summary.csv` 应与对应归档逐字节一致。

- **09:00 反例**　程序在录制批次第一轮日志的临时副本中将 `x_after_a=44` 改为 `79`，保留原有 `P63CHAIN PASS`。预期仅该条出现 `1 chaincheck FAIL handoff`，其余五条通过。正确拒绝副本后整个复核命令返回 0。
- **09:55 本地复核**　按视频运行 `python3 -B verify.py`，只重放正式和复跑两批。加上 `--all` 可同时复核视频现场批次及反例。

## 三批记录

| 批次 | 运行目录 | 锁回归 | 等待链 | 结果 |
| --- | --- | --- | --- | --- |
| 正式实验 | `run-20261223T144056Z-QAeT` | [3/3](formal/1-check.serial) | [3/3](formal/1-chaincheck.serial) | [汇总](formal/summary.csv) |
| 同镜像复跑 | `demo-DxpQKHYL` | [3/3](repeat/1-check.serial) | [3/3](repeat/1-chaincheck.serial) | [汇总](repeat/summary.csv) |
| 视频现场 | `demo-GrIk6hRk` | [3/3](recording/1-check.serial) | [3/3](recording/1-chaincheck.serial) | [汇总](recording/summary.csv) · [现场日志](recording/supplement-fnvfl3q3.log) |

表中 3/3 链接打开第一轮的原文。同目录另有第二、三轮的命令、退出码和串口记录。录制准备中有一次交互输入冲突，客体未输出串口记录。分离翻页与客体的标准输入后重新启动，表中仅统计上列三个完整批次。

## 构建与适用范围

- **构建**　2026 年 12 月 23 日，依据 [`5e7b99a`](https://github.com/zjy-0828/proj63-KernAdapt-PI/commit/5e7b99aff9d6452a8c878401e405901a4088c271) 的[输入清单](formal/inputs.sha256)构建。宿主为 Ubuntu 22.04.5、8 vCPU、Linux 5.15.0-173-generic、GCC 11.4。[构建脚本](sources/build.sh)固定编译时间，串口中的编译时间与实验日期含义不同。[系统记录](formal/host.txt) · [构建日志](formal/build.log) · [产物架构](formal/arch.txt)
- **客体**　QEMU 6.2 通过 TCG 模拟六核 Cortex-A72 和 512 MiB 内存。三批的[内核配置](formal/.config)、[镜像清单](formal/image.sha256)与[锁源码摘要](formal/lock-files.sha256)一致。[启动命令](recording/1-check.command) · [正式批次清单](formal/SHA256SUMS) · [现场文件清单](recording/SHA256SUMS)
- **范围**　这里验证三类锁和双 mutex 撤销。写者预约 Q、LockCoop 调度协同及 x86-64 时延数据各有独立实验。本次未测 ARM64 裸机性能或 KVM 加速。
- **文件**　`demo.sh` 与 `sources/` 下的脚本对应原云端实验目录，命令中的绝对路径为历史记录。离线包只读归档，未附完整内核源码或启动镜像。两个内核测试文件保留 GPL-2.0-only 标识，其他文件依各自许可及[项目许可](sources/LICENSE)使用。
