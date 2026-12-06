# Linux 6.18 普通 mutex 的 PI 旁路观测

**一次 PI 客体冷启动中，8 轮均确认了同一把普通 mutex 上的 H→L 捐赠、L 撤销提升和 H 接锁。** 冻结版 LockCoop 全程处于 `enabled`、`ops=lockcoop`，使用 `--sync-path-profile futex --boost-profile short --stats-only`。独立观测器只写自己的 BPF map。此证据支持在两者并行时恢复夹具的锁关系，策略对该恢复信号的消费及其性能效果尚未验证。

| 数据来源 | 每轮验收事实 |
|---|---|
| 公共 `mutex_lock` 的入口与返回 | L 先获得对象，H 后请求同地址。返回时读后端实际 owner 再确认 H 已持有 |
| `raw_tp/contention_begin/end` | H 的竞争记录携带 RT 标记 8，竞争对象与 CO-RE 计算的 `mutex.rtmutex` 地址一致。去除 `owner` 的 waiter 标志位后取得实际 L 的 TID |
| `raw_tp/sched_pi_setprio` | 提升时内核参数直接给出 target=L 与 donor=H。按 Linux 有效优先级规则从当前基础优先级及 donor 算出 19，夹具并行快照确认 L 从 EXT/120 切到 RT/19 |
| 同一事件与 `mutex_unlock` 入口 | L 解锁期间实际 donor 参数为 NULL，夹具事后确认 L 回到 EXT/120。解析器将其关联到该 L 在该锁上唯一已验证的活动 H→L 边 |

第 0 轮的 L/H TID 为 151/152，公共与后端地址在此镜像均为 `0xffffffff8201fe20`。H 的竞争、捐赠、L 进入解锁、撤销、H 返回五个时间点依次为 2709907590、2710342450、2712695850、2712728970、2713009750 ns。在八轮中，从解锁入口至 `sched_pi_setprio` 撤销事件为 6,060–81,710 ns，撤销事件至 H 获锁返回为 75,290–280,780 ns。时间来自客体观测打点。一次启动和带探针的 TCG 环境只支持事件时序分析。线程名筛选和每 TID 的一个活动锁适用于这份夹具；嵌套锁、多捐赠者、rwsem 和生产负载未在该观测器中验收。

## 两个内核与工具兼容性

同一 Linux 6.18 源码、同一夹具和配置生成两个镜像，最终配置差异均为项目的普通 mutex PI、rwsem writer PI、选中实例 reader PI 三个开关。BTF、SCHED_CLASS_EXT、futex、BPF/kprobe/tracefs 及调度类在两臂可用。原版 LockCoop 的 `kernel` profile 在原生配置完成装载并让任务进入策略 7；在 PI 配置因缺少 `__mutex_lock_slowpath` 而在挂载 `handle_mutex_contended` 时返回 ENOENT。相应的传统 rwsem 两个慢路径符号在 PI 的 System.map 也缺失。冻结版的 `futex` profile 在两个客体均成功装载、纳入任务、退出。历史 smoke 使用 `--switch-partial`，八轮诊断使用全切换。

`identity.json` 记录工具、镜像、配置、源文件和补丁指纹。原 LockCoop ELF 内嵌的 936072 字节 BPF 对象与归档对象逐字节吻合。原工具的用户态源码与项目版本一致，WSL 的 BPF 源有三个 Linux 6.18 kfunc 名兼容差异，见 `wsl-lockcoop-source.diff`。八轮中的内核锁观测由独立程序提供，原 LockCoop 的 `kernel` profile 在 PI 配置的挂载失败仍保留。

## 原始记录与复验

`accepted/` 保存验收的原始串口和 QEMU 命令。完整档案还含四次工具装载、全部四次观测器启动和编译故障记录。`boot-01` 遇到未解析的 BPF extern `memcmp`；`boot-02` 记录三轮后触发夹具的 medium gate 超时；`boot-03` 在控制线程绑 CPU0 后完成八轮，观测器因 128 条容量不足退出码为 3。验收的 `boot-04` 使用 4096 条容量，记录 176 个事件，包含测试线程退出时其他锁的操作。诊断控制线程绑 CPU0，L 在 CPU1、H FIFO80 在 CPU2，M FIFO40 在 CPU1。内核夹具源码与四臂共用。仅这份带观测器的客体进入此处的八轮验收。

从仓库根运行。首段仅需 Python 3、tar 和 sha256sum。

```sh
e=evidence/proj63/2026-12-06-route-review/observer
t=tests/proj63/route-observer
(cd "$e" && sha256sum -c SHA256SUMS)
w=$(mktemp -d)
python3 "$t/audit.py" "$e/accepted/serial.txt" --csv "$w/replayed.csv"
cmp "$e/edges.csv" "$w/replayed.csv"
```

启动复测依赖 x86_64 QEMU TCG，使用已安装的 `qemu-system-x86_64` 或既有本地解包布局。已有测试环境为 QEMU 6.2.0、4 vCPU、1536 MiB、HPET。

```sh
q=/home/zhoujingyi/proj63-vm-stage1
mkdir "$w/input" "$w/host" "$w/images"
tar -xzf "$e/inputs.tar.gz" -C "$w/input"
tar -xzf "$e/host-tools.tar.gz" -C "$w/host"
tar -xzf "$e/images.tar.gz" -C "$w/images"
python3 "$t/package.py" --inputs "$w/input" --packer "$w/host/gen_init_cpio" \
  --init "$t/guest-init" --observer --out "$w/observed.cpio"
python3 "$t/run-observer.py" --kernel "$w/images/pi/arch/x86/boot/bzImage" \
  --initrd "$w/observed.cpio" --qemu-lab "$q" --out "$w/retest"
```

需要重新编译时，向 `bash "$t/build-images.sh" /path/to/linux-6.18.tar.xz "$w/fresh-kernels"` 提供 `identity.json` 指纹的原版归档。输出位于 `build-{native,pi}/arch/x86/boot/bzImage`。使用 `bash "$t/build-observer.sh" "$w/host" "$w/fresh-observer"` 重编旁路工具，再给组包器加 `--rebuilt "$w/fresh-observer"`。归档包含实编的镜像、工具及全部动态库；编译器为 GCC 11.4、Clang 14，BTF 使用 pahole 1.25。构建入口从已执行流程整理，离线回放已核验归档镜像、实编源和补丁指纹，并从归档输入重新生成字节相同的原诊断 initramfs；未再独立做第二次从零编核。

`sources.tar.gz` 镜像保存此处使用的小型夹具、观测器、PID1、构建和解析源码。`inputs.tar.gz` 中的 `guest-init-four-arm` 是早期工具组包中的原字节，`guest-init-root-later-snapshot` 是另存的后续四臂脚本；正式四臂结果及其 PID1 身份应读取上级目录。`replay-check.txt` 记录逐字节重组、三例故意篡改的回放拒绝和依赖版本。
