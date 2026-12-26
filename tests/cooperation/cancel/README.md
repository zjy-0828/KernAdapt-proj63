# C-cancel 派生实验

使用已验收的 V5 C 源码与 .config，构建独立的可中断 rwsem 写者夹具。新增文件 proj63_cancel_fixture.c 与 Makefile 的一行对象选择是相对 V5 的全部源码差异，配置逐字节相同。冻结的 C 镜像及原有锁实现保持原始身份。

控制器固定在客体 vCPU0，两名普通读者分别在 vCPU1 和 vCPU2 登记并获取同一把 rwsem，FIFO 80 写者在 vCPU3 调用 down_write_killable。控制器读取 writer 的 PI 等待边、guard 地址和持有者，并核对第一个读者的调度类和有效优先级。实际送达 SIGKILL 后，写者返回 -EINTR。读者仍持锁时核对等待边和 gate 已清理，之后按序释放并实际重取写锁。该流程验证写者取消时的单个登记读者捐赠撤销。

~~~bash
bash tests/cooperation/cancel/build.sh /tmp/reader-build/linux-6.18 /tmp/reader-build/build-C/.config /tmp/cancel-source /tmp/cancel-build
bash tests/cooperation/cancel/run-plain.sh /tmp/cancel-build /usr/bin/busybox /tmp/cancel-plain
python3 tests/cooperation/cancel/audit.py evidence/log/cooperation/cancel/plain.serial
~~~

使用 6 vCPU，上述启动脚本使用 TCG 单线程，输入的 BusyBox 必须静态链接。可用 QEMU_ROOT 指向解包的 QEMU usr 根。调度组在独立客体中挂载 LockCoop，保持 loader 在线，然后通过同一 sysfs 入口触发，另行核验调度器关联、加片抑制及注销。在线串口可以用 audit.py SERIAL --ext 1 单独复判内核夹具。此检查覆盖调度类在捐赠时转为 RT、取消恢复 ext；loader 和 BPF 全生命周期需查调度组的独立记录。

取证文件见 evidence/log/cooperation/cancel。derived-build.json 绑定冻结镜像和派生镜像、配置、控制组串口和 initramfs。构建日志保留了冻结基线的旧夹具缩进警告。

## 启用诊断的两种持锁读者

在线 LockCoop 与持续运行的持锁读者组合出现取消超时。run+0x6a1 定位到等待写者返回的原始 5 秒断言。监测时 SIGKILL 已经待决、写者仍在运行。rtmutex_spin_on_owner 内部只检查 owner 和调度状态，退出后才重新检查待决信号。保留此失败并与休眠持锁读者分别判定。

诊断镜像在独立源码上增补 strict-diagnostic.patch，通过同一入口分别选择模式 1（持续运行）与模式 2（普通 rwsem 读者持锁时阻塞在 completion）。两种模式保留原有五秒断言；模式 2 额外检查写者等待时已离开 CPU、进入可终止睡眠。调度关闭时已独立观察 mode 2 在发信号前 state=258、onrq=0、oncpu=0、guard 等待边存在，取消完毕后读者恢复 120 且仍持有后端。

~~~bash
bash tests/cooperation/cancel/build.sh /tmp/reader-build/linux-6.18 /tmp/reader-build/build-C/.config /tmp/cancel-diag-source /tmp/cancel-diag-build diagnostic
bash tests/cooperation/cancel/run-plain.sh /tmp/cancel-diag-build /usr/bin/busybox /tmp/cancel-diag-plain 2
~~~

## 独立研究原型 v2

此选项先应用 strict-diagnostic.patch，然后应用 opt-in-killable-guard.patch。只有新建的私有双槽 reader bank 显式选择，且写者以 TASK_KILLABLE 在登记读者的 guard 上等待，才走此路径。没有改动通用 rtmutex.c。实际持有者和等待者仍通过 Linux 的 PI 排队、唤醒和撤销机制关联。竞争时令写者在等待循环中调度睡眠，即使选定读者继续执行。每次醒来先尝试拿锁，然后处理信号。开关位增加了槽的内存布局，依赖 Linux 6.18 私有函数；本轮不替代默认 C。

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
r="$HOME/proj63-round1-1213/reader/final-build"
d=$(mktemp -d "$HOME/guard-recheck.XXXXXXXX")
bash tests/cooperation/cancel/build.sh "$r/linux-6.18" "$r/build-C/.config" "$d/source" "$d/build" prototype > "$d/build.log" 2>&1
export QEMU_ROOT="$HOME/proj63-vm-stage1/qemu/usr"
export LD_LIBRARY_PATH="$QEMU_ROOT/lib/x86_64-linux-gnu" QEMU_MODULE_DIR="$QEMU_ROOT/lib/x86_64-linux-gnu/qemu"
for i in 3 1 2; do
  bash tests/cooperation/cancel/run-plain.sh "$d/build" /usr/bin/busybox "$d/plain-$i" "$i"
done
for n in 1-1 2-1 2-2 1-2 3-1 3-2; do
  python3 -B tests/cooperation/run-cancel.py "$d/build/arch/x86/boot/bzImage" "$d/live-$n" --case "${n%-*}" --qemu "$QEMU_ROOT/bin/qemu-system-x86_64" --qemu-data "$QEMU_ROOT/share/qemu" --bios "$QEMU_ROOT/share/seabios/bios-256k.bin"
done
make replay-cooperation
~~~

[实测范围、镜像与失败记录](../../../evidence/log/cooperation-cancel-v2/README.md)。在线成功对照还会逐槽核对真实捐赠、恢复、写者返回和实际获得，拒绝捐赠期间出现额外加片。只覆盖常规成功、持续运行和休眠两种读者取消。信号与解锁同时发生的并发顺序未穷举。
