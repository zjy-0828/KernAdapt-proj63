# 显式线程态读写锁的时延与服务分布

这组测试沿用阶段三的工作量和时间窗口，比较 Linux 6.18 的三条调用路径。每位调用者从可睡眠的线程上下文进入。两种后端通用的临界区均不睡眠，不递归，不在 IRQ、BH 或抢占关闭的上下文调用该显式 API。

| 三臂 | 调用与镜像 |
| --- | --- |
| native | 直接调用原生 `rwlock_t` 的 `read_lock/write_lock`，使用宏关镜像。 |
| off | 同一镜像，使用 `proj63_thread_read_lock/proj63_thread_write_lock`，后端为原生 `rwlock_t`。 |
| on | 同一份源码，仅打开 `CONFIG_PROJ63_RWLOCK_PI`。显式 API 切至可睡眠的写者 PI 后端。 |

三臂固定普通 rwsem 写者后端开、普通 rwsem 读者登记关、普通 mutex PI 关。所有启动使用同一个阶段四 LockCoop 二进制、PID1、配置参数和统计模式。显式关臂的公共入口仍由阶段四适配器观察，原生直接调用不经过该入口。因此 off/native 同时包含显式包装、公开符号与该配置观察成本，不能将差额全算成一个 C 调用。直接原生对照是同一实验内核里真正的原生自旋锁调用，并非另一个无 LockCoop 的整机。普通 FIFO 测量角色处于 RT 类；若采到时延变化，不能仅由本组数字归因为 SCX 对普通 EXT 任务的 slice 动作。写者作 owner 时的真实 PI 以及显式 API 的观察动作见相同镜像上的独立功能测试。两名活动读者没有登记单独的 PI 槽。

## 可复现的输入

`install.py REPO KERNEL_SOURCE` 只接受 SHA-256 为 `54e4e30d326fa31e30ae870053bc651b5dd9948da33678b9243c1587c10e3f5b` 的原始 `tests/proj63/auto-reader-perf-vm/fixture.c`。脚本生成两个单独编译的 TU。与最终阶段三使用相同的 prepare_fair_workers 变换，每个公平窗先将全部五个线程创建、绑核并设为 FIFO，再统一唤醒。这样初始自旋者不会占住后续线程创建依赖的普通任务的 CPU。旧逐个创建后即唤醒的阶段三测量出现 watchdog，已有失败记录保留。五个角色会在原来的共同门上就绪，窗长、锁内计算、角色优先级和截止/排空不变。除这处窗外准备、静态锁、初始化、四个锁操作、启动参数和配置标识外，其余负载与计时点保持字节一致。生成的 benchmark 不包含指针分派或运行期热路径判断。两者均在阶段四集成镜像中。两个锁对象只在各自测量 TU 内使用。

- 单线程按读、写分别热身，然后测 16 批，每批 2,048 次加锁和对应解锁。每次临界区有 16 次固定 LCG。HPET 在批边界采样，所有串口输出均在四个窗口结束后。
- 每次冷启动的 1,024 个高优先级写请求，之前另有 8 轮热身。CPU1/2 上分别为 FIFO 10/15 的两名读者，H 在 CPU3 为 FIFO 80，M 在 CPU1 为 FIFO 45。R0 先获读权，R1 后到。两人同时持读权时，H 唤起 M 并打开公用门，随后紧贴写锁调用采集请求时间，成功返回时再次采时。读者无需等 H 排队，每人执行 8,192 次固定工作，M 做 48,000 次。R0 持原生自旋锁时不能被 M 正常抢占，睡眠后端允许这种抢占。串口给出读者进入、解锁前、返回，写者请求、取得和解锁返回，实际中优先级运行段；不宣称每次请求都真正睡眠或每一轮都发生调度器动作。
- 其后每窗 250 ms，共两读三写，写者各占独立 CPU3/4/5。原有两个持续写压力窗口 `equal`、`mixed`，以及对应的 `*_paced` 公共写外最短 200 µs 间隔。持锁只做计算或读原子启动门，所有等待 completion 及定时睡眠都在持锁区外。公平读者在公共起点前各已持有一次；准入计数另列该准备与起点之后的申请。新申请在截止处停止，已经提出的申请可以在排空期返回。
- 每个 writer 的真实请求、获锁、返回和全部原始桶都会保留。主要公平指标为三个 writer 窗内准入数的 Jain 指数，并列三方分别获得的服务、最长无完成间隔、截止未准入及读者申请/准入/迟到。指数在三人均未获准时没有定义。混合优先级下较低 Jain 本身不能裁定错误或永久饥饿。三人与两读者相互有独立 CPU，不能把几个测量线程简称为整个系统。
- 六个正式区组轮换三臂全部六个排列，每个窗口临界工作相同；冷启动为统计单位。报告时给逐靴最近秩 p50/p95/p99/max，组内比值再取中位，不把 18,432 个写请求当成相互独立的重复。每靴 1,024 次，第 1,014 个有序样本是 p99。TCG 数据限本机六 vCPU，HPET、禁 RT 配额、WSL 可见 CPU 12,14,16,18,20,22。

