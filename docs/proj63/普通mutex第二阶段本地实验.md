# 普通 mutex 优先级继承本地实验

本实验从提交 `efe9010848d7e2112d41bc83c37f02a07f5de3b1` 的夹具起步。在 x86_64 Linux v6.18 非 PREEMPT_RT 客体内，两组均用普通 `struct mutex` 和相同的 `mutex_lock*` 接口。唯一改变的内核配置是 `CONFIG_PROJ63_MUTEX_PI`。实验分支为 `proj63-mutex-pi-lab`。

## 实现与归属

[内核补丁](../../patches/proj63/ordinary-mutex-pi.patch) 由 OpenAI Codex Astra 为本地研究编写。Linux v6.18 发布源码与既有 PI 算法归上游作者，保留原文件版权与许可证。新增部分实现可配置的后端接入及兼容适配。rtmutex 的优先级传播、top waiter 重选、链遍历和调度器优先级调整来自 Linux 上游。第一阶段夹具、原有 LockCoop 和历史跑分各自保持原归属。此次实验分支的实现与文档均为 AI 辅助研究成果，正式参赛须按章程如实说明作者与队员实际贡献。

| 源码位置 | 作用 |
| --- | --- |
| `init/Kconfig` | 增加默认关闭的实验布尔开关，启用时选择 RT_MUTEXES，排除 PREEMPT_RT、SCHED_PROXY_EXEC。 |
| `include/linux/mutex_types.h`、`mutex.h`、`kernel/locking/mutex.c`、`rtmutex_api.c` | 打开时把普通 mutex 的表示、静态初始化、动态初始化、获取、取消和释放接入 rtmutex。保留公共接口。关闭时继续使用普通 mutex 的原有等待队列。 |
| `kernel/locking/rtmutex_api.c`、`mutex-debug.c` | 保留普通 mutex 的调试存活标志、持锁销毁检查，解锁时检查所有者。rtmutex owner 去标记后可供 hung-task 查询，启用对应配置时在普通 mutex 竞争慢路径设置阻塞对象并在所有正常返回和信号返回后清除。 |
| `include/linux/sched.h`、`kernel/locking/mutex.h` | 原生 mutex 专用的等待锁辅助代码只随原生布局构建。PI 依赖关系由上游 rtmutex 的 `pi_blocked_on` 等维护。 |
| `include/linux/ww_mutex.h`、`kernel/locking/Makefile`、`rtmutex.c` | 普通 mutex 更改全局布局时，wound/wait 复用上游 ww_rt 后端并保留上下文死锁处理。上游原生 ww 的调试性死锁注入与 ww_rt 路径有差异。PI 开启时，初始化 waiter 显式将其 ww_ctx 清空，避免普通 PI futex 的代理 waiter 把调试填充值当成 wound/wait 上下文。真实 ww 等待会另行设置上下文。 |
| [运行器](../../tests/proj63/mutex-vm/run.py) | 奇数对先关后开，偶数对先开后关。检查两组源码标识、配置差异和 initramfs，与原有 rt_mutex 基线共用夹具和判据。 |

## 复现

本机使用 WSL 内既有的发行源码包和已解包的 QEMU 6.2。以下命令从已构建的最终镜像重跑，另建输出目录。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
LAB=/home/zhoujingyi/proj63-vm-stage1/team.verified.n3Kwnq
OUT=$(mktemp -d "$LAB/recheck.XXXXXX")
python3 -B tests/proj63/mutex-vm/run.py --lab "$LAB" --out "$OUT/measurement" --pairs 20 --accel tcg --team
```

从新目录构建两组时使用以下命令。首次构建前的 Ubuntu 依赖见[第一阶段报告](普通mutex第一阶段复验.md)。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-development
BASE=/home/zhoujingyi/proj63-vm-stage1
LAB=$(mktemp -d "$BASE/rebuild-team.XXXXXX")
mkdir "$LAB/cache"
ln -s "$BASE/cache/linux-6.18.tar.xz" "$LAB/cache/linux-6.18.tar.xz"
ln -s "$BASE/qemu" "$LAB/qemu"
for v in off on; do
  bash tests/proj63/mutex-vm/build.sh "$LAB" "$v" patches/proj63/ordinary-mutex-pi.patch || exit 1
done
python3 -B tests/proj63/mutex-vm/run.py --lab "$LAB" --out "$LAB/measurement" --pairs 20 --accel tcg --team
```

