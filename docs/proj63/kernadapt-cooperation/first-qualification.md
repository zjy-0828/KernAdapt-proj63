# 统一配置下的功能验收与事件索引

> **首轮留档**。以下为首版程序的分组结果。后续热锁预检触发完整性错误，整版退出成果评定。各项数据及分析按原口径保留，未并入修订版。见[停批记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)。

本节只判定机制和保护。版本 `92c5fdd` 完成同步修正，`1c1cd37` 留存 [118 次启动诊断和 40 次启动先导](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/qualification/)。预注册在 `8b66b0a`，其前的任何试跑均未作为正式区组。使用同一份 initramfs 和同一套 `scx_lockcoop`，BPF SHA256 为 `000e5b35e8dbe3892866805a3d524301162e668dd4c220e74fe761909959dd20`。宏关、诊断和测量内核拥有各自独立的内核摘要与配置。旧版失败按时间保留。

## 如何查一笔真实交接

[actors.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/actors.csv) 中按 `boot=chain-K4` 找到 L、X、H、M。TID 依次是 105、106、107、108，出生时间另列。[mutex.csv](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/mutex.csv) 中取同一 boot、`index=0`，确认 A 与其 rtmutex 都是 `ffffffff82094000`，B 与其 rtmutex 都是 `ffffffff82093fe0`。这是该内核的首成员布局，不能据此跨对象推定锁身份。以下从首轮按时序选取关键事件，所有八轮共 328 行见 [timeline.csv](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/timeline.csv)。以 L 已经持有 A 的 428,431,383 ns 为零点。

|相对时间 µs|记录|可以证明的事实|
|---:|---|---|
|42.110 / 42.150|x_b_held / x_try|X 持有 B，再请求 A|
|79.902 / 87.797 / 88.377|bridge / x_sleep / x_block|在同一次切出，BPF 的队列核验与内核切出钩子依次记录，随后协调者复查实际阻塞。该次持有来自 trylock|
|147.920 / 156.376 / 161.116|h_try / 两个 pi_2|H 等 B，X 再向 L 传递，有效优先级依次从 120 变为 19。这里的 19 对应 FIFO80|
|164.030 / 183.057 / 184.420 / 186.905|h_signal / pi_3 / pi_9 / h_return|X、L 依次回到 120，H 可中断请求返回 -EINTR。L 仍持 A，X 的普通等待尚在|
|269.581 / 273.699 / 273.979|offer / write / pi_8|先提出，再实际写入，独立 PI 记录再次确认 20,000,000 → 21,800,000 ns。这是可用片额度|
|1,130.043 / 1,132.067 / 1,132.598|release / nest_plan / nest_dsq|L 进入解锁，选择并提交到 vCPU1，X 允许集合为 1、2。此时不能断定 X 已在运行|
|1,157.435 / 2,325.711|m_start / m_end|同核的后台 M 抢在 X 前完成计算|
|2,327.204 / 2,329.879 / 2,333.635|x_switch / x_got / x_b_drop|X 在 1 首跑，在 1 获锁，最后已释放 A 再释放 B|

L 的放行前、真实捐赠中和撤销后状态按 `cls_l/ac_l/sc_l` 等字段复查。类编码 1、2、3 分别是 FAIR、EXT、RT。`release` 是公开解锁函数进入，`l_drop` 是返回；二者与内部写锁字的时刻有别。例中的工作量和授权均为诊断值，不与全量计时混合。

## 覆盖与反例

|启动名|观测与验收|
|---|---|
|off-default、off-legacy、macro-off-actions、bare、online、logout|五项 PI 关闭、默认关闭本轮动作、基础回归、带动作与注销。晚期初始化原回归在 PID 1 前，挂载期间另查 256 轮公开接口，注销后复查 FAIR|
|reject、recovered|在真实 guest 中缩小文件描述符上限，打开 skeleton 得到 -EMFILE，seq 始终 0，随后成功运行三类锁，再冷启动 K0 验证|
|kind1、kind3、kind4、kind5|单锁撤销、链撤销、剩余 D 及无 H；各 8 次实写、下发、首跑和获锁同核。kind4 的有效值实际沿 19→49→120 恢复|
|kind2、kind6|正常 RT 交接、H 离开且无 X，各 8 轮均无额外动作。不能解释为适配器主动拒绝了 16 次加片|
|chain-K0…K5|L 经 trylock 后 K1–K4 各确认 8 次增量。K2 只实写 8 次，K3 只提交放置 8 次，K4 两者各 8 次，K5 识别普通调用但 8 次无来源。public5 使用原候选时 K5 两种动作仍各 8 次|
|wronglock、wrongowner、wrongbirth、wrongepoch|仅破坏本地候选，错误对象、持有者、出生时间和锁代际各 8 次被拒。没有改变真实等待关系|
|mask、stale|允许集合不含锚点及过期各 8 次不放置；独立加片仍各有 8 次，验证了开关分离|
|reinit、actors、repeat、budget|无持有时重建锁、逐轮更换线程并重建各 8 轮。重复 64 轮共 15 次写片、66 次拒绝。1% 预算 8 轮 15 次拒绝，零写片。一次等待可以经历多次 tick|
|stream-K4|1 秒诊断中 124 个请求，10 次真实提升。24 次重新关联，24 次写片，3 次写片后持锁区间内又到达 H。17 次定向派发全部核对首跑和获得，16 次紧随 H。重关联与写片次数相同不意味着逐个匹配，原始事件按事务号对接|

[boots.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/boots.csv) 是完整启动索引。[events.csv](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/events.csv) 保留 7,246 条事件，固定工作按 index 对接。连续工作另用 [stream.csv](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/stream.csv) 对接 `owner_tx/waiter_tx`，非活动事务留空。各启动地址与 TID 只在当前启动有效。K0 无调度器事件，时间顺序、身份及类取内核记录。

## 两种读者协议

[readers.csv](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/readers.csv) 保留 656 轮，[peer.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/witness/peer.csv) 保留主动和被动共 80 条可判定事件。`epoch=index+1`。两类的 8 轮测试结果分别独立一致。只干扰第二侧及双普通后台时，O 各观察到 8 轮延迟，C 各写入 8 次。只干扰第一侧、无干扰、短临界区、早退、第三名匿名读者和此次信号场景均无实写。FIFO 长短工作各 8 轮都没有 C 动作，L 则分别 8 个 jobs。1% 的 C 预算各拒绝 8 次。rwsem 的信号例是真正的取消；显式线程锁的信号例仍完成公开的不可中断写。这一差异不能被汇总计数抹掉。

本版归档使用旧事件格式。[prior.py](../../../tests/proj63/kernadapt-cooperation/prior.py) 固定使用首轮提交里的校验器，并重现热锁预检拒绝。执行 `bash tests/proj63/kernadapt-cooperation/offline.sh all` 可同时复核两版，分别出表。
