# 普通 rwsem 读者的自动优先级继承与独立复验

2026-12-06 在 WSL 2 中用四核 x86_64 QEMU TCG 冷启动 Linux 6.18。选定的普通 rwsem 实例已支持两个低优先级读者依次从高优先级写者获得真实的 rtmutex 优先级继承。读线程各自只调用一次 `down_read()` 与 `up_read()`，写者可在读者仍持锁时取消。受控夹具的两批实验均重现继承、撤销及重试。目标机采集工具已在三个重新构建的客体内实跑。正式硬件上的结果待测。

## 实现与适用条件

- 读者 PI 在 `CONFIG_PROJ63_RWSEM_READER_PI` 下生效，依赖已有写者 PI。在一个确认读锁由同一任务配对获取和释放的实例上，静态声明用 `DECLARE_RWSEM_READER_PI`，动态初始化用 `init_rwsem_reader_pi(&sem, &bank)`。调用读写锁的业务代码沿用普通 API。实际内核实例 `uts_sem` 已接入；客体通过系统调用临时更改主机名、读取并恢复。UTS 系统调用测试证明接入后的功能兼容性，该 UTS 功能测试未测量 UTS 工作负载下的捐赠或性能。
- 两个槽分别由真实的 rtmutex guard 表示。写者关闭新读者准入后按槽次序等待已发布的读者，依赖从写者的 `pi_blocked_on` 延伸至该槽的实际所有者。读者释放、可中止写者因信号退出时，内核的 PI 机制更新相应持有者。底层读计数仍负责排他条件。超过两槽的读者能进入、会挡住写者，保持自己的优先级。关门交界处尚未发布的读者也可能按匿名路径排空。此实验只证明**逐个捐赠**。
- 默认普通实例沿用匿名读者。Linux 存在任务 A 获得读锁、任务 B 释放的用法，单靠 `up_read(current)` 无法推断交接的是哪个读者。公开 try-read 和 non-owner 获取按匿名路径处理。启用实例须避免同一把锁递归、混合匿名持有后替他人执行普通释放，以及普通阻塞读跨任务转交。默认实例用两种合法跨任务交接另作验证。
- 原生组使用上游锁加同一测试夹具，关/开组使用同一写者和读者补丁，功能对照的内核配置仅读者开关一处不同。三个内核都关闭 PREEMPT_RT。在本次匹配的 x86_64 LOCK_STAT 调试配置中，普通 rwsem 对象 160→168 B，选中实例额外预留二槽侧表 224 B。三臂正式调试镜像则是 144→152 B，每个选中实例另需 208 B。两组配置都使默认实例只增加一个指针。

[核心补丁](../../patches/proj63/rwsem-reader-pi.patch) · [主夹具](../../tests/proj63/auto-reader-vm/fixture.c) · [独立串口判读](../../tests/proj63/auto-reader-target/inspect_serial.py)

## 两批三臂结果

正式批、我另起目录独立启动的复验批各运行六个区组。每个区组包含原生、宏关、宏开，六种启动顺序各用一次。两批合计 36 份不同的原始串口，使用同一组三个镜像和同一个 initramfs。每批 18/18 启动、126/126 个主体场景、720 个状态快照；每批另有 36 次跨任务交接检查。每批的 36 次写者取消均返回 `-EINTR`，残余信号已清，后续请求取得写锁。调试检查启用了 lockdep。

| 宏开独立批第一轮 | 写者已经阻塞 | 首位读者退出 | 写者取消且另一读者仍持锁 |
| --- | --- | --- | --- |
| 留下的读者是 R1 | R0=19，R1=69 | R0=89，R1=19 | R0=89，R1=69 |
| 对应原生、宏关 | R0=89，R1=69 | R0=89，R1=69 | R0=89，R1=69 |

R0 的基础有效值为 89，R1 为 69，写者为 19，数值越小优先级越高。交换读者进入顺序时，首先获捐的执行者也切换。提前退出未获捐读者不会撤销另一位仍需的继承。取消既覆盖两名读者均在场，也覆盖已退出一位；重试后读者重新获得捐赠，最后写者独占进入。每批宏开的 102 次驻留于阻塞写路径的稳定快照中，84 次恰有一位真实 guard 所有者升至 19，另外 18 次来自默认实例或仅剩第三个匿名读者。原生、关两臂对应快照均未出现这类提升。次数是确定性场景采样，不能外推为应用命中率、时延改善或饥饿上界。

