# 协同调度如何核验一次真实交接

修订后用同一个 LockCoop 加载器完成 **120 次诊断冷启动和 40 次独立先导**。每次只启动一个六核客体。诊断图展示动作，性能结论另取关闭逐条跟踪的测量内核。先导不计入正式对照。修订源代码为 `d75a6db`，诊断归档为 `1a06d7c`，正式计划冻结于 `8ffad1c`。上一版在[热锁预检](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)中止。

## H 取消后，X 仍然等待 A

![双锁链从 PI 传递和撤销，到 L 得到有界服务、X 在 vCPU 1 首次运行和获锁](../../../img/architecture/chain.svg)

**图 2　双锁链的一次诊断记录。** 取 `qa3/chain-K4` 的第 0 轮，以 L 获得 A 为零点。左列是相对微秒数，纵向间距按事件排序。红色箭头表示优先级传递与撤销请求，紫色虚线表示观测或调度动作。黄色竖条从 X 请求 A 画至其首次恢复运行，蓝色竖条从 L 获得 A 画至其进入解锁。两条都包含等待或被抢占的时间。原始事件见[时间线](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/timeline.csv)，逐行核对可看[终端截图](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.png)与[纯文本](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.txt)。

|核验对象|诊断记录|结论|
|---|---|---|
|身份|[actors.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/actors.csv) 中 L、X、H、M 分别是 104、105、106、107。以 TID 加 `start_boottime` 比对|同一 TID 在其他启动中无关联|
|锁对象|[mutex.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/mutex.csv) 中 A 为 `ffffffff82094000`，B 为 `ffffffff82093fe0`，均等于各自的 rtmutex 后端地址|两把锁的首成员布局相同，地址各自独立。每次都要核对公开对象、后端与代际|
|普通等待|40.401 µs，X 已持有 B。40.451 µs 请求 A。80.367 µs 在真实切出时建立 PI 补充记录，88.152 µs 内核记录切出，90.522 µs 再次确认阻塞|L 通过 trylock 获得 A，原作没有对应的公开返回候选。X 的普通等待可补足依据|
|递归传递|H 请求 B。130.075、133.111 µs，X 和 L 的 `prio` 各从 120 变为 19。134.465 µs 请求取消。141.587、142.108 µs 恢复 120|实际调度类 EXT → RT → EXT。H 是 FIFO80，Linux 内部使用数值 19，值越小优先级越高。两个持锁者的正常优先级不变|
|有界服务|183.958 µs 出现 `offer`。188.206 µs 确认写入。188.276 µs 原 PI 记录也读到 20,000,000 → 21,800,000 ns|可用时间片增加 1.8 ms。实际 CPU 消耗单独记录|
|后继交接|984.677 µs 进入公开解锁，987.002 µs 选核，987.302 µs 提交到本地队列，988.033 µs 解锁返回。允许集合为 {1, 2}|派发发生在解锁调用内部。X 直到 2228.526 µs 才在 vCPU 1 首跑，2232.123 µs 获得 A，2235.379 µs 已依次释放 A 和 B|

**为什么选对 CPU 也可能等得更久？** vCPU 1 上的后台 M 从 1012.911 µs 运行到 2226.502 µs。LockNest 将 X 放回原核，M 仍可先运行。这一例区分了选核、实际运行和业务获锁，不能用选核命中率替代时延。

## 资格检查表

每一行均可在[冷启动索引](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/boots.csv)按启动名核对。诊断包含 8 次环境与恢复、26 次 mutex、4 次连续竞争、82 次读者验证。下列动作次数是该配置的一次诊断启动总量。

|启动名|覆盖的行为和结果|
|---|---|
|off-default、off-legacy、macro-off-actions、bare、online、logout|宏关闭、默认路径、三类锁回归、挂载、注销。早期回归先于 PID 1，在线阶段另跑公开接口。卸载后核对 FAIR|
|reject、recovered|在客体内缩小文件描述符上限。加载器收到 EMFILE，没有挂载。冷启动 K0 后验证三类锁|
|kind1、kind3、kind4、kind5|单锁撤销、递归撤销、保留另一捐赠者 D、无 H。每例 8 次实写、8 次派发、首跑与获锁均命中。kind4 实际按 19 → 49 → 120 恢复|
|kind2、kind6|正常 RT 交接及 H 离开后已无 X。每例 8 轮均无 EXT 动作。仅凭零动作不能断言适配器主动拒绝过加片|
|chain-K0…K5、public5|trylock 场景中 K1–K4 各有 8 份补充依据。K2 仅有 8 次实写，K3 仅有 8 次提交，K4 两类各 8 次，K5 缺 8 次来源，零动作。换成普通公开持锁，public5 中 K5 又有两类动作各 8 次|
|wronglock、wrongowner、wrongbirth、wrongepoch|仅改变本地候选的对象、持有者、出生时间或锁代际。各拒绝 8 次。未改动 Linux 等待节点|
|mask、stale|锚点超出掩码和过期各拒绝放置 8 次，加片仍各 8 次|
|reinit、actors、repeat、budget|空闲重建及逐轮更换线程重建各 8 轮。重复 64 轮有 16 次写片和 72 次预算拒绝。任务预算 1% 时 8 轮共拒绝 13 次，无写片。一次等待可对应多次检查|
|precommit、undo|在调度器内部强制走写前与写后两条拒绝路径。前者取消 12 次，后者在返回前撤回 13 次，分别实扣 21.6、23.4 ms。均为 0 次有效加片，放置仍各 8 次。见[热锁处置](same-lock.md#热锁预检与修订)|
|stream-K4|1 秒诊断内有 173 个请求，20 次真实 PI 提升，64 次重新关联，59 次实写。9 次实写后在该持锁区间内又有 H 到来。34 次定向派发均核对了首跑和获锁，其中 7 次紧随 H|

[events.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/events.csv) 保留 8,143 条 PI 与调度事件。固定工作以 `boot/index` 对接。持续竞争另按 [stream.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/stream.csv) 中的请求序号核实 owner 和 waiter。K0 没有调度器事件，使用内核独立记录。

## 两名登记读者

[readers.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/readers.csv) 有 656 个诊断轮次，[peer.csv](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/witness/peer.csv) 有 80 条可判定的观察或服务记录。用 `boot` 和 `epoch=index+1` 连接。两类锁按各自的 8 轮独立核验。

- 干扰第二侧或同时干扰两侧时，O 各观察到 8 次机会，C 各实际加片 8 次。把任务预算压到 1% 后，C 各拒绝 8 次。
- 无干扰、只干扰第一侧、短读段、读者早退、第三名匿名读者和信号测试中，C 均无加片。rwsem 的可中断写者真实取消，显式线程锁的不可中断写者最终仍获锁。
- FIFO 干扰的长、短读段中 C 均无动作，原辅助服务 L 每例各派工 8 次。详细约束见[共享读者设计](readers.md)。

## 从原始记录复核

在完整 Git 仓库根目录执行。第一条命令包含全部资格验证、六项历史结果、独立先导复算和控制面单元测试。第二条命令以审计表生成截图中的文本。

```bash
T=tests/proj63/kernadapt-cooperation
bash "$T/offline.sh" quick
python3 -B "$T/show.py" trace
```
