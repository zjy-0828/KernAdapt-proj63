# #12　同靴核验工具

Codex 辅助制作，供本地 WSL 受控调度。仅在隔离的 KVM 客体使用。现有 42 靴保留原件及原判定。本目录的静态检查不能替代新镜像构建和冷启动实测。

## 主控入口

沿用现有 host-heavy.lock 独占租约和文件描述符 9。以下命令在 ~/ka-stage3-1220 执行。构建批次名必须未使用。构建前其他重任务应已退出。

```bash
F=$HOME/ka-stage3-1220/team1/full
bash "$F/build.sh" pair01
D="$F/pair01"
python3 -IB "$D/src/drive.py" --run --pairs 1 > "$D/pilot.json"
python3 -IB "$D/src/drive.py" --run > "$D/full.json"
python3 -IB "$D/src/drive.py" --replay > "$D/replay.json"
cmp "$D/full.json" "$D/replay.json"
```

- --pairs 1 先跑 reader、spin 各一靴，然后 --run 将其重新校验并补够各 20 靴。单双轮首臂互换，四 vCPU，同一份 initramfs、UDF 只读 raw 盘及每臂各一个固定 bzImage。时间戳使用客体 ktime_get_ns 和宿主 CLOCK_MONOTONIC，另列宿主实时时钟或 QMP 时间倒序。
- 已完成的编号只复核，不覆盖。默认在首个失败处停止。--run --retry 会保留失败目录，另编号重试并永久列出本批次失败历史。中断后未尝试的编号用 --run 即可续跑。--replay 不写文件、不启动客体。请求尚未完成返回 1，完成但存在先前失败或构建告警返回 2，完整无告警才可能得到 strict_20_each=true。若需查看部分批次，--replay --pairs 1 可仅复核第一对。
- build.rc、每臂构建日志、build-warnings.json、seal.json、每靴 warnings.json、verified.json 或 rejection.json 以及每次运行的 review-*.json 分开留存。配置或源码发生变化时应产生新批次。下游判定读取 batch/src 中的副本。static01、static02 仅为生成器调试样例，勿从中启动。

## 镜像变化及原因

构建器复制 candidate 到批次私有 lab，按原 stage.sh 的两组开关 11111 与 11100、调试标志 11 构建。附加补丁包含原 udf-diag.patch、独立 ops.h 及 udf-ops.c 的观测增量。每臂构建后校验临时探针已逆向移除并核对功能文件和 Makefile。附加代码未进入原仓，不能据此认定正式接口已合入。

| 配置 | 原因 |
|---|---|
| NET=y，NETDEVICES=n | Linux 6.18 drivers/acpi/event.c 第 52、162–178 行在 NET 关闭时走 -ENODEV 并 pr_warn。开启内核 genetlink 依赖，仍用 -nodefaults -nic none，未配置网络设备或连接外网 |
| X86_AMD_PSTATE=n | 原客体没有相应 CPPC 能力和 _CPC 表。drivers/cpufreq/amd-pstate.c 第 1759–1780 行在检查模式参数前已执行两次 pr_warn_once。只在这两个功能镜像中不装入该驱动，不涉及宿主调频设置 |
| VIRTIO_CONSOLE=y | drivers/char/Kconfig 第 96–108 行提供独立数据端口，使用 virtserialport 把 /dev/kmsg 原始字节送至宿主 kmsg.raw。drivers/char/virtio_console.c 第 1371 行按 virtio 设备编号生成节点，允许块盘和串口两种顺序 |

构建时会保存 reader.config.diff、spin.config.diff 与 arms.config.diff。seal.json 记录每项的前后值，包括 olddefconfig 引入的依赖变化。核对每臂内嵌配置、System.map 指定符号、原有锁选项、调试开关和读写锁实现。两臂配置只允许 PROJ63_RWLOCK_PI 和 PROJ63_RWLOCK_READER_PI 不同。保留 DEBUG_ATOMIC_SLEEP、DEBUG_RT_MUTEXES、DEBUG_SPINLOCK、DEBUG_MUTEXES、DEBUG_WW_MUTEX_SLOWPATH、DEBUG_RWSEMS、DEBUG_LOCK_ALLOC、PROVE_LOCKING、PROVE_RAW_LOCK_NESTING、LOCKDEP、DEBUG_PREEMPT、PROVE_RCU 等诊断。

## 每靴判定

1. 既有 attach(A) 内的 ctl(80) 产生首条 KA12_STAT。随后同一根目录描述符执行 ctl(90) 和 ctl(80)，第二次状态采集单独标为 KA_OPS_STAT。实际 UDF 流程保留原来的 10 条 KA12_STAT 和原 udf-check.py 全部断言。额外检查两种记录的对象地址及计数不变、debug_locks 仍启用。
2. 两个独立内核任务在同一挂载实例上，分别测试低优先级读持有者和写持有者。KA_OPS 中 tries 的五项依次为竞争读 try、竞争写 try、取消后持有者尚未放行时写 try、放行后读 try、放行后写 try。读持有者场景首项为 -1，表示没有在该处要求第二个读者失败。其他项应为 0、0、1、1。kill_ok 是随后无竞争的 killable 获取返回值。rc=-4 为持有者仍未释放时收到 SIGKILL 的取消结果。
3. reader 的取消边核对第一读槽或写门地址、owner、top、真实等待者、阻塞解除和持有者 89 → 19 → 89。spin 观察无 PI 边的睡眠重试及 89 → 89 → 89。高优先级等待者应恢复到 19。读 try 成功保留匿名语义。取消与成功为已挂载对象上的附加接口夹具，不代表 VFS 重挂载本身可取消。未覆盖信号和成功同时发生的竞态。
4. 原真实 UDF 四场景、两次挂载、拒绝非法参数、权限元组和后台并发查找继续执行。双重挂载写者等待目标为 s_umount。直接写等写仍有一名诊断写者。记录实际 A、B 计数。
5. 每靴核对 QMP 身份与请求顺序、KVM、唯一只读块盘、CPU 线程、前后绑核、运行计数、退出和文件摘要。串口与独立 kmsg 中的全部 UDF 和接口测量记录逐行匹配。kmsg.raw 从最早序号 0 读到终止前 EAGAIN，保留每条消息的原始级别、字节和序号。核验长度、连续性、Linux 启动记录和最终 PASS。WARN 及以上全部内核记录单列，不按子系统豁免。通过 /dev/kmsg 写入的 PID 1 业务记录按 LOG_USER 识别，保留原件。日志缺失或不完整拒绝验收。故障导致 PID 1 无法执行终止采集时，仍保留原始串口、QMP 和已传出的日志内容。

## 静态检查

```bash
cd ~/ka-stage3-1220/team1/full
python3 -IB static_check.py | cmp - static-check.json
```

仅在本目录临时副本验证补丁正反、行号零偏移、两组额外事件格式、16 类逐项变异拒绝、日志严重度与断序拒绝。不会调用 make、gcc 或 QEMU。历史串口仅作为内存中合成输入的结构模板，合成输出不写入任何实测批次。
