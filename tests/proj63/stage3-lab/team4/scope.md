# 第 4 组 · 宏开关、ww_mutex、读者配对与容量

2026-12-20 北京时间，Zhou / WSL2 Ubuntu 22.04，Linux 6.18 x86-64、非 PREEMPT_RT。Windows 首次只读记录 05:15:37，WSL 核查 05:16:19，独立目录建立 05:16:51。Codex 辅助编写与离线核查，运行由主控统一调度。下文源码定位以 `~/ka-stage3-1220/candidate/linux` 为根，摘要见 `sources.sha256`。本轮实际结果见同目录 `report.md` 和 `audit.json`。脚本未更改公共锁语义。

## #13 和 #14 运行判据

项目位按 MUTEX_PI、RWSEM_PI、RWSEM_READER_PI、RWLOCK_PI、RWLOCK_READER_PI 排列，名称均省去 CONFIG_PROJ63_。D 和 H 分别为 DEBUG_LOCK_ALLOC、DETECT_HUNG_TASK_BLOCKER。以 olddefconfig 后保存的 .config、System.map、Module.symvers 和客体 START 行复核每一组。VM_TEST 和非本组夹具无须参与。目标是看板指定的七组开关与四种 D/H 的交叉，合计 28 个配置。#14 只计其中 11111 对 01111 的四对。

| 配置 | 由 11111 起改变的开关 | 依赖与适用边界 |
|---|---|---|
| 11111 | 全开 | 普通 mutex、rwsem 写者、选中读者及显式线程态读写锁 |
| 01111 | 关 mutex PI | 可单关，保留 rwsem 与显式线程态路径 |
| 10000 | 关 rwsem PI | 同时失去普通读者、线程态写者和线程态读者依赖 |
| 11010 | 关 rwsem 读者 PI | 线程态读者也必须关，两个写者后端保留 |
| 11100 | 关显式线程态写者 PI | 显式线程态读者随之关闭 |
| 11110 | 关显式线程态读者 PI | 仅该位改变 |
| 00000 | 全关 | 回到原生 mutex、rwsem 和显式接口的自旋后端 |

依据 `kernel/Kconfig.locks` 第 263–314 行，第三位与第四位均依赖第二位，第五位依赖第三和第四位。因此 10111、11011、11101 无法保持请求值。五位理论上共 12 个可达向量，另有 01000、01010、01100、01110、11000 五种复合开关未列入上述七组，不能把 28 组称作全部 48 组组合穷举。D/H 为 11 时要求 PROVE_LOCKING、DEBUG_RWSEMS、DEBUG_WW_MUTEX_SLOWPATH。10 只开锁分配调试及相关选项，01 开阻塞对象与 mutex、rtmutex、rwsem 基本调试，00 关上述调试。D=1 还会选择 LOCKDEP 和 DEBUG_MUTEXES 等，见 `lib/Kconfig.debug` 第 1366–1378、1493–1499 行。

- D=1 时普通 mutex 入口展开到 `mutex_lock_nested` 等导出。D=0 时 nested 调用折叠到普通入口。见 `include/linux/mutex.h` 第 161–195 行。故两类调用不代表始终存在两个不同的内核函数。仅当 MUTEX_PI=y 且 D=0 时要求 `proj63_mutex_lock_slowpath` 本地符号，见 `kernel/locking/rtmutex_api.c` 第 634–650 行。该内部符号不要求导出。
- H=1 的锁地址低位编码为 mutex 0、读 rwsem 2、写 rwsem 3。mutex 三种等待均登记，rwsem 仅不可中断等待登记，见 `kernel/locking/mutex.c` 第 194、210 行和 `rwsem.c` 第 1070、1156、2211、2258 行。H=0 时 `include/linux/hung_task.h` 的写入与清除为空操作，夹具读取函数返回 0。该组只证明关宏配置可运行且没有伪报记录，不据常零值宣称探测了运行期内存写入。
- 4 vCPU，每个成功正例含普通与 nested 两路、mutex 和 rwsem 读写三种对象，每路 100 轮阻塞后交接，共 600。另有 600 次 killable 和 300 次 interruptible 取消，共 900。读取请求、等待者入队、持有期间捐赠、信号撤销、唤醒、退出和再次获取由内核逐轮断言。串口每种路径只记汇总与末次快照。显式线程态读者和写者各另做 100 轮等待。该组不证明 IRQ 或 BH 原生自旋锁可睡眠。
- #14 每个目标配置分别建立 Wound-Wait 和 Wait-Die 两种真实争用，年轻上下文必须退回 -EDEADLK，撤掉原锁后慢路径先取冲突锁，再尝试另一把并恢复。各 1,000 轮。原生 Wound-Wait 的老上下文在调试注入下可额外重试，单独计数。外部模块每个配置在空模块目录中重编，重新生成含该 .ko 的 initramfs，核对导入、模块和内建类型大小、加载、静态及动态锁、try、interruptible、killable、IO、ww 和 -EALREADY、卸载。每项各 1,000 轮。没有跨配置直接复用模块的二进制兼容承诺。
- 乐观自旋的编译前提为 SMP 和 ARCH_SUPPORTS_ATOMIC_RMW，见 `kernel/Kconfig.locks` 第 227–237 行。原生 mutex 的未排队线程先过 OSQ，owner 不在 CPU 或需重新调度就停止，ww 还会检查已有上下文、队列和排位，见 `kernel/locking/mutex.c` 第 281–366、429–465 行。PI 后端使用 rtmutex，队首经校验才可跟随运行中的 owner，失去队首或需要调度时结束，特定短暂失配可在 wait_lock 下重试，见 `rtmutex.c` 第 1482–1539、1685–1702 行。局部 rwsem 的 killable 等待另走信号可见的睡眠分支。START 中 spin=1 只说明配置项启用，未计量各后端实际自旋次数、时长或性能变化。

