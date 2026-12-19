# 第三阶段设计复核与证据索引

本页供看板 #29 审稿使用。基于 Linux 6.18、x86-64 KVM、非 PREEMPT_RT，构建对应项目提交 `3bb97c39578cfba1c37c04f6898d26776f151a53`。代码位置均从 `~/ka-stage3-1220` 起算。下文把 `candidate/linux` 简称为内核树，把 `joint03` 称为联合构建。审查由 Codex 辅助完成，不代表队员签字或赛方判定。

## 两分钟读懂本轮

普通 **mutex** 可通过 rtmutex 将高优等待者的有效优先级传给持锁者，持锁者也在等锁时继续沿等待链传播。**rwsem** 把等待写者及写持有者接到门锁，在选中的实例上，为至多两名登记读者分别设一把私有锁，供等待写者逐个捐赠。未登记的读者照常阻止写者提前进入。**rwlock** 的改动限显式迁移的线程态接口，原生 rwlock_t 的抢占、IRQ 和 BH 语义保留。UDF 的诊断样本只支持有限调用点。

联合短测的两个方向都观察到第二层持有者由 19 回 59 再回 89。首个回退保留中间任务的捐赠，第二个回退发生在该层锁释放之后。短测共 100 轮，串口逐项记录第 1 轮，其余由夹具断言和汇总覆盖。该结果不表示任意读者均能得到 PI，也没有给出实时上界。

- **历史原作** OSKernel 项目 `c69ae749f5a18ce993204f8be65c1d57e7a2da86` 的 256 线程 MariaDB OLTP 相对同机 scx_simple，openEuler ARM64 节点 0 吞吐 5.30×、x86 全机 4.14×。参见 `repo/docs/项目简介.md` 的原作段落。不能将两项数值归给本届三锁。
- **本届历史 F** 的 accept 批次中，场景 20 为线程态 rwlock 两名读者加双干扰。持有者递推 4,800,000 次，P99 降幅 −95.91%，即劣化 95.91%，12 个比较组均无改善。计时检验通过的含义限计时质量。查 `repo/evidence/proj63/2026-12-16-latency/acceptance/qualified.md` 第 19、193–194 行，同目录有 effects.csv 和 latency.csv。
- **本轮候选** 在已测注入点消除了晚发布，修正了能重现的取消迟滞。联合构建未提供与原生配置的同批配对时延分布，不能沿用历史 F 的收益或退化数值。

## 先区分对象与配置

| 内核树位置 | 直接影响 |
|---|---|
| init/Kconfig 第 2145–2154 行 | PROJ63_MUTEX_PI 要求关闭 PREEMPT_RT 和 SCHED_PROXY_EXEC，选入 RT_MUTEXES |
| kernel/Kconfig.locks 第 263–286 行 | PROJ63_RWSEM_PI 依赖非 RT 并选入 RT_MUTEXES。PROJ63_RWSEM_READER_PI 另需前者，只对选择的实例登记读者 |
| kernel/Kconfig.locks 第 294–314 行 | PROJ63_RWLOCK_PI 依赖 PROJ63_RWSEM_PI。PROJ63_RWLOCK_READER_PI 同时依赖线程态写者与 rwsem 读者两个开关 |
| include/linux/proj63_thread_rwlock_reader.h 第 23–83 行 | 显式类型按宏选择 rw_semaphore 或 rwlock_t。启用选定读者时，初始化两槽 bank。进入时允许睡眠。跨配置使用需保持可在原生臂运行的临界区约束 |
| joint03/.config | 上述五项均为 y，RT_MUTEXES 和 FUTEX_PI 开启，PREEMPT_RT 与 SCHED_PROXY_EXEC 关闭。debug 与 lockdep 配置详见 [联合短测](README.md) |

**关于 6.18 的三个易混点。** `kernel/locking/rtmutex_common.h` 第 163–168 行的 `RT_MUTEX_FULL_CHAINWALK` 是完整死锁检测的遍历枚举，`RT_MUTEX_MIN_CHAINWALK` 在无需再调整时停止。沿 `rtmutex.c` 的 `rt_mutex_cond_detect_deadlock` 和 `rtmutex_api.c` 第 326 行检查即可。启用 PI 的选项为 RT_MUTEXES，不能把 RT_MUTEX_FULL 当作此处 Kconfig 开关。

