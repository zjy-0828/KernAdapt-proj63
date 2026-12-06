# 普通 mutex 双锁传递与逐级恢复

在非 PREEMPT_RT 的 Linux v6.18 客体上，普通 `mutex_lock()` 的实验 PI 开关打开后，H 等 A、L1 持 A 等 B 时，L1 和 B 的持有者 L2 都达到 H 的有效优先级。L2 交出 B 后先恢复，L1 在交出 A 时恢复。H 中途取消等待时，L1 对 L2 的原有捐赠得以保留。关闭 PI 的客体经历相同的持锁、阻塞、交接和取消过程，两个持有者均保持自己的基础优先级。

## 实验与结果

A、B 是不同地址、独立声明的两个普通 `struct mutex`。控制线程固定 CPU0，三个测量线程固定 CPU1，进入实验前分别设置一次 SCHED_FIFO。内核基础优先级为 H=19、L1=79、L2=89，数值越小优先级越高。日志同时读取线程实际的 `normal_prio` 和 `prio`。下表每个单元格按 **L1 / L2** 列出有效优先级。

| 真实检查点 | PI 关 | PI 开 |
| --- | --- | --- |
| L1 已持有 A，在 L2 的 B 上睡眠，H 尚未启动 | 79 / 89 | 79 / 79 |
| H 也在 A 上睡眠，L1 仍在 B 上睡眠 | 79 / 89 | 19 / 19 |
| 正常交接中，L2 的解锁已返回，L1 已取得 B 且仍持 A，H 再次确认睡在 A 上 | 79 / 89 | 19 / 89 |
| L1 的 A 解锁已返回，且这一轮观测到 H 成功取得 A | 79 / 89 | 79 / 89 |
| 另一次实验中，H 在交接前收到 SIGUSR1 并以 -EINTR 退出，L1 仍在 B 上等待 | 79 / 89 | 79 / 79 |
| 取消实验继续交接 B，L2 解锁返回，L1 持有 A 和 B | 79 / 89 | 79 / 89 |

20 对冷启动交替使用 OFF→ON、ON→OFF 各 10 对。正式批次的 40/40 个客体及 280/280 次场景通过，其中两种双锁场景为 80/80 次，其余五种既有场景为 200/200 次。单独的一对预跑通过 2/2 个客体和 14/14 次场景。每种场景的有效数、失败数和逐轮检查点均保留。两锁夹具含有意插入的控制等待，仅用于验证因果顺序及优先级状态。实体硬件上的速度收益和一般调度负载下的表现需要分别测量。

[正式逐场结果](../../evidence/proj63/2026-12-06-mutex-chain/summary.csv) · [逐轮优先级](../../evidence/proj63/2026-12-06-mutex-chain/samples.csv) · [首轮关](../../evidence/proj63/2026-12-06-mutex-chain/01-off.chain.log) · [首轮开](../../evidence/proj63/2026-12-06-mutex-chain/01-on.chain.log) · [所有原始串口和每次启动的命令](../../evidence/proj63/2026-12-06-mutex-chain/measurement.tar.gz)

## 如何核对一条链

以首轮 PI 开的正常交接为例，L2、L1、H 的 TID 分别是 47、48、49。锁号 3 代表 A，4 代表 B。L1 的 `attempt_B` 保存 B 的当前持有者 TID，H 的 `attempt_A` 保存 A 的当前持有者 TID。控制线程在尝试加锁后用 `wait_task_inactive()` 检查等待状态；从就绪通知到对应锁调用之间没有其他睡眠操作。H 阻塞后额外确认 L1 仍在 B 上等待。每个锁另有独立的所有者记录，通过实际取得锁与释放前的原子更新核对同一时刻的持有关系，实验最终检查两把锁均已释放。

`full_chain` 两行的 `value` 分别指向当前直接等待者 H、L1 的 TID。`post_B_release` 在 L2 解锁返回、L1 取得 B、L1 尚未允许释放 A 后采集；L2 保持存活，可再次读取其真实优先级。取消实验中的 `after_cancel` 在 H 的获取调用确实返回 -EINTR 且线程退出后采集。该时刻 L1 继续阻塞、L2 继续持 B。H 在正常流程实际获取 A，在取消流程未获取 A。加锁线程可能在原持有者的 unlock 返回前被唤醒，因此只要求 H 的获取晚于 L1 的解锁前记录，并分别验证 H 取得 A 和 L1 解锁返回后的基础优先级。

