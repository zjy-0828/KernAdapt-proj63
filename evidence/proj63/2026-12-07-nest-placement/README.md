# Phase 3 · 同一把用户锁的放置决定与首个实际 CPU

四核 x86_64 Linux 6.18/QEMU TCG。两个正式内核取自 Phase 1 同线程重试归档，同源码配置差一项普通 mutex PI 开关。按宏关、开、开、关四次冷启动运行；宏开启时还打开 LockCoop 普通 mutex PI 适配。每靴同一工作线程交替请求两把进程私有 pthread mutex，按请求序号改变允许 CPU。持有者固定 CPU1。先导各一靴，随后正式夹具加入 trace_marker 和独立的调度切换点，在每次请求内核对真实阻塞。两轮的串口全部归档。

基线为 Phase 2 的 92db61c4 ELF 对应源码。诊断构建只在原非 adaptive direct、cpumask fallback 分支记录决策，保留原 LockNest 返回值。overlay.py 在独立源码副本加入 printk，发布源码不含该输出。独立 sched_switch 从决策后首条 next_pid=目标 TID 获取实际 CPU。trace 全部记录无覆盖。线程返回用户态后仍可能迁移，所以首次上 CPU 和用户态取得锁时的 CPU 分开采集。每次验收还绑定进程地址空间、两把锁各自的地址、同一 TID、请求/获取标记、睡眠状态及允许掩码。

| 样本 | 结果 |
|---|---|
| 4/4 靴、32/32 具名请求 | 任务实际睡眠，随后返回并取得对应锁，调度器正常卸载、客体正常关机。 |
| 16 次 direct | 全部选择锚点 CPU1，首次真实运行均在 CPU1。 |
| 16 次 cpumask 回退 | 阻止使用 CPU1。8 次选择并运行在 CPU2，8 次选择并运行在 CPU3。 |
| 5 个定向负例 | 以有效串口分别修改锁地址、TID、决策理由、首个实际 CPU、重复决策，校验器全部拒绝。 |

该数据验证同一调度器在两种内核配置下对原用户锁路径的行为。pthread 默认私有 futex 锁不触发本项目普通内核 mutex PI，不能用这组数据证明同一对象同时发生内核捐赠与放置，不覆盖所有 fallback 理由。受控实验改变亲和性，未计量线上性能。

从仓库根目录执行：

```bash
e=evidence/proj63/2026-12-07-nest-placement
t=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$t"
python3 tests/proj63/nest-placement/audit.py "$t/formal" | cmp - "$e/placement.csv"
python3 tests/proj63/nest-placement/check-negative.py "$t/formal/1-native/serial.txt" | cmp - "$e/negative.txt"
tar -xzf "$e/inputs.tar.gz" -C "$t"
tar -xzf evidence/proj63/2026-12-07-mutex-retry/kernels.tar.gz -C "$t"
for spec in 1-native-off 2-pi-on 3-pi-on 4-native-off; do
  arm=${spec#*-}; arm=${arm%-*}
  python3 tests/proj63/route-stage1/boot.py --qemu-tools tests/proj63/mutex-vm \
    --qemu-lab "$HOME/proj63-vm-stage1" --kernel "$t/kernels/build-$arm/arch/x86/boot/bzImage" \
    --initrd "$t/formal.cpio" --mode "${spec##*-}" --out "$t/fresh/${spec%-*}"
done
python3 tests/proj63/nest-placement/audit.py "$t/fresh"
```
