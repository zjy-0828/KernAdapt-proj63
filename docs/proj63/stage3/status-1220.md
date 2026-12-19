# 第三阶段现场核对与 #07 功能适配判断

2026-12-20 · Zhou · WSL2 Ubuntu 22.04 · Linux 6.18 x86-64 非 RT · Codex 辅助分析，待队员复核

**结论**　第三阶段已启动。UDF 的 `struct udf_sb_info::s_cred_lock` 可以进入独立的功能验证。保留默认原生锁，候选仅对一个明确选择的实例类型成组切换。#07 的静态筛选与 #12 的真实运行分开记录。当前没有 UDF 迁移通过、时延改善或通用 IRQ/BH 读者继承的结论。

## 现场快照

北京时间 04:16 只读核对。GitHub 连接器先前确认研究分支与给定基线相同。新旧两处本地 HEAD 均为 `881153f82d51a4c455d7b02554b9ceb677e290b1`。

| 核对项 | 现场结果 |
|---|---|
| 原检出 | `~/ka-coop-1218/repo`，`research/ka-cooperation-1218`，干净 |
| 第三阶段 | `~/ka-stage3-1220/repo`，`research/ka-stage3-1220`。通过 `git clone --no-hardlinks` 建立，独立 .git 和工作树。该快照时新文件未提交 |
| 首批子智能体 | 已启动 3 名 GPT-6.3 Astra Max，分担 #07/#12 调用点、#08/#17 模型、#09/#10/#15 夹具。主会话负责构建与客体 |
| 宿主状态 | 当时未发现活动的项目构建、QEMU 客体、ka3 服务或项目锁占用。WSL 启动 ID 为 `6fada774-f4e1-4998-bd49-74787d68d76d` |
| 目录 | 下列相对位置均在 `~/ka-stage3-1220/` 下。构建树 `lab/linux`，对象 `dbg`，调度记录 `logs`，基线诊断 `f01`，候选诊断 `c01` |

`base01`、`late02`、`claim01` 的 .rc 均为 0，末次结束时间 04:11:43。早期 `late01.sh` 在生成 initramfs 列表时截断，未提交到 systemd、无返回码，未启动客体。三个已启动作业的日志与每次客体目录的 result.json、qmp.jsonl、serial.log 可交叉核查。五份 QMP 都报告 KVM 启用，退出码均为 0。

| 诊断镜像 | 实际证据 | 结论边界 |
|---|---|---|
| `f01` · `3324e8bf79b9…` | `late-4`、`late-6`，每靴 5 个注入点，每点 1,000 轮。点 2 和 3 分别强制读者在判闸后、占槽前暂停，等写者扫完再恢复。两靴合计 4,000 次晚发布 | 持有物理读引用时写者没有越权进入。基线的 ok 表示成功复现预期反例 |
| `c01` · `75b2453fe53d…` | 同样 10,000 轮，晚发布为 0。其中 6,000 轮匿名挡写，4,000 轮已占槽并观察到继承。另有 `regress` 一靴通过 GUARD、CHAIN、CHECK | 候选在 guard 内重读准入，已关闸时释放 guard 并保留物理读引用。不能把匿名读者计为已获捐赠。结果仅对应受控交错 |
| #07 可复用部分 | `c01/regress/serial.log` 记录原生读写、抢占、irqsave、BH 及恢复检查。独立线程态夹具两读者基准优先级为 79 和 74，捐赠优先级为 24，最终分别恢复 | 夹具对象与 UDF 实例分列。#10 的新增 cancel.c 尚未构建或运行，现有 GUARD 结果无法替代运行读者下的完整取消验证 |

## #07 要保留的接口与语义

完成现场核对后，另外 3 名 GPT-6.3 Astra Max 分别复核 #07 配置及模块、既有时延适用范围、外层锁及字段边界。六项职责分批执行，同时最多 3 名子智能体。专项分析仅增补资料，没有重启测试。

历史扫描覆盖 57,555 个文件和 3,919 个表达式，包含 1,986 个 IRQ/BH 排除项、766 个上下文待核项。沿用历史清单，对 7 组具名引用和 UDF 调用链复核。范围详见[调用点审计](callsites.md)与[逐行台账](callsites.tsv)。UDF 的 6 处直接引用包含声明、初始化和两对读写，不能把这个数量理解为 6 个独立对象。

