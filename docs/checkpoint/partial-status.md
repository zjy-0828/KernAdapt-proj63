# Partial 与 peer-turn 实验备份

本页对应 WSL Ubuntu-22.04 本地 x86-64 KVM 客体。部分接管的两组反序冷启动已经自然结束。当前没有待继续的实验进程。已留存六份 UART，并从压缩包恢复后重新核对调度模式、六次启动状态、每次实际锁捐赠、恢复和文件摘要。冻结 K 未变更，原五臂研究数据保持原样。下列源码与实验均位于独立工作区。本页是指定主仓库唯一新增文件，未提交。

## 工作区与完整提交

工作区均在 `/home/zhoujingyi/` 下。记录本页时主仓库 `KernAdapt-proj63-k` 为分支 `proj63-sqlite-background-affinity`，HEAD 为 `b43fa0a83b8ec0fe766861988924c461d542f424`。

| 工作区 | 分支 | 完整 HEAD | 用途 |
|---|---|---|---|
| KernAdapt-proj63-worker-only | proj63-worker-only-partial | `0faf16bb18c3e77b528c50de7b49a06b486c9a2c` | 本轮仅 W 进入 EXT 的冷启动、fixture 生成器和类见证 |
| KernAdapt-proj63-peer-turn | proj63-peer-turn | `8b9db0ee91d849c239d0352da93609b7c69beebb` | 冻结五臂、短长窗、所有正式与时钟复测证据 |
| KernAdapt-proj63-turn-trace | proj63-turn-trace | `951679b1ed0d4c40c26a2e61061e5450179ead10` | 按请求关联 DSQ 替换、CPU2 实际切换及计数采样边界 |
| KernAdapt-proj63-partial | proj63-service-domain | `a877717ce398d9ef50810cb7ea2b3b4f1d9fb60c` | 较早的 W、BG0、BG1 全部显式 EXT，覆盖不同的类组合 |
| KernAdapt-proj63-account-factorial | proj63-account-factorial | `8412ba10360ac662ed871f39562d731ab73e5857` | 校正 worker/peer 两项 2×2 和整靴饥饿原始证据 |
| KernAdapt-proj63-starvation | proj63-starvation | `18745581667975032aea5c85c9ef94c8f4de18ef` | 整窗饥饿的独立 DSQ、亲和性、调度和份额复核 |

peer-turn 机制提交 `79762e556ab0f6fd4298a8978f3883d70e1a64ca`，长窗和份额校验提交 `a285165eee1826a92e404af311642a3df1e25a55`，原始正式数据提交 `562be869cb98f0a0941eb9e2fd9157c0a37af773`。

## 仅服务线程入 EXT

源码入口为 `KernAdapt-proj63-worker-only/tests/proj63/pi-completion/worker-only-partial/{build-fixture.py,init,run.sh}`。通用冷启动器仅新增可选 `--init-file`；该分支沿用冻结 K 的 ELF 和既有 `--switch-partial`。本地 Linux 源树 `/home/zhoujingyi/wsl-sched-ext-6.18.58.1/source` 中，`kernel/sched/debug.c` 将 `ext.enabled` 映射到 `task_on_scx()`，`kernel/sched/ext.h` 在 scx 在线时直接比较 `p->sched_class` 和 `ext_sched_class`。实际 EXT 成员由该字段核对；FAIR/RT 结合实际 policy、有效 prio 和 `kernel/sched/core.c::__setscheduler_class()` 确认。链接类顺序在 `include/asm-generic/vmlinux.lds.h::SCHED_DATA`，RT 高于 FAIR，FAIR 高于 EXT。

三臂按 `09q`、`q90` 两组执行。0 为原生 PI，9 为 partial 关闭 helper，q 为相同 partial ELF 开启真实 helper。中低线程 L 在 CPU1 始终保持用户 policy 0，基础有效 prio120，真实捐赠时 prio19/RT，随后恢复。H 正例为 FIFO prio19/RT，CPU0。partial 两臂仅 W 为 policy7、ext.enabled=1、有效 prio120、CPU2；BG0/BG1 都是 policy0、ext.enabled=0、prio120、CPU2。每靴有八个普通优先级负例。原生两靴均正常完成 128 个真实预读正例。partial 四靴在第一个正例就触发预设竞争超时，此后只为验证恢复而暂停两个 FAIR 背景。以下等待起点为服务唤醒，恢复耗时从提出暂停竞争者到收到实际 W 完成。

