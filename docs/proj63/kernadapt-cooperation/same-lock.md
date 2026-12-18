# 同锁 PI 与 LockCoop 协同设计及阶段验证

## 可达性先验

赛题相关的是内核锁传递与撤销。协同开关及其消融是项目自行提出的实验。已有 [PriChain 对照](../PriChain对照与指标核验.md)的版本和计时口径没有迁移到这里。沿用 [冻结 F](environment.md) 的 6.18 真实 mutex，唯一新增调用者位于隔离客体 `kernel/ka`，由 `tests/proj63/kernadapt-cooperation/kernel.sh` 拷入。沿用 `tests/proj63/latency16` 的工作、计时和多线程检查思路。Codex 辅助编写夹具、运行和复算，参赛队员尚须独立审查和完成本人的核心实现。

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