[内核夹具](../../tests/proj63/mutex-vm/proj63_fixture.c) · [双锁断言](../../tests/proj63/mutex-vm/chain_checks.py) · [启动与配置检查](../../tests/proj63/mutex-vm/run.py) · [串口分析器](../../tests/proj63/mutex-vm/analyze.py)

## 本机复跑

在 WSL 项目根目录执行。实验夹具源码标识为 `5c25e0acbf4b224e1dc7`。两组镜像来自同一份 v6.18 源码及现有普通 mutex PI 补丁，使用同一份 initramfs，内核配置集合仅 `CONFIG_PROJ63_MUTEX_PI` 一项不同。QEMU TCG 为 x86_64，2 vCPU、384 MiB。各次命令、返回状态和串口 SHA-256 随包保存。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
LAB=/home/zhoujingyi/proj63-vm-stage1/team.chain.qLqh5u
OUT=$(mktemp -d "$LAB/recheck.XXXXXX")
python3 -B tests/proj63/mutex-vm/run.py --lab "$LAB" --out "$OUT/measurement" --pairs 20 --accel tcg --team --chain
```

从现有源码缓存重新编译可使用新的实验目录。

```bash
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB=$(mktemp -d "$BASE/team.chain.XXXXXX")
mkdir "$LAB/cache"
ln -s "$BASE/cache/linux-6.18.tar.xz" "$LAB/cache/linux-6.18.tar.xz"
ln -s "$BASE/qemu" "$LAB/qemu"
for cfg in off on; do
  JOBS=12 bash tests/proj63/mutex-vm/build.sh "$LAB" "$cfg" patches/proj63/ordinary-mutex-pi.patch
done
python3 -B tests/proj63/mutex-vm/run.py --lab "$LAB" --out "$LAB/measurement" --pairs 20 --accel tcg --team --chain
```

在新目录中只重放原始日志可使用以下命令。

```bash
E=evidence/proj63/2026-12-06-mutex-chain
(cd "$E" && sha256sum -c SHA256SUMS)
AUDIT=$(mktemp -d)
tar -xzf "$E/measurement.tar.gz" -C "$AUDIT"
python3 -B tests/proj63/mutex-vm/analyze.py "$AUDIT/measurement"
cmp "$E/samples.csv" "$AUDIT/measurement/samples.csv"
cmp "$E/summary.csv" "$AUDIT/measurement/summary.csv"
```

## 回归与贡献记录

第一阶段原始数据和第二阶段原始数据分别在临时副本中重放，各通过 40/40 个客体和 200/200 次场景。三份既有表格分别逐字节相同。八个负面对照覆盖错误第二跳优先级、错误锁号、缺少恢复采样、错误等待状态、过早撤销、取消后剩余捐赠丢失、错误取消返回值和整个取消场景缺失。校验器全部检出。

[历史回归](../../evidence/proj63/2026-12-06-mutex-chain/archive-recheck.log) · [错误样本审计](../../evidence/proj63/2026-12-06-mutex-chain/negative-checks.log) · [镜像清单](../../evidence/proj63/2026-12-06-mutex-chain/run.json) · [环境与源码哈希](../../evidence/proj63/2026-12-06-mutex-chain/environment.log) · [交付哈希](../../evidence/proj63/2026-12-06-mutex-chain/SHA256SUMS)

本阶段由 Astra Ultra 编写双锁内核测试夹具与 Python 校验、执行 WSL 客体实验并整理本报告，另一 Astra 实施代码审查。参与测试的 PI 实现沿用上一阶段的普通 mutex 后端补丁，优先级沿阻塞链传播与撤销由 Linux 的 rtmutex PI 基础设施完成。本阶段新增实现位于实验夹具和校验工具。学长的历史数据归属其原有工作，正式批次单独归档。rwsem、rwlock、LockCoop 的联调及比赛指定平台的测试需要各自提供证据。
