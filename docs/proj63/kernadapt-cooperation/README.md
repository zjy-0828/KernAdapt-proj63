# KernAdapt-PI · 锁依赖与协同调度

> 下文全量命令适用于完整工程。使用参赛精简版时，请先看[离线复核与恢复指南](../../精简版复核.md)。

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。

**Linux 的 PI 负责优先级，LockCoop 在普通任务仍需持锁或接锁时提供有限帮助。** 本专项用独立的 x86_64 六核 KVM 客体复用 Linux 6.18 的三类锁实现。与[原生锁六项 P99](../../../evidence/proj63/2026-12-16-latency/README.md)使用不同的调度配置，结果分开报告。

[项目首页](../../../README.md) · [作品文档 · 调度协同](../设计开发报告.md#09-lockcoop-调度协同) · [可复现实验](../../../tests/proj63/kernadapt-cooperation/README.md) · [原始记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/README.md)

![KernAdapt 的控制面、内核锁层与 LockCoop 之间的关系](../../img/design/fig-3-2.png)

## 从一笔请求读懂系统

以[双锁链中的第 0 轮](qualification.md)为例。X 持有 B，等待 L 手里的 A。H 因为请求 B 阻塞，X 和 L 随之获得真实优先级提升。H 取消后，X 仍未取得 A，而 L 的有效优先级已恢复。

1. 在真实切出时验证 X、L、A 和等待节点。只有同一任务代际与锁对象吻合的等待才会进入调度状态。
2. 由 LockBoost 在任务、锁和资源组的预算内为 L 增加时间片。L 属于 RT 时，普通调度路径无法替它分配这项服务。
3. 在 L 解锁时，LockNest 检查锚点时效和 X 的 CPU 允许集合。核对 X 实际首跑与获锁位置，再独立评估是否减少等待。
4. 控制器在独立批次中观察同类负载，结合先导证据选择配置。预检、客体真实执行、性能评价和另一次启动确认形成完整记录。

## 先看每项实验回答了什么

|负载|主要发现|对照与成本|
|---|---|---|
|[双锁链](chain.md)|仅加片相对仅观测，X 等待 P50 下降 18.95%|[六臂对照](tables/chain.md)中，K2 相对默认 K0 的 M 完成 P50 增加 227.84%。在同核排队也可能抵消收益|
|[无后台的单锁交接](quiet.md)|仅放置时，首跑和获锁都在锚点的请求从 1 次变为 12,288 次|[两处实际位置](tables/quiet.md)吻合。迁移和切换增加，不采纳等待降幅|
|[连续竞争](stream.md)|双开相对默认，[有后台的周期请求](tables/periodic.md)普通吞吐下降 48.25%，[无后台热锁](tables/hot.md)上升 1.73%|不同输入分别计算。普通请求的整体等待不满足精度条件|
|[两名读者与两名普通竞争者](shared.md)|单独给仍有资格的读者加片，[rwsem](tables/r8-ext.md) 和[线程态 rwlock](tables/r9-ext.md) 的 W 等待 P50 相对仅观测分别下降 7.72%、7.35%|与第二名读者同核的后台任务在 12 个区组中均出现最长无进展间隔变长|
|[两名读者与 FIFO40 竞争者](shared.md)|两类锁均无 EXT 读者加片。原 L 服务在 [rwsem 组](tables/r8-fifo.md)令 W 等待 P50 相对 F 缩短 47.16%|另需专用核。原辅助服务在[线程态组](tables/r9-fifo.md)有真实派工，涉及 L 的等待计时未过门槛|

[全部对照表](tables/README.md)单列每组的分位数汇总、最慢请求、任务进展、实际动作、预算拒绝和计时资格。八组消融有 80 次预检和 480 次正式测量。各配置每个负载独立冷启动 12 次参加正式比较，先在同一区组内求变化，再取中位数。极端和不利的记录全部保留。

## 按负载做决定会有什么变化

[历史分段测量](holdout.md)共 84 个正式区组。按画像选择后，辅助服务从固定增强时的 36 次启动降到 12 次，空开从 14 次降到 0 次。11 次选择第二读者加片时，有 10 次因后台完成时间变长而回退。读者只需查看[逐项验收](acceptance.md)、[分段决策与成本](holdout.md)和[终端截图](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/README.md)即可分别核对功能、代价和原始记录入口。

新一批[连续重测](continuous.md)在同一宿主启动周期完成 98 组，按完整的两次预检和十二个正式区组判定计时资格。查看[七种负载的分位数、后台代价和决策](continuous-tables.md)，或在仓库根目录运行 `make verify-control-continuous`。

## 设计与证据

|需要核查的问题|建议入口|
|---|---|
|哪些属于原作，哪些是本届增量|[原作融合审计](audit.md) · [架构与贡献表](architecture.md) · [AI 参与说明](../../AI辅助开发说明.md)|
|内核、加载器和六个 vCPU 是否可比|[构建与环境](environment.md) · [功能资格](qualification.md) · [参数及停止条件](../../../tests/proj63/kernadapt-cooperation/protocol.md)|
|如何避免把普通请求或历史等待当作动作依据|[同锁校验、预算与重关联](same-lock.md) · [首轮热锁停批记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)|
|两名读者只收到一次捐赠时，还能做什么|[读者窗口、竞争检查和退出](readers.md)|
|如何将原控制面用于锁负载|[决策流程与候选](policy.md) · [新负载与事先约定的评价标准](../../../tests/proj63/kernadapt-cooperation/control-protocol.md)|
|哪些数据遭到拒收，为什么没有采用|[七次开发拒收与首轮撤回](failures.md) · [已知限制](../../已知问题与适用范围.md)|
|如何复算、重建和准备物理机|[字段与时钟](replay.md) · [实验脚本](../../../tests/proj63/kernadapt-cooperation/README.md) · [物理机准备与恢复](physical.md)|

## 一次离线核查

在完整 Git 仓库的根目录执行。`quick` 不需要 KVM，适合先核查内核、加载器、主体功能、先导和六项历史时延。把参数改为 `all` 可进一步逐条复核两版正式记录、开发阶段失败和控制面实际决策。仅有源码 ZIP 时，解压后用 `make verify-coop-data` 检查修订版记录，无法核对 Git 祖先、首轮历史解析器和往期回放链。

```bash
bash tests/proj63/kernadapt-cooperation/offline.sh quick
python3 -B tests/proj63/kernadapt-cooperation/show.py trace
```