| 接口 | 可以承担的功能 | 使用限制 |
|---|---|---|
| 非 RT 原生 `rwlock_t` | 保持已有的自旋、禁止抢占和 IRQ/BH 变体语义 | 原子上下文、未知调用者、同一对象混用不同上下文时保留原实现 |
| `struct proj63_thread_rwlock` | 显式线程态基本型。PI 开启后跟踪写持有者 | 不登记共享读者，不承担写者向双读者依次捐赠的场景 |
| `struct proj63_thread_rwlock_reader` | UDF 首选。PI 关闭走原生后端，开启可带两个登记槽。已登记读者依次接受捐赠 | 两种构建的获取点都要求可睡眠。临界区短且不可睡眠，同任务释放，不能递归、嵌套该接口、复制活锁或混用底层接口。第三读者及与关闸重叠者可匿名，仍挡写 |

六处映射以原 F 行号为准。类型名见 `include/linux/proj63_thread_rwlock_reader.h:23–30`，初始化和四种操作见 47–107 行。

| 位置 | 当前操作 | 待选适配 |
|---|---|---|
| fs/udf/udf_sb.h:136 | rwlock_t | struct proj63_thread_rwlock_reader |
| fs/udf/super.c:2180 | rwlock_init | proj63_thread_rwlock_reader_init |
| fs/udf/inode.c:1491、1517 | read_lock、read_unlock | proj63_thread_reader_read_lock、proj63_thread_reader_read_unlock |
| fs/udf/super.c:663、670 | write_lock、write_unlock | proj63_thread_reader_write_lock、proj63_thread_reader_write_unlock |

**读路径**　普通目录查找、导出回调、挂载根 inode、隐藏 inode 和元数据镜像回退汇入 `__udf_iget`。缓存命中通常直接返回。新 inode 的 FE/EFE 路径先执行允许阻塞的 `iget_locked` 与内存分配，相关自旋锁已释放。持锁区读取 UID、GID、权限标志、文件和目录模式及 umask。权限换算没有 I/O 或二次取锁。链接数错误检查在解锁后。仅反复 stat 已缓存的同一文件不足以证明读端执行。

**写路径**　普通 remount 和 fsconfig 重配置经 VFS 的 `s_umount` 写侧进入 `udf_reconfigure`。紧急重挂载由工作队列执行。拒绝不兼容的读写切换和 `sync_filesystem` 均在持锁前。持锁区只有六项赋值，LVID 更新在解锁后。同一超级块的两次正常重配置可能已经在上层串行，必须核对等待发生在哪一把锁。

**范围边界**　`fs/udf/ialloc.c:80–83`、`file.c:224–231`、`super.c:239–251,400–413` 分别有新建 inode、修改属性、初始化和显示挂载参数时的同字段访问，没有取得这把锁。回写路径 `fs/udf/inode.c:1768–1776` 还会单独读取 UID/GID 相关标志。传统重挂载在 `fs/namespace.c:3255` 创建上下文，到 3267 行才拿到 `s_umount`。适配只沿用现有临界区，不据此推断其他路径的同步情况或所有字段具有统一快照保证。

### 配置与回归隔离

候选开关只出现在仓外差分。下表省略 `CONFIG_PROJ63_` 前缀。四组均保留 `RWSEM_PI=y`、`RWSEM_READER_PI=y`，并保持其他输入一致。

| UDF_CRED_RWLOCK | RWLOCK_PI | RWLOCK_READER_PI | 用来回答的问题 |
|---|---|---|---|
| n | y | y | 项目 PI 可用时，未选中 UDF 是否保持原路径 |
| y | n | n | 显式接口使用自旋后端时，读写配对和权限结果是否一致 |
| y | y | n | 写者 PI 与进展控制开启时，匿名读者能否持续挡写 |
| y | y | y | 实际登记与捐赠顺序是否正确，槽满及关闸时匿名排他是否成立 |