| 靴 | 窗口截止等待 | W 状态 / CPU / 已进入服务 | helper 实写 | 两背景工作批次 | 解除竞争后完成 |
|---|---:|---|---:|---|---:|
| 01-2-9 关闭 | 50.119272 ms | R / 0 ns / 否 | 0 | 22016 / 21999 | 101.809 µs |
| 01-3-q 开启 | 50.183472 ms | R / 0 ns / 否 | 1 | 13096 / 11933 | 172.183 µs |
| 02-1-q 开启 | 50.114453 ms | R / 0 ns / 否 | 1 | 23016 / 22855 | 119.848 µs |
| 02-2-9 关闭 | 50.290920 ms | R / 0 ns / 否 | 0 | 1970 / 2130 | 455.090 µs |

四个失效窗口中 W 全程固定在 CPU2，超时时仍然可运行却没有获得 CPU。解除竞争后 W 保持 EXT 并完成原请求，文件摘要和 PI 恢复均通过。关闭组的 02-2-9 采用 HPET，其余五靴采用 TSC。此处只报告类间竞争证伪；不把抢救后的延迟纳入 P99，也不把 50 ms 当作永久无界饥饿的证明。现有配置已证实不满足该负载的服务要求，本轮到此停止。

## Peer-turn 与此前失败证据

- 正式研究原目录为 `/home/zhoujingyi/proj63-vm-stage1/peer-turn-dec9`。版本库证据在 `KernAdapt-proj63-peer-turn/evidence/proj63/2026-12-10-peer-turn`。60 靴原始数据、40 靴整组时钟复测、1 靴机制和 2 靴异权重对照，共 103 靴。五臂为原生 e、冻结 K k、新 ELF 关闭 a、双记账前身 b、有界普通线程轮换 c。
- 完整 TSC 六组中，128 请求 c 相对 b 的零进展间隔为 1 对 169，最长 1 对 127。1024 请求为 3 对 1078，最长 1 对 101。长窗 c 相对冻结 K 的 P99 比为 0.95899，仅 3/6 组改善至少 5%，进程 CPU 比为 0.65440。c 两后台绝对中位速率为 344840/309775 批每秒，b 为 280698/297770，冻结 K 为 351608/352459。c 相对冻结 K 的逐线程配对速率比为 0.93047/0.91526。c 长窗 BG0 CPU 份额为 49.69%–56.40%，与均分的绝对偏差中位为 1.414 个百分点，b 为 0.082，冻结 K 为 0.241。维持原公平性和联合门槛，c 未晋级。
- 跟踪原目录为 `/home/zhoujingyi/proj63-vm-stage1/turn-trace-dec9`。四个校验压缩包的冷启动共 4092 个相邻间隔，五个出现零增量，其中四个确定无 CPU2 驻留，一个确定有驻留而算术批次尚未增长。原始无插桩 seq69 本身无内核轨迹。两个另外合格的原文跟踪靴、两个 RCU 失败和四个缺少 base64 的传输失败均已留档。
- 旧的 `partial-domain-1209` 测试把同核 W/BG0/BG1 一起切入 EXT。结果不能代替本轮仅 W 入 EXT。旧分支、五臂研究与本轮实验的基线没有相互替换。

## 无需开机的备份恢复与验证

本次新增实验的恢复包位于：

`/home/zhoujingyi/proj63-vm-stage1/worker-only-partial-dec9/worker-only-checkpoint.tar.gz`