## 跑一批或离线回放

阶段四功能镜像构建脚本应调用本目录 `install.py` 后产生 `source/`、`build-off/`、`build-on/`。在 Linux 发行版中使用以下命令。每一批都应使用一个空的新目录。先导用 `--blocks 1`。正式批次使用 `--blocks 6`，仅在主机无其他重负载时启动。

```sh
d=tests/proj63/route-rwlock
python3 "$d/pack.py" --base-list "$BASE_CPIO_LIST" --tool "$LOCKCOOP" \
  --packer "$GEN_INIT_CPIO" --out "$LAB/bench.cpio"
python3 "$d/bench.py" freeze --blocks 6 --kernels "$KERNELS" \
  --initrd "$LAB/bench.cpio" --tool "$LOCKCOOP" --qemu-lab "$QEMU_LAB" --out "$LAB/formal"
python3 "$d/bench.py" run --out "$LAB/formal"
python3 "$d/bench.py" replay --out "$LAB/formal"
python3 "$d/show.py" "$LAB/formal/parsed"
```

复算将验证整批次顺序、正文哈希、真实命令、内核和 initramfs、LockCoop 挂载与退出、HPET 始末、每轮工作校验与真实读者优先级，然后输出逐靴原始分布和配对表。接受原始 serial.txt 或其无损 gzip 形式。API 的使用范围与 native IRQ/BH 兼容验收分别由阶段四功能套件记录，时延夹具没有在中断上下文获取可睡眠锁。


## 运行时适配器消融

生产候选默认不挂显式线程锁的观察探针。仅在需要这类 owner 关联和策略动作时，向 LockCoop 指定 `--thread-rwlock-pi`。加 `--stats-only` 仍会执行挂探和相关状态维护，只是不输出逐事件记录。`--thread-rwlock-pi-trace` 用于另设的诊断，切勿把详细追踪当作常驻无成本配置。三臂正式比较报告的是适配器开状态。

额外的 `ablate.py` 用不同 PID1 接受命令行传入的适配器开关。内核和原工作不改，LockCoop 自身在每个格子内持续在线。核对 cpio 实体时只允许 PID1 变化。两区组的六种组合采用相反次序。只以每靴原先无竞争读、写段为预定终点，不把12次消融当成第二批正式公平性样本。可从 `demo.sh replay` 复算。新建批次按以下命令运行。

```sh
python3 "$d/ablate.py" freeze --base "$LAB/formal" --base-list "$BASE_CPIO_LIST" \
  --tool "$LOCKCOOP" --packer "$GEN_INIT_CPIO" --out "$LAB/ablation"
python3 "$d/ablate.py" run --out "$LAB/ablation"
python3 "$d/ablate.py" replay --out "$LAB/ablation"
```

相同显式后端、有无探针对比的是这套适配器的运行时成本。两者都关闭探针时，直接原生对显式宏关估计该公开入口的包装成本；显式宏关对显式宏开估计两种完整后端的差异，仍不等同于某一条指令或单独 PI 机制的成本。两组小样本适合定位明显代价，不能支持目标硬件 SLA。
