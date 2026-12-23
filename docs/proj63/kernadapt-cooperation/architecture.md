# 从真实优先级继承到普通任务交接

**项目定位为面向 Linux 锁优先级传递的依赖感知协同调度系统。** 只有 Linux 管理锁内的所有权、等待树、优先级传递与撤销。协同代码只在验证真实依赖后，对仍由 sched_ext 调度的普通任务提供有界服务或选核。测试夹具发布对象范围和参与线程身份，不能指定这一轮要给谁发放额度。

![Linux 锁层、LockCoop 与宿主控制面的信息流](../../../img/architecture/proj63.svg)

**图 1　系统架构。** 实线表示调用、等待或动作，虚线表示观测和配置。以双 mutex 实验为例，持锁者 L 和接锁者 X 最初都属于普通任务，优先级以实际调度类和有效值判断。rwsem 与线程态 rwlock 的共享读者另用登记槽和 guard 证明身份。控制面在相邻客体批次之间执行。详见[锁事件时序](qualification.md)和[独立读者路径](readers.md)。

## 三层控制和现场证据

|层次|实验前的问题|本轮处理|失效或退出|
|---|---|---|---|
|Linux 6.18 F|高优先级等待者取消后，优先级按剩余有效捐赠重新计算。普通依赖不必伴随新的有效优先级变化|沿用已有五个配置项与完整锁层。实测正常交接、撤销、保留 D、释放、重入和代际|真实等待节点和 guard 由 Linux 维护。实验不改写任何一个|
|PI 观察|进入慢路径时还可能没有真实挂起。trylock 持有者可缺原候选。连续交接后最初 owner 可能已过时|普通公开请求通过切出与同一 rtmutex 的双向关联，补齐 owner 与 waiter。新主获得 A 后只对真实在队的普通队首重新关联|校验失败就放弃。可中断请求只诊断，不向动作表提供新增证据。重新初始化时更换代际|
|LockBoost|能申请额度不等于实际写入，写入也不等于 CPU 时间|保留 `boost_owner_on_run`、`lockcoop_tick`、原预算及额度上限。分别记录候选、预算拒绝、无容量、实写、扣账和真实 CPU|RT、错误对象、代际不符、无有效普通等待者或额度不足时不提交。暂写复查未过立即恢复。已生效的增量限于当前调度片，不保证追回未用余量|
|LockNest|建议 CPU、DSQ 派发、首跑和获锁可能不同|沿用原 `refresh_anchor` 和 `lockcoop_select_cpu`，核对同锁、身份、年龄和掩码。记录计划和插入调用，另取实际切换与获锁|过期、代际不符或掩码不含锚点时，沿用原默认选择。不能据此宣称硬件缓存改善|
|双登记读者|一名写者有真实阻塞节点时，另一名读者仍可能受普通工作抢占|复用 guard、实际持有记录和原 LockBoost。只有第二名仍登记、为 EXT、真实后台已入队并核对其身份时，才竞争一次服务权|读解锁、写者返回或失去证据后不能发新额度。匿名读者、信号取消和 FIFO 干扰有各自边界|
|KernAdapt 控制面|仅按负载名称挑选容易泄漏结果，长期全开也会浪费资源|基于先导与新观测，按批次选择原调度器的有限开关。写清单与决策摘要后经 RuntimeGuard，客体执行，Critic 评价，记录因果图和确认回执|未知证据、环境不符及错清单拒绝。退化后实际启动默认 PI。辅助服务与 EXT 互斥，跨批次等到上个实例完全退出|

<a id="contributions"></a>

## 来源、贡献与文件级对应

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。

