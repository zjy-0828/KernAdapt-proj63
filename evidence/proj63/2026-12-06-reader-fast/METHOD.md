# 选定 rwsem 读路径的诊断和消融

基线为 Linux 6.18、普通写者 PI 补丁和自动读者 PI 补丁。候选只追加 `patches/proj63/rwsem-reader-fast.patch`。两者均打开普通 rwsem 写者与读者 PI。六核 x86_64 TCG 使用 HPET 和关闭 RT 带宽节流的客体。宿主 QEMU 进程可在 WSL CPU 12、14、16、18、20、22 上运行。冻结的负载在 `tests/proj63/auto-reader-perf-vm/fixture.c`，原版本可由本地提交 `e844f5c` 取出。

## 对象及并发语义

`objects/` 节选来自实际链接的两个 vmlinux，`builds.json` 记录内核、配置、对象及输入源散列。旧登记在成功获取读者 guard 后还拿共同 rwbase wait_lock，屏蔽本地中断，写入登记，再解锁。新登记在原始读计数已增加后尝试真实 guard。写者持有原 rwbase 的门，顺次对每个 guard 做真正的 rtmutex 获取和释放。当实际读计数已归零时可以提前结束。空槽以及在写者访问后才登记的读者仍由物理读计数覆盖。一个写者一次只向所等的那一个 guard 捐赠。

未选实例、公开 try-read、non-owner 转移和超额读者沿原约定运行。已获真实读权限、登记时门已关的读者可以匿名。在组合的写侧批量预授场景，计数已预留但尚未运行的读者同样可能遇到关门。已登记的 guard 继续保持真实的 rtmutex 所有者。读者退出时，旧版先释放 guard 并撤销捐赠，随后才扣掉真实读计数。新版本仅在 guard 走慢解锁分支时，把禁止抢占延续到原有物理读释放完成，然后恢复抢占。正常无等待者的 lean 释放走原子 cmpxchg。DEBUG_RT_MUTEXES 本来就迫使释放走慢路。该段包含 guard 等待锁和末读者可能的唤醒，没有经过持读工作，也没有硬实时最长持续时间保证。

## 调度诊断

`instrument.py SOURCE` 在一次性复制的冻结源码上改写四处。所有时间戳来自 `ktime_get_ns()`。每轮只在低优读者 R0 调用公开 up_read 前后打开采样，用 CPU1 的真实 sched_switch 记录 prev 和 next。当记录为 R0→M→R0，且 R0 已从有效优先级19回到89、M为54时，可将两次切换与同一轮 guard 解锁前后、实际计数减一前后、H 获锁的时间戳直接比较。只把切换和计数的先后关系算作机制证据。记录时间也包含客体停顿，带探针启动时可能有其他内核构建。探针程序不用于估计未插桩 p99。

`diag-raw.tar.gz` 保存两个基线及两个候选的完整 QEMU 输出和启动元数据。`analyze_diag.py` 从每个启动的1,024个样本和逐次切换重导结果。事件前后为 task 身份匹配，未通过姓名猜测实际调度对象。

## 单读者校准

`calibrate.py SOURCE` 仅用于单线程私有夹具。在优化内核源码副本中，对四种模式轮换计时，任何时刻都只有 CPU3 上的同一个 FIFO80 线程访问同一实例。每种模式各用一段2048次操作热身，再计时2048次 down_read、16次固定乘加、up_read。每个客体做48组位置平衡顺序。所有切换和重新初始化发生在计时段之间，串口输出在全部工作之后。

| 组 | 可观察的操作 |
|---|---|
| A | 默认未选的同一实例，普通读计数 |
| B | 选定实例及任务、depth 登记，省去这一私有实例的 guard 获取和释放 |
| C | 选定实例及完整真实 guard |
| D | 与 C 相同，并在登记时恢复旧的共同 irqsave 等待锁与门检查 |

B 是无任何写者或并发读者的专用校准路径，不能提供捐赠。产品补丁中没有此开关。按组计算 C−B 估计实际 guard 原子取放成本，B−A 估计其余登记分支、任务和深度元数据的综合成本，D−C 估计共同发布锁的额外成本。这些差值包括分支和代码布局，不能用作架构无关的固定 CPU 周期。独立客体是重复单位，一客体内的48个轮换区组用于抑制时序噪声。

## 编译和重放

从旧的三臂实验 lab 取 `source-patched`、`build-on/.config` 以及 `build-on/initramfs.cpio`。在新目录复制源码，并按 `builds.json` 中的分类准备各变体。

1. `old` 使用旧开臂已经构建的内核。
2. `diag` 对旧源码执行 `python3 instrument.py SOURCE`。
3. `product` 在旧源码应用 `patch --batch --fuzz=0 -p1 < rwsem-reader-fast.patch`。
4. `after` 和 `cost` 分别在独立的 product 源码副本执行 `instrument.py` 和 `calibrate.py`。

每个变体用相同的 .config 执行独立的 O= 构建，用 `ARCH=x86_64`、`KBUILD_BUILD_USER=proj63`、`KBUILD_BUILD_HOST=guestlab`、`KBUILD_BUILD_VERSION=1`、`KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'`。配置完成后运行 `make bzImage`，使用相同的旧 initramfs 启动。原始串口的伴随 JSON 包含精确 QEMU 命令。候选、校准和小型消融可用 `run_probe.py --qemu-lab QEMU_LAB --initrd INITRD --out NEW_DIR label=IMAGE …` 顺次执行。初版的两次旧诊断由相同 QEMU 参数的单用途调用收集。所有可复算的原始包都附带 SHA-256 清单。
