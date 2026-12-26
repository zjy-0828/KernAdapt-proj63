# 同锁 PI 与 LockCoop 协同设计及阶段验证

## 可达性先验

赛题相关的是内核锁传递与撤销。协同开关及其消融是项目自行提出的实验。已有 [PriChain 对照](../PriChain对照与指标核验.md)的版本和计时口径没有迁移到这里。沿用 [冻结 F](environment.md) 的 6.18 真实 mutex，唯一新增调用者位于隔离客体 `kernel/ka`，由 `tests/proj63/kernadapt-cooperation/kernel.sh` 拷入。沿用 `tests/proj63/latency16` 的工作、计时和多线程检查思路。夹具、运行及复算的分工和工具参与见[团队确认页](../../AI辅助开发说明.md)。

`same_lock.c` 的 L 在 A 内等一次 completion，使可观察状态保持到协调线程查完。H 用 FIFO80、D 用 FIFO50，它们都是应用请求者。这里没有辅助线程。X 先在 CPU2 起步再放宽掩码，普通 `mutex_lock`。M 与 L 竞争 CPU1。全部切换发生在 6 vCPU，EXT 由在线 LockCoop 提供，K0 的普通线程属于 FAIR。`ka_edge` 在对应后端的 wait_lock 下核对等待树节点和当前 owner。协调线程要求实际睡眠，单独采集的 sched_switch 提供首跑时刻。事件中的前后优先级来自 Linux，数值越小优先级越高。`ka_restored` 在每名线程上确认最终无捐赠、无被阻塞节点，并检查锁互斥和热数据。完成量是固定算术迭代次数，协调线程安排的等待时间不代表业务工作。

| kind | 过程 | 验收要求 |
|---|---|---|
|1|H 等 A，随后 X 等 A，撤 H|L 从 19 回到 120，X 仍在 A|
|2|H 等 B，X 持 B 等 A，正常交接|X、L 同为 19，H 成功，X 在 RT 首跑|
|3|同链撤 H|X、L 均从 19 回到 120|
|4|H 和 D 一起等 B|撤 H 保留 49，撤 D 回到 120|
|5|只有 X 等 A|不出现有效提优|
|6|只有 H 等 A 后撤销|无剩余等待者|

[第一批原始记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/fixtures/) 中 `m00` 为 K0 五轮。`m01–06` 采用继承版 base，三次 (`02/05/06`) 的串口行交织导致在线回执被拒，整组不采用。PID 1 在 printk 和终端写入之间增加 40 ms 排空时间，仅在夹具之外。`m11–16` 六个冷启动各六轮均通过。解包后在仓库根目录运行 `python3 -B tests/proj63/kernadapt-cooperation/raw.py /解包目录/m1?`，可从小端 64 位记录重查状态、时间顺序、首跑和掩码。这批只证明可达性，未启用本轮独立动作开关。

## 同一份 LockCoop 上的动作与证据

只有实验构建 `-DLOCKCOOP_KA_LAB` 加上客体显式 `LOCKCOOP_KA=K1…K5` 才启用。Linux 6.18 的 F 分支提供 `proj63_mutex_lock_slowpath` 和 `__mutex_rt_init`。原始候选沿用公开成功返回时的 `lock_owners` 和失败快路径后的查表方式，另存这次持锁者的出生时间。PI 探针用 `lockcoop_mutex_pi.bpf.h` 的实际 backend、contention_begin、可中断调用表、sched_pi_setprio 和返回路径。旧适配器原先在 contention_begin 就写入压力，这时 Linux 还没有完成入树。实验中先留作候选，等真实 sched_switch 挂起时，由 `lockcoop_ka.bpf.h:ka_block` 核对普通公开调用、后端 owner、阻塞节点、双向 TID 与 start_boottime 后，才复用 `add_waiter` 和 `refresh_anchor`。可中断请求只作独立诊断。`ka_slow` 保留原作查表途径，PI 补充只在原作没有对应候选时生效。K5 始终关闭补充，仍核验实时阻塞与优先级。K5 是移植到同一 F 的受控对照，不能当作 c69ae749 原版。

预算前还要过 `lc_skip_slice` 和 `ka_live`，要求 owner 仍有同一代际、同一对象的普通 top waiter。使用原 `boost_owner_on_run`、`lockcoop_tick`、`boost_budget_allowed` 和 `apply_owner_boost_budget`，每次默认申请 1.8 ms，基础 20 ms，最多额外 4 ms，100 ms 令牌桶上限依次 20/40/40%，保留 5 ms 连续服务检查。授权延长可用 slice，任务会提前睡眠、释放或被抢占，授权量不得记成实际 CPU 收益。`ka_stage` 在预算后核验，提交后用原 `LC_PI_SLICE` 交叉核实。`lockcoop_select_cpu` 先清除等待，再校验身份、代际、时效和在线允许集合；默认路径仍由原调度器处理。`nest_plan` 在调用之前，`nest_dsq` 在发出 void DSQ 插入调用之后，是否首跑及获锁仍看内核独立记录。固定的六个 CPU 与启动期公布的两个对象是此原型边界。

