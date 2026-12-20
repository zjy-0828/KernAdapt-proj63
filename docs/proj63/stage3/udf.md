# #12 · UDF 凭据锁诊断

[调用点与睡眠条件](callsites.md) · [整实例适配](../../../tests/proj63/stage3/udf.patch) · [独立诊断钩子](../../../tests/proj63/stage3/udf-diag.patch) · [客体入口](../../../tests/proj63/stage3/udf-init.c) · [串口复核](../../../tests/proj63/stage3/udf-check.py)

**验证目标**是在同一个 UDF 超级块上观察凭据锁的读写互斥、优先级继承与恢复，并把 VFS 外层等待单独列出。本文说明判定条件。某一组实际通过的启动数以相同输入的作业清单、QMP、串口及独立复核为准。正式显式类型未提供额外的 try 和信号取消。后续 pair02 在同一 UDF 对象加装测试接口，单独按 [最终判据](acceptance.md) 核验。T3 的计分口径仍待确认。本文、诊断代码和判定程序由 Codex 辅助编写，待独立复核，不代签。

## 版本与四组配置

采用 Linux 6.18 x86-64 SMP 非 RT、F 的 P0 五片和 24 片增量，第三阶段变更随 [构建入口](../../../tests/proj63/stage3/stage.sh) 另行锁定版本。`udf.patch` 只修改 UDF 的 Kconfig、私有结构、inode 读取和重配置。`udf-diag.patch` 仅供临时客体，须叠加在该适配之后。它增加 PID 1 的试验控制接口、受控忙等及观察代码，不得合入正式候选、性能内核或宿主。关闭诊断启动参数仍有探针代码，恢复正式树要反向移除整片诊断差分。

除表中三项，四组均要求 `PROJ63_MUTEX_PI`、`PROJ63_RWSEM_PI`、`PROJ63_RWSEM_READER_PI` 为 `y`。配置名省略 `CONFIG_`，表中后三项还省略 `PROJ63_`。原 `f01/c01` 未启用 `BLOCK` 和 `MULTIUSER`，不能沿用原客体。

| `KA_UDF` | 五项锁开关 | UDF_CRED_RWLOCK | RWLOCK_PI | RWLOCK_READER_PI | 凭据锁预期 |
|---|---|---|---|---|---|
| native | 11111 | n | y | y | 原 UDF 自旋接口 |
| spin | 11100 | y | n | n 或不可见 | 显式类型，自旋后端 |
| writer | 11110 | y | y | n | 睡眠后端，写持有者可继承，读者匿名 |
| reader | 11111 | y | y | y | 睡眠后端，另有两个登记读者依次继承 |

`spin` 与 `reader` 是显式类型关开对照，每组各 20 个不同的冷启动才达到该项启动数。`native` 与 `writer` 用于分解类型切换和读者登记的作用。各组分别计数，不能用补充组凑关开数量。最终 `.config` 必须启用 `MULTIUSER BLOCK BLK_DEV UDF_FS PCI VIRTIO_MENU VIRTIO_PCI VIRTIO_BLK DEVTMPFS PROC_FS BINFMT_ELF FUTEX PRINTK QUEUED_RWLOCKS PREEMPT_COUNT RT_MUTEXES`，`PREEMPT_RT` 关闭。实际镜像还须核对 `System.map` 中的 `ka12_control`、`ka12_hook`、UDF 和 Virtio 入口。

## 运行约定

集中调度者使用独立构建目录、已核对的可回退源码和既有重任务锁。在仓库根目录可按下例准备 `reader` 组。`KA_LAB` 指向已经由 `stage.sh prepare` 准备的第三阶段源码父目录，`KA_RUN` 是全新的输出目录。其他组按表改名与五项锁开关。脚本正常完成后反向移除探针，若中断，先对照差分和原始文件再恢复。

```bash
t=tests/proj63/stage3
KA_UDF=reader KA_UDF_DIAG=1 bash "$t/stage.sh" 11111 11
gcc -static -pthread -O2 -Wall -Wextra -Werror "$t/udf-init.c" -o "$KA_RUN/init"
```

