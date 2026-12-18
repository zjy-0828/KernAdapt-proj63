# KernAdapt · 锁依赖与协同调度

**Linux 的 PI 负责优先级，LockCoop 在普通任务仍需持锁或接锁时提供有限帮助。** 本专项用独立的 x86_64 六核 KVM 客体复用 Linux 6.18 的三类锁实现。与[原生锁六项 P99](../../../evidence/proj63/2026-12-16-latency/README.md)使用不同的调度配置，结果分开报告。

[项目首页](../../../README.md) · [完整设计文档](../../../proj63-Linux锁优先级传递.md) · [可复现实验](../../../tests/proj63/kernadapt-cooperation/README.md) · [原始记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/README.md)

![KernAdapt 的控制面、内核锁层与 LockCoop 之间的关系](../../../img/architecture/proj63.svg)

## 从一笔请求读懂系统

以[双锁链中的第 0 轮](qualification.md)为例。X 持有 B，等待 L 手里的 A。H 因为请求 B 阻塞，X 和 L 随之获得真实优先级提升。H 取消后，X 仍未取得 A，而 L 的有效优先级已恢复。

1. 在真实切出时验证 X、L、A 和等待节点。只有同一任务代际与锁对象吻合的等待才会进入调度状态。
2. 由 LockBoost 在任务、锁和资源组的预算内为 L 增加时间片。L 属于 RT 时，普通调度路径无法替它分配这项服务。
3. 在 L 解锁时，LockNest 检查锚点时效和 X 的 CPU 允许集合。核对 X 实际首跑与获锁位置，再独立评估是否减少等待。
4. 控制器在独立批次中观察同类负载，结合先导证据选择配置。预检、客体真实执行、性能评价和另一次启动确认形成完整记录。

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