## #16 接口配对与实例边界

普通选中 rwsem 仅在发布前绑定到专属 bank。配对以获取成功为前提，失败后不执行释放。检查 `include/linux/rwsem.h` 第 413–421、454–484 行及 `kernel/locking/rwsem.c` 第 1444–1480、1530–1564、2541–2592、2640–2670、2735–2755 行。

| 两槽接口操作 | 允许释放 | 核验点 |
|---|---|---|
| down_read、down_read_killable、down_read_interruptible | 同任务 up_read | 选中且开闸有空位时登记，失败无引用，首层 depth=1，释放后 0 |
| 持有 sem 时 down_read_nested(inner, 1) | 先 up_read(inner) 再 up_read(sem) | 两把锁分别维护槽与深度，内层退出不撤销外层 |
| down_write 后 downgrade_write | 同任务 up_read | 变为读者，检查归还与清理 |
| down_read_trylock 成功 | 本组同任务 up_read | 匿名且物理计数增加，不能与同一对象的普通读重叠 |
| down_read_non_owner | 成功交接后另一个任务 up_read_non_owner | 保留匿名物理引用，禁用普通释放配对 |
| 第三位普通读者或关闸时未发布者 | 同任务 up_read | 满槽合法，该任务无 guard 捐赠，仍计入排他 |
| 显式 proj63_thread_rwlock_reader | 同任务同接口对应解锁 | 无 try、non-owner 和递归接口，临界区不睡眠，测试仅覆盖基本等待 |

`proj63_reader_acquired` 对已登记的同任务有 depth++ 分支。该分支发生在成功取得物理读引用之后，不能保证同锁重入安全，写者可能已关闸。嵌套子类只为不同实例间的合法顺序服务。try-read 和登记读混在同一把锁时，普通 up_read 无操作票据，无法区分它正在撤销哪次读。正例只检验两实例各自 1→0 与槽回收，不承诺同锁 2→1→0，也没有主动触发会破坏锁状态的错误解锁。

负例在单独的 `ka_config=negative` 客体先执行夹具票据检查。普通读混 try 和反序混用各返回 -EINVAL，同实例递归 -EDEADLK，错对象 -EXDEV，错任务 -EPERM，将普通读按 non-owner 释放或反向使用 -EINVAL，重复释放 -ENOENT。实际解锁只走正确配对。八项均是夹具诊断，公共 void 解锁接口没有这组 errno。串口畸变测试另计，不作为运行中非法调用的实测次数。

## #18 两槽与历史三槽