Proxy Execution 由 `init/Kconfig` 第 902–910 行的 SCHED_PROXY_EXEC 控制。`kernel/sched/core.c` 第 6557–6726 行跟随阻塞任务的 blocked_on 找 mutex 持有者，用等待方的调度上下文推动持有者。此批客体关闭该项。Futex PI 由 `init/Kconfig` 第 1769–1772 行的 FUTEX_PI 控制，依赖 FUTEX 和 RT_MUTEXES。用户态 futex 的 PI 状态经 `kernel/futex/pi.c` 第 392、1034、1046 行的代理锁初始化、入队与等待接入 rtmutex。联合夹具只调用内核锁接口，没有测用户态 PI futex。

2025 年 proj62 的 PriChain 归档 `74f8f597ff8665265832a959b5d7253a46af9684` 使用 Linux 4.19.325 和独立 RB_MUTEX、RB_RWSEM、RB_RWMUTEX 接口。其首读者取得 wr_lock、末读者释放的流程，在两个任务按不同身份取放时值得核查。这里只引用 `repo/docs/proj63/PriChain对照与指标核验.md` 第 7–19 行的静态对照。没有运行原队客体，无法做同机性能排序。本实现让声明私有锁的读者本人释放，物理读计数承担最终排他判定。

## 读者登记、撤销与锁序

下列伪代码只描述开启两槽、未启动可选辅助线程的常规路径。实际快速取锁和唤醒分支以源码为准。

```text
读者取得物理读权后
    若已有本人槽，增加该槽 depth 并返回
    若实例无槽、上下文不支持或入口已关闭，保留匿名读权
    尝试取得空闲槽的 guard
        在持有 guard 时再次检查读入口
        若关闭，释放 guard 并保留匿名读权
        否则记录本人和 depth，持有 guard 到最后一层释放
    无槽可用时保留匿名读权

写者等待
    先争取门锁，若无读者则尝试直接独占
    移除读偏置，关闭新读者快路径
    仍有物理读者时逐槽等待 guard，取得后即释放
        若可中断等待失败，在门锁 wait_lock 下恢复偏置并释放门锁
    在保护下复核物理计数并尝试写独占，否则继续等待或按取消路径恢复

读者退出
    匿名路径按通常方式释放一次物理读权
    有槽时按本人 depth 判断是否为最后一层
    最后一层在禁抢占段内清除登记、释放 guard、完成物理计数发布
    若合并唤醒分支已发布计数则跳过重复递减，最后恢复抢占
```

依据为 `joint03/rwsem.c` 第 1444–1480、1530–1568、1844–1874、2645–2660 行与 `joint03/rwbase_rt.c` 第 302–338 行。写者可选先访问哪个槽。普通顺序路径不会同时持有两把读者 guard。入口关闭后仍有计数的匿名读者必须退出，写者才能获独占。登记处不会因槽满等待第三把锁。

**F 的反例** 为读者预查开放、写者关门、写者取得槽 0、写者释放槽 0、读者取得槽 0、读者才发布登记。写者已经走过该槽，所需的等待边可能缺失。候选在持有 guard 时复查读入口，此交错下读者保持匿名。该修正处理漏捐赠的登记条件，无法保证每个物理读者都获得捐赠。参见 `team2/model.replay.json` 和 [独立复核](peers.json)。

**rtmutex 内部锁序** 分局部更改与跨层遍历。局部在 wait_lock 下登记等待者和更新持有者的 PI 队列，分别取相关任务的 pi_lock。跨层遍历持 pi_lock 检查任务还在等哪一把锁，取下一把 wait_lock 时使用 trylock。失败则放 pi_lock 重试，并复查原等待关系，避免反序阻塞。检查 `joint03/rtmutex.c` 第 678–856、1205–1304 行。

**取消时**，`remove_waiter` 在 wait_lock 保护下移出等待者，清 pi_blocked_on。若退出者原先位于队首且仍有持有者，则在持有者 pi_lock 下移除捐赠，按剩余队首重新登记并调整优先级。持有者还在等待下层锁时，先释放当前 wait_lock，再沿链调整，回来重取原锁。参见 `joint03/rtmutex.c` 第 1572–1623 行。