保留 `boost_enabled`、`nest_enabled` 和非 sensor 路径，避免 `lockcoop_stopping` 旁路基础记账。K1–K5 同用原 completion_worker 中的实际运行量差值计入虚拟时间，按目标 CPU、TID 和出生时间配对，报告未配对次数。未用授权超过默认 slice 时原公式会记满一个默认片，故仅实验模式改用这个统一口径。紧急入队、虚拟时间提前、抢占 kick、优先派发、额外 helper 的动作开关各自关闭且计数，原默认共享 DSQ 仍正常派发。K0 的整体差异包括 FAIR 与 EXT 更换和整个观测体系，不能单独归因于一条探针。

[动作可达性归档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/reachable/) 提供串口、QMP、样本、镜像指纹及首次 clang 栈上限错误。改用 sched_switch 专属 per-CPU 暂存后可加载。本节对应较早的事件格式。按[原始记录复算](replay.md)查原始串口，不把这些记录送入修订版的正式汇总。b00 为首条完整记录。b101 的 trylock 持有在 6/6 轮通过 PI 增量写片、下发、首跑及获锁命中，b102 的 K5 同场为零，b103 的 K5 普通 lock 路径 6/6 命中。b104 正常 RT 交接无 EXT 动作，不能说主动拒绝；b105/106 两种撤销后分别 6/6。b107/108 为普通和空等待，b109/110 掩码、过期，b111 任务桶 1% 的 11 次拒绝，b112 静止重初始化两锁共 12 次。b113–116 只破坏局部候选的锁、owner、出生时间或代际，诊断故障模式保守拒绝，不修改 Linux。b117–119 验证 K1/2/3。b120 关闭逐条 BPF 跟踪，只报告计数，表中两个 trace 列零表示无可连接事件。全部是六轮功能检查，未作性能推断。使用 K4 也能观察到后台 M 抢先消耗同一核、X 首跑等待增加的情形。

## 跨请求与持续竞争

[连续性归档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/continuity/) 中 c01 每轮都替换四类调用者及后台线程并重初始化 A、B，五轮均匹配当轮 TID 和出生时间，没有人为制造 PID 碰撞。c02–05 分别破坏本地候选，真实校验如未拦截将触发 proof_err 并拒收。c06 的任务在撤销后重复工作，实验 tick 在 100 ms 补充窗口内保留任务桶，避免删除空压力时又给同一任务满桶。70 轮累计 16 次加片、71 次预算拒绝，其中同一轮可能多个 tick。c07 重复双捐赠者场景 24 次，17 次写片、14 次拒绝。

`stream.c` 的三名普通客户执行固定工作量闭环，H 按绝对时刻周期性请求，一律正常交接，M 只做后台工作。普通 L 固定在 1，X、Y 分别可在 1/2 和 1/4 运行。真实工作序号和 32 位共享数组的校验和重建互斥次序。窗口以请求完成计吞吐，以发起时刻选等待，保留收尾未完成的请求，后台及最大进展间隔计入两端。CPU 记账包含每名客户最后一个请求排空，时钟门与正式统计另列。`stream1-K*` 四次 2 s 冷启动用于查错。K4 有 35 次定向放置，62 次实时证据不符，零加片。普通吞吐为 84.5 次/s，K1 为 136.0，K0 为 543.5。首次入队时的 owner 在多次交接中可能已经变化。此批保留为首版结果，后续检查重新关联的必要性。

## 多等待者交接时的 PI 增量

仅靠任务缓存的首版在 [九次后续排查](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/queue/cache-only.tar.xz) 中重新关联次数全部为零。Linux 6.18 `kernel/locking/rtmutex.c:try_to_take_rt_mutex` 在普通交接时可将剩余队首加入新 owner 的 pi_waiters，未在此处直接刷新 `pi_top_task`。不能把这个缓存当作完整等待树。`ka_head` 用 CO-RE 取得当前锁的 `waiters.rb_leftmost`，核对 tree、lock、task、反向 pi_blocked_on 及第二次读到的队首。`ka_recheck` 在公开普通获锁返回时，只关联仍有同一次 PI 等待记录、已经睡眠且不在运行队列的真实普通队首。沿用原 add_waiter 和 refresh_anchor，不修改冻结锁层。新持锁者不会继承旧 pressure 总数，K5 始终没有此增量。上述“只用任务缓存”说明由此处取代，最终生效门使用同锁实际队首。所有观察都可能错过瞬态，故一次未通过就放弃，严禁据此推测捐赠。

