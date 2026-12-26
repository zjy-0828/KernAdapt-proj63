# 第四阶段锁集成与复核

[验收记录与已知限制（HOLD）](stage4-hold.md)

正式 Q 基线 b8e94d909f94f8f32ad72f1b9d8f91178c6497db。新功能均需显式启用。按 [series.sha256](../../kernel/patches/stage4-scoped/series.sha256) 顺序应用于 Q 已打补丁的 Linux 6.18。构建脚本检查原始源码包、Q 的 review 和 first4、增量补丁、最终配置、镜像内嵌配置与对象。测试入口见 [stage4-scoped](../../tests/proj63/stage4-scoped/)。

## 接口边界

| 开关 | 依赖与使用方式 |
|---|---|
| PROJ63_GROUP_PI | 需 Q 的 RWSEM PI、SMP、RT_MUTEXES、IRQ_WORK、非 PREEMPT_RT。ka_group_init 后使用 ka_read 和 ka_read_end、ka_write 和 ka_write_end。可睡眠的线程态读写锁通过 ka_thread_* 调用同一机制。 |
| PROJ63_SPIN_PI | 可独立于 GROUP 启用。仅限非 PREEMPT_RT 的可抢占任务上下文。ka_spin_init 后以 ka_spin_take 和 ka_spin_drop 配对。成功后保持禁止抢占直到释放，禁止持有时睡眠或嵌套。已关中断或已禁抢占时拒绝进入。不支持 IRQ、BH、NMI 或透明替换原生 rwlock_t。 |
| PROJ63_SOURCE_PI | 由前两项派生。每个任务的额外来源由 pi_lock 保护的缓存红黑树维护，保留原生 PI 来源。 |
| PROJ63_GROUP_UDF | 需内建 UDF、Q 的 UDF 凭据锁和 GROUP，显式迁移凭据锁。观测探针只进入一次性测试内核。 |

每次读持有和非睡眠锁操作分别使用独立、零初始化的 ka_reader 和 ka_token，令牌保持有效直到同一任务解锁。调用方保证锁顺序无环。禁止递归、读转写和跨任务释放。每把锁保存成员关系。GROUP 的等待写者以 gate 和预约状态控制准入，读者退出时先撤销本令牌的捐赠、通知排空，再恢复抢占。取消时按仍有效的来源重新计算。SPIN 单所有者路径使用原子操作，竞争后转为每锁队列，更新来源时冻结成员，等待者自旋。优先级排序不保证任意到达流下的等待上界。

## 复现

在干净检出根目录运行。需内核构建环境、Python 3、静态 busybox、KVM 和 QEMU。LINUX_TAR 指向原始 linux-6.18.tar.xz，QEMU_ROOT 指向包含 usr/bin 和 usr/share 的 QEMU 目录。公平性脚本使用逻辑 CPU 0–23。

```bash
set -euo pipefail
t=$PWD/tests/proj63/stage4-scoped
d=$(mktemp -d)
export CPU_MASK=0-13 CPUS=10 JOBS=28
export FROZEN_SHA=$(git rev-parse HEAD)
build_one() {
    bash "$t/prepare.sh" "$d/$1" "$2" "$3" "$4"
    bash "$t/build.sh" "$d/$1"
}
boot_modes() {
    local name=$1 m
    shift
    for m in "$@"; do
        bash "$t/boot.sh" "$d/$name" "$d/$name-$m" "$m"
    done
}
build_one reg group debug group
boot_modes reg 1 8 9 14
build_one solo spin debug spin
boot_modes solo 2 12 13
build_one joint both debug mixed
boot_modes joint 2 7 12 13 1 8 9 14 15 16
```

模式 1 核验双向取消和多来源，2 核验原子上下文，7 是两类锁各十万次操作，8 核验依赖图，9 是十万轮竞态，12 核验排队时变优先级，13 核验转共享，14 核验读者退出，15 核验来源及读者规模，16 核验独立预约和取消。把 debug 分别换成 kasan、kcsan，另建目录。每次失败保留串口原文。

```bash
export CPUS=6
for f in bridge storm; do
    build_one "$f" group debug "$f"
    bash "$t/boot.sh" "$d/$f" "$d/$f-plain"
done
for f in reference q off both; do
    build_one "$f" "$f" release none
    bash "$t/boot.sh" "$d/$f" "$d/$f-plain"
done
python3 -B "$t/compare.py" "$d/reference" "$d/q"
for f in cost handoff; do build_one "$f" spin release "$f"; done
for r in plain r2 r3 r4 r5 r6; do
    for f in cost handoff; do bash "$t/boot.sh" "$d/$f" "$d/$f-$r"; done
done
python3 -B "$t/spin-summary.py" "$d"
build_one fair group release pressure
bash "$t/window-run.sh" "$d/fair" "$d/joint-1/ram.cpio" "$d/windows"
bash "$t/probe-run.sh" "$d/udf" udf
bash "$t/probe-run.sh" "$d/ctrl" exit "$d/joint-1/ram.cpio"
```

UDF 另需静态 libc、cpio、genisoimage、mkudffs。原生退出对照只增加并发退线程测试，出现诊断会以非零退出，需结合 System.map 和栈逐条判断。不能据此将其他内核的失败转为通过。

```bash
build_one N native release latency
build_one Q reference release latency
build_one G group release latency
python3 -B "$t/latency-run.py" --freeze "$FROZEN_SHA" \
  --native "$d/N" --q "$d/Q" --group "$d/G" --out "$d/cohort" \
  --cpus 2,4,6,8,10,12 --control 0 \
  --deadline-utc "$(date -u -d '+35 minutes' +%FT%TZ)"
```

固定顺序 N/Q/G/G/Q/N，每场预热 256 次、采样 1,024 次。第 20 项为双读者双干扰，须与其余六项一起报告。全线程亲和性、计时分辨率、实时带宽和重复性要求见 latency-run.py 与 latency-check.py。所有要求满足后才能给出正式时延结论。

## 来源及责任

复用 R3 非睡眠锁、文件系统调用点和测试设计，以及独立评审阶段的任务来源索引、可睡眠组锁和验收脚本。只移植所需差异。新增适配涉及 Q 路径、独立开关、来源索引、组合夹具与复核入口。项目负责人确定技术方向、回退与验收要求。AI 辅助完成代码移植和修改、测试编写、内核构建启动、运行采样及结果整理。提交账户用于版本管理，个人验收以实际复核为准。

## Q 回退验证

使用上文 build_one 和 boot_modes，另建空目录分别运行以下命令。reference 不应用第四阶段补丁，q 应用补丁并关闭全部新增配置。off 夹具按固定次序登记八名读者，记录各任务实际优先级和两名写者的取消返回值。

```bash
build_one qref reference debug off
build_one qoff q debug off
boot_modes qref 1
boot_modes qoff 1
for arm in qref qoff; do
    grep '^GAP ' "$d/$arm-1/serial.log" >"$d/$arm.trace"
    test "$(wc -l <"$d/$arm.trace")" -eq 43
done
cmp "$d/qref.trace" "$d/qoff.trace"
```

六轮各五次优先级快照、两条撤销记录，最后一条为完成标记。另以无夹具 release 构建比较对象，避免把测试插桩当作正式路径。
