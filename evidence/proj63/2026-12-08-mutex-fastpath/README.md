# 普通 mutex 慢路观测实测（2026-12-08）

平台为 x86_64 Linux 6.18、QEMU 6.2 TCG、4 vCPU、HPET；WSL 宿主 CPU 8–15。原生矩阵使用已归档 ready-control 镜像，PI 镜像增加 typed 慢路和私有锁微基准。锁入口 fentry/fexit 的目标、签名、链接 ID 和运行时验证记录见原始串口与 build。PI 快路的反汇编保留 cmpxchg 成功直接返回，失败才跳入 proj63_mutex_lock_slowpath。原生目标为 __mutex_lock_slowpath。公共解锁及 interruptible 观测仍启用。

| 对照 | 无争用 lock/unlock，ns/对 | FIFO 反转等待，ms |
|---|---:|---:|
| 同 ELF、PI 观测关（LockCoop 在线） | 69.59 | 1.606 |
| 同 ELF、D 公共入口/返回 | 8833.54 | 1.890 |
| 同 ELF、仅改为慢路入口/返回 | 1918.83 | 2.549 |
| 冻结 D 可执行文件 a1dd7eef | 8863.75 | 2.049 |
| 综合 E 可执行文件 64bf1dda | 1353.70 | 2.069 |

前 3 行取 6 次反序冷启。后两行取独立 D/E/E/D 4 次冷启，每个 guest 用 SHA256 核实可执行文件，综合 E 同时开启慢路、PI urgent gate 和 idle-prev 选项。每臂两个独立冷启，每个冷启中取五组每组 10000 次无争用操作的中位数、8 个反转等待时间的中位数，再取冷启中位数。上述结果支持降低本机无争用观测成本。仅慢路消融的反转时间增加 34.9%，冻结 D 对综合 E 增加 1.0%，样本量不足以推断尾延迟或一般性能。所有性能试验均使用同一个 PI 镜像；原生侧用于阶段 1 功能与负例验证。

慢路单项沿用带 ready-control 的阶段 1 审核，12 次冷启，32 个带跟踪 FIFO 等待，1008 个经源等待者核实的同锁 slice 增量。综合 E 另做 PI/native 双侧严格 trace，分别 8/0 次真实 FIFO 捐赠、254/262 个同锁写入，两侧均通过 7 个既有场景及一次取消后重试，trace 零丢失、零 map 写入失败。两次综合 trace 与两次综合性能运行均记录 urgent denied=0。本组没有测得 gate 拒绝写入或抢占的次数减少。功能 trace 与性能运行分开。

首次采用未带 ready-control 的 native 镜像，8 次 FIFO 后写入 ready 被夹具拒绝，PID1 退出导致 guest panic；原始失败和输入身份保留在 build。换回同一历史阶段冻结的 gated-build native 镜像通过。独立 native 正例也保留。

从 raw-boots.tar.gz 解包后，route-stage1/audit.py 可重放 strict；mutex-fastpath/analyze-perf.py 分析 perf；对 exact 加 --frozen-d 和 --combined-e 两个完整 ELF 哈希。combined-strict.json 是对 all-pi 和 all-native 的 route-stage1/audit.inspect 结果与 urgent 计数。build 包含新 PI 内核、单项 ELF、链接后的 BPF 对象、原始 init 输入、配置、反汇编和 SHA256。原始内核配置与测试产物可据此查验。
