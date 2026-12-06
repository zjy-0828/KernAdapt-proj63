# 路线 C 阶段一独立代码审查

原 LockCoop 已能把普通内核 mutex 的真实争用接入原有 waiters 和 contended_tasks，并从原调度器的 tick 给仍持有同一把锁的普通 EXT 线程增加预算。Linux 的 rtmutex 继续决定 FIFO 的捐赠和恢复。两个机制现已分别在实际锁、实际线程及实际调用位置对上。本轮没有动态命中过一次与活动 FIFO 捐赠重叠的额外加片候选，因而“守卫在该重叠情形实际拦截了一笔”仍是待验证项。[原 BPF 的接入与调度位置](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) · [适配器](../../src/lockcoop/src/sched_ext/include/scx/lockcoop_mutex_pi.bpf.h)

## 从旧 shadow 到当前候选

旧 shadow 的开关两次启动使用同一内核和 initrd。16 轮 FIFO 均出现 EXT 120 → RT 19 → EXT 120。开臂八条影子记录均能连接同一 mutex 地址、H/L、开始争用、直接 H 捐赠、L 解锁、空 donor 撤销和 H 成为持有者。其 deny=1 由 PI 事件当场计算。调度器中标记的四个候选点全部尝试零次，原操作仍会照常执行。影子仅以进程名选择 H/L，按 TID 保留 64 行历史，候选查询只传 owner TID。同人多锁、TID 重用和超过 64 条记录时，不能由这套原型断言当前锁上的实际决策。旧 shadow 的 loader SHA-256 为 7a1de4886cc9d598a0d515defbdd77976e6f9576b1f59c9a3923d1845912c03d。[旧 shadow 归档](../../evidence/proj63/2026-12-07-route-stage1/prior-shadow.tar.gz)

审查的产品提交为 a6b49a0，证据提交为 48a86dd。冻结 loader 的 SHA-256 为 8a0fbabea3ecca7ff6aee80e4afcfdc1df3c5490de2d795985305bcc0b7fc8cc。公开 mutex_lock() 入口登记本次请求的锁地址，等待事件的后端地址和标记须与该布局吻合。原生路径清除 owner 指针的三种标记，只接纳 MUTEX 慢等标记，排除乐观自旋。PI 路径用 CO-RE 解析 rtmutex 偏移，清除其 owner 的 waiter 位。首次合格等待进入 LockCoop 原有 add_waiter()。同一任务、同一锁、同一持有者的重复 begin 会折叠。真实争用开始早于最终挂树和睡眠，以下实验另用任务状态及获锁返回交叉核对。[公开接口与原 waiter 维护](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) · [争用标记与后端解析](../../src/lockcoop/src/sched_ext/include/scx/lockcoop_mutex_pi.bpf.h)

| 审查中发现的问题 | 冻结版本的处理及验证 |
|---|---|
| 同人可以持有多把锁。只核对 TID 或 sched_pi_setprio 事件，无法确定发生捐赠的对象。 | 核对公开锁键、后端地址、owner 和 donor 的 TID 与出生时间、donor 当前所挂 rt_mutex_waiter 的 task、lock，以及后端的实时持有者。候选还核对 live pi_top_task 和匹配的已观测捐赠。 |
| RT 权限、同锁捐赠和普通策略加片在旧 shadow 混成一个计数。 | 同锁捐赠、撤销、同锁跳过、已属 RT/DL 的通用跳过及实际片额变化分别导出。对正常 kernel mutex 候选在加片前再核物理 owner，过期则拒绝。预算路径先判断再扣 task、lock、cgroup 份额，跳过时也不增加成功计数。 |
| 旧原型遗漏非 short profile 的 running 加片。 | 源码现覆盖 running、enqueue、dispatch 以及 tick 的有限/无限两条加片分支。四个已加载的 struct_ops 均从内核实际程序信息查到同一组等待和 PI 历史 map。普通锁正控实际命中的位置是 tick。当前 urgent dispatch slot 由原 futex 路径产生，开启适配后其提前搬运还会核对原始 cause。 |
| 早期两份串口各有一条 END 或 SLICE 被加载器的退出消息切断。 | 确认原始字节及唯一插入点，单独保留先导。正式客体分别收集 stdout、stderr。18 份正式串口的事件行均可整行严格解析，六个追踪启动的 ring 丢失和显式映射更新失败均为零。 |
| 原判定器允许一个正控启动删光全部实际动作，或将该正控的后端地址改为 0xabcd。 | 两个反例更改串口后重新计算 SHA，在内存中执行与正式数据相同的判定。修复后原串口仍接受，两种变异分别因每轮缺少实际动作、物理后端或标记不符而被拒绝。 |