慢路径第 1664–1703 行先尝试获锁，之后才检查超时和信号。授予抢先时可以成功返回。可杀等待在 rwsem 局部版本中跳过对正在运行的持有者自旋，经原信号感知的阻塞点重新检查。局部宏在 `joint03/rwsem.c` 第 1418–1422 行包围 rtmutex.c 引入点，影响相应门锁与 guard，并未全局改写普通 mutex。保留 [cancel01 的两次超时目标违例及 cancel02 结果](README.md)。

## 双向跨锁夹具能证明的范围

`joint03/ka3_joint.c` 第 31–117、139–174、203–248 行分别给出角色、持锁、取消和调度设置。协调线程置于客体 CPU 0，低、中、高三线程绑定 CPU 1、2、3，使用 FIFO 10、40、80，对应内核优先级 89、59、19，内核数值越小越紧急。

| 方向 | 高等待中持有的外锁 | 中等待低持有的内锁 | 高取消调用 |
|---|---|---|---|
| MS | outer_m 的 mutex | inner_s 的 rwsem 写门 | mutex_lock_killable |
| SM | outer_s 的 rwsem 写门 | inner_m 的 mutex | down_write_killable |

1. 低先持内锁，中持外锁后等内锁。确认低被提升到 59。高再等外锁，逐边看到中和低的有效优先级均变为 19。
2. 向高发送 SIGKILL，等待高完成。`rc=-4` 是串口格式中的常量，实际返回值在高线程由 `VERIFY(rc == -EINTR)` 检查。中仍持外锁并等内锁，低和中都为 59，外锁已无等待者。
3. 允许低释放内锁。中取内锁并依次释放内、外锁。低回到 89。检查两把锁无 owner、无等待者，rwsem 未锁定，三个角色分别核对自身优先级和 pi_blocked_on。

第 119–138 行的 edge 在单把 wait_lock 下检查持有者、首等待者、等待指针及有效优先级。不同等待边依次观察，未取得所有对象的原子快照。两方向使用不同锁对，避免同一对对象构成人为的 ABBA 次序。未覆盖任意调用者形成的环路。第 175–200 行另验单名线程态读者占槽 0，高持门锁等 guard，解除后恢复。第三匿名读者由独立 GUARD 夹具负责。

## T1–T10 与材料位置

编号来自桌面《任务看板-续推(1).html》的两份报告分析，赛题范围仍以当届题面和正式答复为准。

| 对照 | 看板编号 | 复核证据及限制 |
|---|---|---|
| T1 普通 mutex | 13、14、19 | joint03/ka3_chain_check.c 与 ka3_joint.c 的多捐赠和跨锁撤销。完整 20 对另核 |
| T2 rwsem | 08–10、15、16、18、23 | joint03/ka3_guard.c、team2/model.replay.json、[对照结果](peers.json)。登记上限两名，未给出一般活性证明 |
| T3 rwlock | 01、07、12、19 | repo/docs/proj63/stage3/udf.md、callsites.tsv 和 [调用点核验](README.md)。限显式迁移，部分达成 |
| T4 宏开关 | 04、06、13、21 | 上表的依赖及 joint03/.config。五项同开不能代替全配置矩阵 |
| T5 设计与算法 | 17、29 | 本页伪代码、撤销及反例和 repo/docs/proj63/stage3/model.md |
| T6 构建安装启动 | 06、27 | logs/freeze03.sh、freeze03.log、freeze03.rc、prepare03、joint03/files.sha256。限此环境构建归档及客体启动 |
| T7 原生时延 | 21、22 | 历史 F 的 qualified.md、effects.csv 与 latency.csv。尚无本次联合构建同批原生对照 |
| T8 社区 | 34 | 可选。当前复核无社区投稿、公开合并或外发 |
| T9 跨锁传递 | 10、19、20 | [联合短测](joint.json) 的双向撤销。没有覆盖所有锁类组合和调度方案 |
| T10 实时性 | 22–26 | [取消样本](peers.json) 与 [长稳检查入口](README.md)。保留超目标样本，长稳结果须另核 |

`logs/freeze03.sh` 保存准备、构建与 QEMU 命令，构建参数为 `11111 11 guard chain_check regress joint`。原始短测在 `joint03/joint`。重放时依 [复验入口](README.md) 只读校验，不在已有输出目录重复启动。可选 [排版稿](format/README.md) 有自己的摘要，未进入该构建。