|来源|沿用的能力|本轮独立增量和文件|
|---|---|---|
|Linux 6.18 社区|rtmutex 的 PI、等待树、真实调度类切换，sched_ext 的运行与派发，以及 BPF 跟踪基础设施|不向 Linux 原生所有权和优先级逻辑增加伪捐赠。测试生成树仅链接 [Kbuild](../../../tests/proj63/kernadapt-cooperation/Kbuild) 中的夹具|
|团队原作 KernAdapt `c69ae749`|逐锁状态、LockBoost、LockNest、虚拟时间、各级预算、状态账本、策略卡、RuntimeGuard、执行器、评价和证据图|基线考证、原答辩页和原作实验见 [审计](audit.md)。未迁入工作流算法，未另写调度器|
|本届已有工作至 `cd8fd1f`|三类锁及显式线程接口、两种登记读者、F 补丁和 L 辅助线程、已有 PI 适配器、KVM 计时与六项 P99|锁层、既有辅助服务和历史成绩原样保留。旧版对照、改动及历史证据见 [来源说明](../../../ATTRIBUTION-PROJ63.md)|
|本轮调度器增量|在 [scx_lockcoop.bpf.c](../../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c)、[加载器](../../../src/lockcoop/src/sched_ext/scx_lockcoop.c) 与既有 [PI 探针](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_mutex_pi.bpf.h) 接入|新增 `lockcoop_ka.h`、`lockcoop_ka_config.bpf.h`、`lockcoop_ka_loader.h`、[普通依赖校验](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka.bpf.h)、[读者服务](../../../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka_reader.bpf.h)。原入口均保留|
|本轮控制面增量|沿用 `profile_builder`、`runtime_guard`、`provenance`、`skill_curator` 接口和策略卡格式|[批次适配](../../../src/agent/lock_batch.py) 和 [候选卡](../../../src/skills/proj63_lock_cards.json) 为新增。`state_ledger.py` 加客体状态，`scx_executor.py` 加受限冷启动传输，`critic.py` 加显式选择的客体状态检查。原数据库调用路径不受默认参数影响|
|本轮实验与交付|复用 latency16 时钟、QMP、接口回归及 history 脚本所调的原验收器|[独立目录](../../../tests/proj63/kernadapt-cooperation/) 提供 mutex / 持续工作 / reader 三个夹具、启动与分析、第二实现复算、原始事件视图及物理预检。文档与证据分层保留|

## 开关的真实含义

`LOCKCOOP_KA_LAB` 缺省不编译额外程序与映射。实验构建显式加载时，K1–K5 保持共同的状态维护和虚拟时间记账。K1 关闭实际加片与同锁放置，K2、K3 单独开启，K4 双开，K5 保留双开、原候选和真实安全校验，只停止 PI 的增量依据。K0 保留 F 且不挂载调度器。与 K0 的差值包含 FAIR→EXT、观察和记账的整体影响。K5 不等同于运行历史版本的内核和加载器。

`ka_urgent`、`ka_vtime`、`ka_kick`、`ka_dispatch`、`ka_helper` 的入口和计数分开，在这六臂中均硬性禁用。它们含义依次为紧急入队、为此提前虚拟时间、额外抢占 kick、优先扫描并派发和原 completion helper。没有关闭普通共享队列的基础派发。它们不是本轮可任意打开的五个用户选项，也没有单独测其收益。`ka_do_slice` 和 `ka_do_nest` 分别控制本轮两个动作。K4/K5 比较只解释同一组保护下的新依赖来源，不能隔离“完全没有 PI”或“原作者全部算法”的效果。

## 适用边界

对象白名单、固定六核、状态槽位、可验证任务代际、每次一个写者、一次仅一台无盘客体都是原型条件。BPF 用 CO-RE 读取、做多次一致性检查，不能替代持有 Linux wait_lock 的内核证明。切换钩子和夹具在受控时序内交叉验证，可能错过短暂机会。正式性能测量关闭逐事件 BPF 输出，保留计数和逐请求内核记录。不能把诊断中的某次动作逐条套到另一次启动的时延上。`rwlock` 指显式线程态接口，不承诺原生 raw、IRQ、BH、自旋语义的透明替换。