[正式批](../../evidence/proj63/2026-12-06-auto-reader-pi/) · [独立批逐组有效数](../../evidence/proj63/2026-12-06-auto-reader-recheck/measurement/boots.csv) · [首轮宏开原始串口](../../evidence/proj63/2026-12-06-auto-reader-recheck/measurement/01-on.serial.txt) · [按线程身份独立提取的变化](../../evidence/proj63/2026-12-06-auto-reader-recheck/independent-phases.csv) · [两批镜像与串口核验](../../evidence/proj63/2026-12-06-auto-reader-recheck/batch-comparison.txt)

## 目标机准备和验收

目标脚本冻结全部源码输入，从指定目标机配置构建三个可分别启动的内核。采集器保存实际启动 UUID、GNU Build ID、配置、原始 dmesg 和 CPU 在线清单。独立边界夹具另测已选择实例上的 non-owner、写降级成读、普通阻塞读，以及默认实例上的普通读。这四项在三个重建内核里分别通过。还故意替换启动 UUID、Build ID、配置、有效优先级，删去边界结果或截断日志，六种均被校验器拒绝。先导演练发现 BusyBox 缺少 base64，改用 od 逐字节传回，失败的原始串口也保留。物理机使用同一采集器直接落盘。

[目标机步骤](../../tests/proj63/auto-reader-target/README.md) · [冻结输入与三组实测证据](../../evidence/proj63/2026-12-06-auto-reader-recheck/target/) · [反例判定](../../evidence/proj63/2026-12-06-auto-reader-recheck/negative-checks.txt)

WSL 使用已构建的最终镜像重跑，所有输出落在新的目录：

```bash
cd ~/KernAdapt-proj63-development
LAB="$HOME/proj63-vm-stage1"
OUT=$(mktemp -d "$LAB/rwsem-two-readers.XXXXXX")
python3 tests/proj63/auto-reader-vm/measurement.py --lab "$LAB/auto-reader-R2" \
  --qemu-lab "$LAB" --out "$OUT/measurement" --blocks 6 \
  --expect-blocks 6 --expect-arms native off on
python3 tests/proj63/auto-reader-target/inspect_serial.py "$OUT/measurement" \
  --blocks 6 --csv "$OUT/readers.csv"
```

## 代码审查与干净导出

Astra 复核了冻结补丁、上游源码、编译后的 UTS 对象、两批串口和兼容性测试。在规定的实例生命周期、同任务配对、两槽顺序继承范围内，未发现阻断交付的缺陷。读者发布与写者关门重叠时可能没有受捐；槽复用时实际 guard 所有者可能处于登记途中。读者释放 guard 去捐与底层读计数递减是相邻的两个操作。持续公平性、生产性能及任意实例的透明覆盖需各自实测。

兼容性组合在三次额外冷启动中通过 33 项检查，含选中实例的匿名公开 try-read、不同实例嵌套，以及既有 rwlock 契约。功能、独立复验与目标证据在全新本地 Git 导出重新核验，29 个 smoke、既有 bench 检查、demo 和历史 openEuler 140 个样本/28 个案例均通过。

[构造器约束和调用点审计](../../patches/proj63/rwsem-reader-pi.md) · [组合实测](../../evidence/proj63/2026-12-06-auto-reader-compat/README.md) · [干净导出校验](../../evidence/proj63/2026-12-06-auto-reader-recheck/clean-export.txt) · [项目回归原始输出](../../evidence/proj63/2026-12-06-auto-reader-recheck/project-regressions.txt)

## 归属与后续

本轮由 AI 实际完成本地核心增量、夹具、脚本、代码审查和证据复验。历史 openEuler 数据、既有 PI 工作、团队成员与上游 Linux 的贡献沿用各自来源。参赛材料需要如实列明这些贡献，按本届规则核对团队实际承担的工作。下一阶段可在确认的平台上复现实测，并单独比较自动跟踪在实际工作负载上的开销。多于两位读者、同时提升全部读者、可移交实例的归属，以及原生 rwlock_t 的参赛要求仍应分别说明；rwlock_t 的实现范围等待出题方确认。