[修正后六次诊断](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/queue/verified-head.tar.xz) 中 st4-1 有 27 次已核对原主与现主的重新关联，26 次写入，其中 5 次在临界区结束前迎来下一名 H。13 次 DSQ 后的首跑、获锁 CPU 均命中，12 次发生在 H 之后的紧邻普通交接。H 固定每 22 ms 请求，全部正常完成。可用 `python3 -B tests/proj63/kernadapt-cooperation/stream.py /解包目录/st4-*` 重查；其他五次只有启动总数和逐请求内核记录。此处只证实触发与时序，不能根据这些动作数推断进展或物理缓存受益。

## 扩大重复次数后的同步边界

e98f714 的 [qa2 诊断](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/diagnostic/) 已有 118 次冷启动通过，含修订后的读者竞争登记。随后 [pilotA](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/pilots/) 的 chain-K1 在较多次重复中触发 L 的快照断言，本批不采用。旧轮次中协调线程先读 on_cpu/on_rq，再查树，这两次读取不能给出同一时刻的快照。唤醒后标志尚未更新时有机会过早进入取样，原记录没有保留出错现场全部字段，不能据此断定唯一根因。新夹具在 H/D/X 相应公开调用内有真实 pi_blocked_on 且非抢占切出时才发布本轮标记，控制器用 acquire 读标记，再确认不在 CPU 与队列、树内仍有同一个节点。优先级和类检查保持不变。三次短工作压力每次启动含 256 预热与 1024 次，单锁、双锁、保留捐赠三种负载分别观察到旧判据提前 0、2、1 次，全部通过新判据。KA_SYNC 记录的是提前取样被拦截次数。

## 热锁预检与修订

**发生了什么。** 首轮 K4 在高频争用的第五次预检出现一次 `proof_err`。当时加片与放置共用完整性计数，无法从该行判断是哪一步。宿主侧停止接收整批。[初版归档](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/)保留了 252 次已经完成的启动与中止前 5 次预检。前面三组的所有表格和未达计时要求的结果都保留在首轮目录。

**如何定位。** 用 `b4a74d3` 的分项计数、原内核和原 `hot/K4` 输入再跑三个独立的 30 秒窗口。[第三次记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/debug-integrity/)出现 `proof_err=7`，均为 `write_edge`，其余分项为零。原代码在申请前核对普通队首，执行了预算检查和时间片更新后才复读。后一次读取找不到可用的同锁等待依据。其他 CPU 可能同时改变队首，读取也可能遇到过渡状态。这些数据能定位检查点，无法证明第一个窗口恰好由某个高优先级请求插队引起。

**收紧生效条件。** [`ka_allow` 和 `ka_stage`](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka.bpf.h) 在进入预算前保存公开锁地址、代际、普通队首 TID 和出生时间。实扣后核对同一对象、同一持锁者、同一普通等待者、当前的双向阻塞关系与调度资格。允许暂写后再核对一次。

|处理|计数|对任务及额度的影响|
|---|---|---|
|缺少初始依据、已是 RT 或非目标锁|`reject` 或原适配器的独立记录|不给额外时间片。RT 期间也可能根本没有进入 EXT 回调|
|容量不足或预算拒绝|`no_cap`、`deny`|没有新增时间片。拒绝分别查任务、锁和组计数|
|实扣后写前核对失败|`cancel`|不写入，已扣预算不返还|
|暂写后核对失败|`restore`、`restored_ns`|在当前回调返回前恢复原值并回读，不登记成功，不返还预算。回读不符或越额仍触发完整性错误|
|同一等待者通过两次核对|`write`、`total_ns`|按实际增加量登记成功，之后调用原 `lc_slice` 和 `account_successful_boost`|

Linux 6.18 的 `kernel/sched/ext.c` 在 `set_next_task_scx` 和 `task_tick_scx` 内调用这两个回调。恢复动作在同一任务重新执行前完成。该保护只覆盖这次回调内的暂写。BPF 没有取得等待树的锁，整个观察过程无法构成全局原子快照。后续又有请求到达、任务睡眠或释放时，不把已生效额度记作实际运行时间。`retry_rt` 仅统计取消或恢复后再次读到 RT 队首的情形。

校验器分别要求 `offer = no_cap + deny + cancel + restore + write`、`debited_ns = grant × (cancel + restore + write)` 以及 `total_ns ≤ grant × write`。诊断时逐笔确认恢复前后相等，并与旧适配器独立记录的有效写片次数交叉比对。预算参数、时钟资格和负载均未放宽。

**验证。** [修订检查](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/guard-check/)中 6 次同输入热锁窗口全部通过，没有观察到自然取消或恢复。为实际走到两条分支，另在可跟踪的资格验证中分别令写前和暂写后的条件为假。`precommit` 12 次取消，`undo` 13 次撤回。两者最终新增额度均为零，各有 8 次独立放置。见[事件索引](qualification.md)和[核验代码](../../../tests/proj63/kernadapt-cooperation/actions.py)。正常性能测量禁止故障注入。