## 实测范围和局限

两组共享夹具源码、v6.18 发行包和用户态。非竞赛指定硬件上的 WSL/QEMU TCG、两颗虚拟 CPU、SCHED_FIFO 线程、调试内核、固定计算负载只验证受控的反转、继承及撤销，虚拟时间与物理 CPU 性能不宜直接换算。多名等待者的撤销验证同一把锁上的重选。该批次没有多跳锁链、PREEMPT_RT、其他架构、大规模并发、生产负载吞吐或一般性开销结果。调试内核普遍触发慢路径，关闭调试后的性能需要另外测量。两组间无竞争夹具的单次时间含插桩等成本，不能直接当上线开销。

LockCoop 使用的原生 `__mutex_lock_slowpath` 探针依赖原有后端符号；切换后需要适配其事件来源和持锁者识别才能主张与 LockCoop 同时生效。本轮夹具直接核对线程和有效优先级。普通 mutex 的 PI 补丁没有实现 rwsem 的优先级继承。保留学长的数据及历史材料，本地实验单独归档。

完整发行版内核配置尚未覆盖。源码评审发现 DRM TTM KUnit 的部分测试直接把 ww_mutex.base 传给普通 mutex 接口，启用本实验后类型有差异，需要随该测试配置单独适配、编译验证。

## 本轮结果

| PI 配置 | 反转有效轮数 | H 等待中位数（ms） | P95（ms） | 最大值（ms） |
| --- | --- | --- | --- | --- |
| off | 20/20 | 14.696 | 18.493 | 28.481 |
| on | 20/20 | 1.434 | 2.810 | 3.513 |

40 次冷启动中通过 40 次，五种场景共 200 次尝试，通过 200 次。普通 mutex PI 打开后，两组中位数的相对变化为 -90.24%；逐对比较，20 对有效，H 等待缩短的配对中位数为 13.110 ms。P95 使用最近秩法。等待时间从 H 尝试加锁到实际获取锁，以客体单调时钟测量。有效样本按[原有分析脚本](../../tests/proj63/mutex-vm/analyze.py)逐事件验收。

无竞争样例复核互斥与成功 trylock。反转样例记录 H 阻塞、L 和 M 的执行顺序、加锁和释放。多等待者复核后到的低优先级等待者不会覆盖高优先级捐赠。可中断与致命信号样例复核 -EINTR、没有误获取锁以及捐赠撤销。符合预期的 PI 样例中，L 基础优先级 79，H 阻塞后有效优先级 19。可中断样例中，依次撤销 H、W 后，L 在仍持锁期间有效优先级依次为 39、79。

[逐轮记录](../../evidence/proj63/2026-12-06-stage2/samples.csv) · [启动验收](../../evidence/proj63/2026-12-06-stage2/boots.csv) · [汇总](../../evidence/proj63/2026-12-06-stage2/summary.csv) · [镜像与工具清单](../../evidence/proj63/2026-12-06-stage2/run.json) · [原始记录压缩包](../../evidence/proj63/2026-12-06-stage2/measurement.tar.gz) · [校验和](../../evidence/proj63/2026-12-06-stage2/sha256.txt)

在仓库根目录执行以下命令可离线复核原始串口记录、每次启动的退出状态、哈希、配置和各场景断言。

```bash
E=evidence/proj63/2026-12-06-stage2
sha256sum -c "$E/sha256.txt"
AUDIT=$(mktemp -d)
tar -xzf "$E/measurement.tar.gz" -C "$AUDIT"
python3 -B tests/proj63/mutex-vm/analyze.py "$AUDIT/measurement"
cmp "$E/summary.csv" "$AUDIT/measurement/summary.csv"
```

最终源码标识 `fd081f7ae707d4c5059a`。早期失败记录保留于本机 `/home/zhoujingyi/proj63-vm-stage1/team.5sLMs4/on.log` 和 `iteration2.log`，分别定位到原生等待锁和所有者字段的专用辅助函数。其后两批先行镜像分别位于 `team.release.L0a2Xk`、`team.final.CMdpW6`，用来发现诊断和 PI futex waiter 初始化的兼容性问题。正式统计仅使用 `team.verified.n3Kwnq/measurement` 内的最终补丁运行。
