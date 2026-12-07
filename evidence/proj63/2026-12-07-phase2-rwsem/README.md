# Phase 2 · 普通 rwsem 与跨锁组合回归

复验使用 phase1-mutex-frozen 的 LockCoop ELF（SHA256 0d23098b9ab3ce47fcad4e3b47b649b7a377ca798a575f55a4b2d797c2e8b05c），上一轮已归档的 Linux 6.18 x86-64 内核，把该 ELF 和当前 guest-init 重新打包入 initrd。独立目录 ~/proj63-vm-stage1/phase2-rwsem.gf5NyJ。内核 PI 源码、本轮夹具和判据没有改动。

| 矩阵 | 实际结果 | 证据边界 |
|---|---|---|
| 原生、只开写者 PI、再开自动读者 PI；各跑适配关闭、适配开启与逐事件三种模式 | 9/9 冷启动，通过原完整判据，每次单一 LockCoop 挂载覆盖整个负载，正常退出。每靴七个读者案、40个阶段，共360个阶段。 | 六 vCPU lean 内核，实际公共 rwsem、guard 与有效优先级联合核对 |
| 开 lockdep 调试的三种内核，两个区组 | 6/6 冷启动 | 内核夹具单独运行，覆盖真实 UTS 测试、真实锁语义与状态，不能当作 LockCoop 在线证据 |
| mutex×rwsem 写者 PI 两宏的四种组合，各两靴 | 8/8 冷启动、24/24 跨锁场景 | 独立混锁内核夹具，不包含 sched_ext/LockCoop 全程在线复验 |
| 七个追踪数据变异 | 全部按预期拒绝 | 覆盖取消后幽灵加片、错误 guard、owner、donor、身份和返回值 |

两个普通读者只调用 down_read/up_read；在选择参与读者 PI 的锁实例上，通过底层两个真实 guard 逐个接受捐赠。先退出者改变后续直接受益对象。取消、部分读者先退出后取消、重试、持有者身份换序与最终恢复均按原快照核对。容量案超过两个槽时，第三名读者仍阻止写入者越过临界区，但不能单独获证明的 PI 捐赠。未选择的锁实例继续匿名读语义。该结果不可外推为任意数量读者同时获得 PI，也不构成公平性或实机性能结论。03-3-on 串口确认 21 次捐赠及 21 次恢复，丢事件、map 失败及压力故障均为 0。

## 复现

仓库根目录执行。raw 包含本轮全部 23 份串口、运行命令、清单、三臂在线矩阵的实际内核、initrd、ELF 和代码指纹；额外两组复用已有实验内核，精确哈希及本机位置在 manifest.json/run.json。

```sh
e=evidence/proj63/2026-12-07-phase2-rwsem
(cd "$e" && sha256sum -c SHA256SUMS)
w=$(mktemp -d)
tar -xf "$e/raw.tar.gz" -C "$w"
python3 tests/proj63/route-stage3/batch.py replay --out "$w/functional"
python3 tests/proj63/route-stage3/check-negative.py "$w/functional/03-3-on/serial.txt"
python3 tests/proj63/auto-reader-vm/measurement.py --out "$w/lockdep" --replay --expect-blocks 2 --expect-arms native off on
python3 tests/proj63/mixed-vm/measurement.py --out "$w/mixed" --replay
```

重新冷启动可将 functional/{inputs,freeze.json,freeze.sha256} 复制到新目录，在同一 WSL 使用 batch.py run --out NEW_DIR，然后 replay。调试矩阵以 auto-reader-R2 为 --lab、proj63-vm-stage1 为 --qemu-lab，各两个区组；混锁以 team.mixed-pi.ljAPNX 为 --lab 和 --pairs 2。全部实验为本地 QEMU TCG。