SHA-256 为 `a460465c80f479acbc486aba4e30bc1d8a0f89884f4edab247a1fdb0d41db222`。包内有 6 份原始 UART、冷启动 JSON/命令、fixture 源与 ELF、原始 safe.c 与匹配头文件、冻结 K ELF、复核程序与结果表、独立分支相对 peer-turn HEAD 的增量 Git bundle。增量 bundle SHA-256 为 `384889fe920241d30a71ef20143e9b646c1ed4e7130dcafccd9fb8aee4dcccec`；所需父提交为 `8b9db0ee91d849c239d0352da93609b7c69beebb`。fixture ELF SHA-256 为 `4321bb1ab17828b3604115803ba4f80d9ccaea2293f93430afb575bd78c4df03`，生成 C 源为 `4bda884a44f8e4d2bbf499448523e3bce3aeb8b7c72335aa1a3a341968dc20ba`。客体内核 SHA-256 为 `7a1a5b6f0a04a92604d63508e5c8fb8a72532584c9dd00d9e651a969c351837c`，冻结 K ELF 为 `059837c28385fc4d01368c0f1aaae61afa6a1fdc805ce262f2bba0baaba90a3d`。本轮在告知优先备份前已提交独立源码；结果备份位于上述实验目录，之后没有新提交。

在 Ubuntu-22.04 运行：

~~~bash
archive=/home/zhoujingyi/proj63-vm-stage1/worker-only-partial-dec9/worker-only-checkpoint.tar.gz
echo "a460465c80f479acbc486aba4e30bc1d8a0f89884f4edab247a1fdb0d41db222  $archive" | sha256sum -c -
w=$(mktemp -d)
tar xzf "$archive" -C "$w"
python3 "$w/checkpoint/verify.py" "$w" | diff - "$w/checkpoint/results.csv"
git -C /home/zhoujingyi/KernAdapt-proj63-peer-turn bundle verify "$w/checkpoint/worker-only.bundle"
~~~

如独立源码目录遗失，可从现存 peer-turn 仓库及上述解出的 bundle 恢复到新目录，无需启动客体：

~~~bash
r=$(mktemp -d)
git clone --local /home/zhoujingyi/KernAdapt-proj63-peer-turn "$r/recovered"
git -C "$r/recovered" fetch "$w/checkpoint/worker-only.bundle" refs/heads/proj63-worker-only-partial
git -C "$r/recovered" switch --detach FETCH_HEAD
git -C "$r/recovered" rev-parse HEAD
~~~

旧研究可直接执行对应证据目录下的 README 复算。以下命令仅验证归档，无需启动实验：

~~~bash
(cd /home/zhoujingyi/KernAdapt-proj63-peer-turn/evidence/proj63/2026-12-10-peer-turn && sha256sum -c SHA256SUMS)
(cd /home/zhoujingyi/KernAdapt-proj63-turn-trace/evidence/proj63/2026-12-10-turn-trace && sha256sum -c SHA256SUMS)
~~~

## 仅供后续获准重测时使用的命令

没有未完成的 QEMU 作业。以下是新建目录后做全新复现的准确命令，此次备份未执行这些新运行。须在本机 Ubuntu-22.04 具有 `/dev/kvm` 访问权限的普通用户进程运行；例如从 PowerShell 使用 `wsl -d Ubuntu-22.04 -u root runuser -u zhoujingyi -g kvm -- bash` 启动具有 kvm 组的普通用户 shell。所有启动器已使用 `/tmp/proj63-dec9-perf.lock` 串行化。

~~~bash
root=$(mktemp -d)
bash /home/zhoujingyi/KernAdapt-proj63-worker-only/tests/proj63/pi-completion/worker-only-partial/run.sh "$root/worker-only"
python3 /home/zhoujingyi/proj63-vm-stage1/worker-only-partial-dec9/checkpoint/verify.py "$root/worker-only"
~~~

重测整个旧五臂短长窗研究将执行大量冷启动，仅在后续明确需要时使用：

~~~bash
root=$(mktemp -d)
bash /home/zhoujingyi/KernAdapt-proj63-peer-turn/evidence/proj63/2026-12-10-peer-turn/run.sh "$root/peer-turn"
python3 /home/zhoujingyi/KernAdapt-proj63-peer-turn/evidence/proj63/2026-12-10-peer-turn/replay.py "$root/peer-turn" "$root/replayed"
~~~