`lab/linux` 目前含 #08 的测试钩子。`kernel/locking/Makefile:48` 直接编入 ka3_late.o，该夹具使用 bank.slots。若另做底层宏全关配置，需从不含这些诊断钩子的 F 开始，避免把夹具依赖误判为 UDF 缺陷。本轮没有重用或变更已完成实验。

**模块兼容。** UDF 内部结构大小会随开关变化。内建版本和模块都需用同一份有效配置重编全部相关对象。按 `kernel/locking/rwsem.c` 与 `rtmutex_api.c:56–60`，读者槽初始化、rwsem 四个操作、`__init_rwsem` 及 `rt_mutex_base_init` 有源码导出。若 `UDF_FS=m` 且 `CRC_ITU_T=m`，应让客体同时具备 crc-itu-t.ko 和 udf.ko。尚无本候选 modpost 或加载记录。

**代价边界。** [历史计时检验](../../../evidence/proj63/2026-12-16-latency/acceptance/qualified.md#L189-L194)中，480 万次递推的双读者场景，按同一区组内写者等待 P99 的相对变化取中位数，无干扰时缩短 0.88%（7/12 组改善），双侧干扰时延长 95.91%（0/12 组改善）。这两项只刻画旧版测试负载。UDF 需拆开统计取锁等待、持锁时间、冷 inode 装入、重配置总用时和后台吞吐，另记缓存命中、块 I/O、`s_umount` 与 `sync_filesystem`。没有同实例竞争记录时只报告功能，不能归因于 PI。

## 进入 #12 前的检查表

1. **独立配置。** 两份调试镜像的 .config 第 730 行都关闭 BLOCK。UDF 的 Kconfig 在 `fs/Kconfig:141–148` 受 BLOCK 约束。需另外准备 BLOCK、UDF_FS 和实际客体块设备。若经 Virtio PCI 挂盘，核查 BLK_DEV、PCI、VIRTIO_MENU、VIRTIO_PCI、VIRTIO_BLK 生效。只在隔离客体挂载测试介质。
2. **权限可观测。** 两份配置第 192 行都关闭 MULTIUSER。按 `include/linux/uidgid.h:25–45,139–157`，该模式下取出的 UID/GID 为零。比较两组非零挂载凭据时启用 MULTIUSER，并同时检查 mode、dmode 和 umask。先取未缓存文件 A，再重挂载并取未缓存文件 B，记录权限元组、对象地址和实际持锁区命中。保留非法参数拒绝、只读重挂载和卸载后的结果。
3. **分清开关。** 待选差分 `~/ka-stage3-1220/udf-cred-stage3.patch` 当前独立存放，未应用。默认关闭 PROJ63_UDF_CRED_RWLOCK 时 UDF 保留原路径。显式选用时先以 RWLOCK_PI 关验证自旋后端，再以 RWLOCK_PI 开验证写者，最后打开 RWLOCK_READER_PI 验证双读者。后两者分别要求 RWSEM_PI 和额外的 RWSEM_READER_PI。以上 PI 名称都带 CONFIG_PROJ63_ 前缀。构建核对最终 .config、内核与模块是否同版、关联符号以及初始和退出状态。
4. **分别验收。** #12 原定关、开各 20 靴尚未执行。读等写、写等双读以同实例真实等待和有效优先级恢复判定。写等写区分 VFS 与对象等待。显式接口当前没有 try 和可取消操作，UDF 原调用点也没有这两种入口。底层 rwsem 用例单列，禁止为凑覆盖直接访问 backend。不得将未触达的行标为通过。
5. **回退和停止条件。** 若发现原子上下文、混合 API、锁序冲突、跨任务释放、权限异常或意外 lockdep 报告，保留串口及失败配置，撤出该候选。关闭候选开关并按同版配置重编全部 UDF 对象即可回到原生路径。不得在线切换活动实例。

本页只记录已发生的工作与后续验收条件。两份镜像和关联源码均已通过各自 files.sha256 复核。UDF 待选差分通过试应用，完整 checkpatch 仍报告缺少 Signed-off-by，保留未署名状态。当前核对没有重启实验、修改旧工作树、提交或推送。