普通 mutex 解锁时按确切锁键撤销原调度器的持有者状态，也覆盖在加载前已持锁、原 owner 缓存缺失的情形。登记的边指向首次实际观察到的持有者。旧持有者交锁后，剩余等待者不会为同一次调用自动再次上报 begin。本实现不承诺枚举每次所有权交接、所有链式捐赠或等优 donor 替换。两张 LRU 表各容纳 4,096 项，驱逐可以减少可观测覆盖。实时 owner、等待节点和出生时间检查限制陈旧记录的使用，内核 PI 本身不依赖这些 BPF 表。[锁状态与回收](../../src/lockcoop/src/sched_ext/include/scx/lockcoop_mutex_pi.bpf.h)

## 控件与证据

--mutex-pi 为独立的运行时开关，--mutex-pi-trace 同时打开适配与事件导出。单独启用适配时，当前加载器为没有显式指定的同步 profile 选择 futex，并加入公共 mutex 探针。指定 full 则保留该 profile 对其他探针的要求。正式实验显式选择 futex 和 short，并运行 full switch。另一个仅传 --mutex-pi 的客体成功挂载并回显 futex，记录了八次捐赠和八次撤销。[隐式 profile 的串口和实际命令](../../evidence/proj63/2026-12-07-route-stage1/implicit-profile/)内核的 CONFIG_PROJ63_MUTEX_PI 仍是独立因素。对于非追踪状态下 ringbuf 的大小，核对了实际链接的 libbpf，其 setter 会按运行内核页长对齐。冻结工具还显式读取页长，早期关于 4,096 字节必然导致 ARM64 加载失败的判断已撤回。[加载器](../../src/lockcoop/src/sched_ext/scx_lockcoop.c) · [客体入口](../../tests/proj63/route-stage1/guest-init)

两批包括 18 次独立冷启动，串口 SHA 均不同。主体矩阵覆盖两个镜像与关、开、开且导出三种运行状态，每格两次。额外六次比较的有效 .config 全集只相差 CONFIG_PROJ63_MUTEX_PI，每格一次。两批使用同一加载器与 initrd。已逐个核对 62 项归档 SHA-256、18 份元数据与已打包 initrd 的摘要，并独立重放八类故障样本，全部被拒绝。额外批 freeze 的 purpose 沿用了主体模板文字，实际次数按六项 plans 与 repetitions=1 计算。两批共完成 144 轮 FIFO 夹具和 72 轮普通 EXT 夹具，432 笔普通等待者请求都获得锁并退出。[主体原始串口](../../evidence/proj63/2026-12-07-route-stage1/matrix/) · [单变量原始串口](../../evidence/proj63/2026-12-07-route-stage1/single-variable/)

开启内核 mutex PI 的 72/72 轮 FIFO 夹具均测到 L 从 EXT 120 进入 RT 19，再恢复 EXT 120。原生 72/72 轮均为 EXT 120。三个启用 PI 并导出事件的客体共有 24 条严格捐赠链，逐条核对了 H 的请求时刻、同锁等待、真实 donor、L 解锁、撤销和 H 成为该锁的持有者。其余仅开适配的三个 PI 客体各记录八次捐赠及八次撤销。关适配时内核仍可完成上述继承。开适配的全部客体中，同锁额外加片被拒计数和通用 RT 类拒绝计数均为零。

下表只计普通 EXT 夹具。每笔加片都处于打印的 subject 和同一持有者的 held 至 work_end 窗口，至少一位该锁实际等待者已报 WAIT 且尚未 END。六个追踪启动中，144 位普通等待者的 WAIT、END、GOT 均在同一物理后端，并用真实返回 owner 等于该等待者 TID 复核。820 笔动作均来自已加载调度器的 tick，每笔实际净增 500,000 ns。[持锁者、工作与取样](../../tests/proj63/route-mutex-action/fixture.c) · [判定器](../../tests/proj63/route-stage1/audit.py)

| 冻结批次与镜像 | 追踪冷启动 | 普通试验 | 实际动作 | 至少四位已报 WAIT 且尚未 END 时的动作 |
|---|---:|---:|---:|---:|
| 主体，原生 | 2 | 8 | 27 | 23 |
| 主体，组合 PI 镜像 | 2 | 8 | 519 | 515 |
| 单变量，原生 | 1 | 4 | 13 | 10 |
| 单变量，仅 mutex PI | 1 | 4 | 261 | 259 |

原生和 PI 后端可观察到合格等待的起点不同，原生会先尝试乐观自旋。加片次数随可观察时间与执行中的 tick 数而变。12 个追踪的带同核竞争者试验中，只有 3 轮的竞争者实际在持锁工作结束前开始执行。这批有界试验支持同锁输入、动作生效和严格 PI 的验证，吞吐、公平、应用远尾、ARM64 或 PREEMPT_RT 的端到端收益仍需相应对照。实际动态证据还没有覆盖运行时拒绝一次同锁重复加片、跨所有者完整传递、DL 或全部 mutex API 家族。[旧同平台的应用性能与远尾对照](技术路线复审-独立审查.md) · [故障注入判定](../../tests/proj63/route-stage1/check-negative.py)