| 情形 | 私有 reader-group 三槽 | 正式两槽选中 rwsem |
|---|---|---|
| 同任务已持有 | 私有入口拒绝 -EDEADLK | 夹具拒绝，不保证公共接口能拒绝 |
| 读者容量 | 第三人 L 占据第三槽后，第四人返回 -ENOSPC | A、B 已登记后，第三人 C 匿名加入，物理读计数为 3 |
| 等待与退出 | cancel_first 场景中写者先取消，L 进入，R1、R2、L 依次退出，随后写者重试 | 本轮夹具规定 W 等 A → A 退 → W 等 B → B 退 → 仅 C 挡写 → C 退 → W 进入。物理读数 3→2→1→0，C 保持基础优先级 |
| 边界 | 仅私有头文件的接口，开关为 PROJ63_READER_GROUP_PI | 普通读引用一直负责排他，guard 只服务已登记任务的顺序捐赠 |

离线复核 `evidence/proj63/2026-12-06-reader-group-pi` 和 `…-recheck`。两批各 20 份 TCG 双核冷启动串口，逐份校验归档、配置、启动指令、退出码、串口身份和三场景顺序，调用历史 judge 的事件及快照判据。每批 60/60 场景，满槽 -ENOSPC 20 次，递归 -EDEADLK 180 次，重复或外来释放 -EPERM 300 次，写取消 -EINTR 40 次。共 40 份无重复串口，两批使用相同的历史镜像摘要，每批另拒绝 6 份内存中篡改的事件或快照。详见 `history.json`。本轮没有新开三槽客体。未移植 PriChain 首读者获取、末读者释放的方案，沿用仓内 `docs/proj63/PriChain对照与指标核验.md` 所记的逐任务 owner 差异。

### 另外两个真实 rwsem

调用点在 `sites.tsv`，均为 Linux 6.18 静态核查。两者未切换实现、未在本轮调试客体中启用，也无捐赠或收益数据。

1. **KSMBD 的 shares_table_lock 可进入下一轮功能核验。** `fs/smb/server/mgmt/share_config.c` 第 24 行为文件域单例。唯一读区 231–235 行仅做哈希比较与非零引用递增，命中和未命中均在原任务释放。未命中后 239 行才发起新请求。删除在 58–60 行，插入或复查在 209–219 行，均在同一函数内写配对。树连接入口在 `mgmt/tree_connect.c` 第 30、65–66 行，先删后重查。没有读中升级、try、non-owner 或同锁递归的直接调用。需要补查 216 行去重时 kill_share 下的 path_put 和外层锁序，按配置重编模块并核查生命周期。SMB_SERVER 依赖 INET、MULTIUSER、FILE_LOCKING，本矩阵关闭 MULTIUSER 与 FILE_LOCKING。没有据此推荐默认启用。
2. **ADFS 的 adfs_dir_rwsem 本轮排除。** `fs/adfs/dir.c` 第 15 行为跨目录的文件域单例。遍历在 246 行取读，265 或 270 行释放。查找在 357 行取读，378 或 383 行释放。写路径由 `inode.c` 第 374 行进入，287 行获取，299 或 320 行释放。直接配对成立，但目录读路径可能经过第 128 行 sb_bread 并在持锁中执行目录回调。第 252、262 行以及 `include/linux/fs.h` 第 3988–3997 行表明回调需要额外审查，尚不能排除外层依赖与重入。调试镜像关闭 BLOCK，且写路径还要求 ADFS_FS_RW。这些是暂缓接入的依据，不据此断定存在实际死锁。

## 复核与续跑

主控在仓库根目录、持有 host-heavy.lock 的 fd9 时运行 `bash "$S/team4/matrix.sh" 唯一批名 11111-11`。通过后可指定余下若干组或 `rest`，后者按原计划跳过首组。全量使用 `all`。可指定 KA_OBJ 增量编译。避免在同批启动及构建期间改动受摘要保护的夹具、stage.sh 或 wwmodule。旧选项 `reuse` 仅用于首版 cfg02 的历史诊断，夹具已修订后必须重建。每组若出现构建、运行或检查失败，该批停止并保留现场，续跑使用新批名。建议按下列命令只读复核，不启动客体。

```bash
S="$HOME/ka-stage3-1220"
cd "$S/team4"
set -o pipefail
(cd "$S/candidate/linux" && sha256sum -c "$S/team4/sources.sha256")
python3 -IB history.py "$S/repo" | cmp - history.json
python3 -IB audit.py "$S" --complete
```

`audit.py` 读取已完成组的清单、.config、映射、导出、模块及客体输出，重算 configcheck 并验证绑核、模块未解析符号和四对设置差异。旧夹具通过组单列，不计入当前配置。缺项时 `--complete` 返回非零，去掉该选项可检查已完成子集。完整启动、运行错误、可量化性能与目标板结论分别记录。