- 将静态程序作为 initramfs 的可执行 `/init`，由 PID 1 直接运行。提供 `/dev/console`，主控制任务固定 CPU0，其余任务固定 CPU1、2、3。使用 4 vCPU KVM，内核参数含 `console=ttyS0,115200 loglevel=7 panic=-1 udf.ka_diag=1 ka_udf_id=reader-001`。每次更换唯一编号，可用英文字母、数字、点、下划线和连字符，最长 96 字符。
- 专用 UDF 介质由 `genisoimage -udf` 制作，根下有 `f0001` 至 `f0256` 的不同文件和 `d0001` 至 `d0256` 的目录。使用原始镜像、只读 Virtio PCI 盘 `/dev/vda`。PID 1 校验 `BLKROGET=1`，仅以 `MS_RDONLY`、块大小 2048 挂载。重配置改变内存中的权限选项，不写介质。
- 正常终点为 `KA_UDF_PASS` 和独占一行的 `KA_GUEST_DONE`，随后静候 QMP 退出。失败也可能带结束标志。必须检查错误记录、完整性及 QMP。原始串口含隔离客体实际地址，应与版本和启动身份一并保存。
- 一次启动使用两次全新挂载，第二次用另一组权限重新查找旧文件名。A 组 UID/GID 为 111/222，文件和目录模式为 0644/0755。B 组为 333/444、0640/0750。挂载选项使用对应十进制数。无效 `uid=invalid` 预期 `EINVAL`，随后冷查仍应得到 B。末段两路查找和 32 次重配置并发，核对 248 个新文件及 248 个新目录，每条只接受完整的 A 或 B 元组。实际读到两种设置的次数按串口记录，不假设二者各半。

## 竞争判据

控制线程通过已打开的目录 fd 登记参与者，按次序等持有者进入临界区，再启动高优先级等待者。低优先级持有者为 FIFO10，第二读者 FIFO20，等待者 FIFO80，内核基础优先级分别为 89、79、19。临界区探针仅写入记录并有界忙等，2 秒仍未获准退出即报错。控制线程每次等待上限 5 秒。打印、线程汇合、优先级终值采样均在凭据锁外执行。这些等待时间只用于协调诊断。

| 串口编号 | 触发 | 必须看到的事实 |
|---|---|---|
| 1 | 真实 `remount` 持写，冷查 `f0004` 等读 | 自旋组有排队与读偏置。睡眠组中读者排在写门的 rtmutex 上，写者 89 → 19 → 89。读者看到 A |
| 2 | 两次冷查 `f0005` 和 `d0005` 同时持读，真实 `remount` 等写 | 保持最后一名读者时再取一次等待快照。自旋组两次均有写等待位。writer 组核对实际睡在物理读计数且没有任务捐赠。reader 组核对两个不同 guard，先释放真实获捐者，再核对另一人获捐。两人均恢复，写者只能在两人退出后进入 |
| 3 | 真实 `remount` 持写，同实例诊断写者等写 | 第二个写者仅通过对应公开锁 API 获取和释放，不修改凭据。核对自旋等待或同一写门上的继承及恢复。此项是同对象夹具 |
| 4 | 两次真实 `remount` | 等待目标为 `s_umount`，后一个任务尚未到达凭据锁。四组都开普通 rwsem PI，先行任务在凭据锁释放后仍可为 19，重挂载系统调用返回后恢复 89。不得计为 UDF 写等写 |

`KA12_STAT` 记录实际公开地址、写门、物理计数、两个 guard 和外层锁地址。`KA12_ACT` 给出取锁前、进入后、释放前、释放后四处的时间、优先级和抢占计数，`final` 取自任务在原操作返回后的控制调用。`KA12_EDGE` 在放行之前采样。PI 边要求在相应 `wait_lock` 下同时匹配 owner、最高等待者及其 `pi_blocked_on`。自旋边要求同一 `qrwlock` 的队列锁和精确计数，交叉核对唯一等待者的调用区间。仅写者继承组等待匿名读者时，还要求 `sleeping_for_count`、离开 CPU、不可中断状态和无 PI 阻塞边。读取后端信息只作观察，所有 UDF 获取及释放均用相应公开接口。

## 复核和回退

```bash
python3 tests/proj63/stage3/udf-check.py --arm reader --config "$KA_RUN/.config" \
    --id reader-001 "$BOOT/serial.log"
python3 tests/proj63/stage3/udf-check.py --arm reader --config "$KA_RUN/.config" \
    --boots 20 "$BATCH"/*/serial.log
```

判定程序核对单次 Linux 6.18 启动、内核命令行、任务和地址、等待边与恢复、五个等待快照、九条任务记录、十次对象统计、权限结果和结束条件。批次内重复启动编号会被拒绝。另以实际启动命令、镜像和介质摘要、客体配置、QMP 的 KVM 状态及退出记录核对身份。建议独立复核时分别替换对象、等待者、槽号、优先级、权限和启动编号，验证错误副本被拒绝，原件不动。

出现异常睡眠、锁序告警、越权、错误捐赠或残留时保留失败样本并停止该候选进入默认。移除诊断差分后可关闭 `PROJ63_UDF_CRED_RWLOCK` 并完整重编 UDF，或再反向移除 `udf.patch`。不在活动超级块上更换类型。持久化证据时严格区分候选、带探针内核、纯接口夹具和历史 F。
