# KernAdapt · 评审速查

[项目首页](../../README.md)　[技术文档](../../proj63-Linux锁优先级传递.md)　[逐项实现](../../evidence/proj63/2026-12-16-latency/acceptance/topic.md)　[实验手册](../../tests/proj63/kernadapt-cooperation/README.md)　[原作与增量](kernadapt-cooperation/architecture.md)

建议先核查一次撤销，再看相同工作量的对照。以下命令都在仓库根目录运行，前三节仅使用仓库记录，不需要虚拟机、网络或管理员权限。

## 1　高优先级请求取消后，原持锁者应恢复到哪个优先级

同一个取消动作有两种不同结果。Linux 内部的优先级数值越小，优先级越高。

|情形|应当看到的记录|证据|
|---|---|---|
|还有其他捐赠者|H 退出后，另一名等待者的捐赠仍然有效。L2 从 19 恢复到 59，交接后才回到基础值 89|[跨锁串口](../../log/mixed/docker-11/container-boot/01-11.serial.txt) · [快照](../../log/mixed/docker-11/container-boot/snapshots.csv)|
|仅剩普通依赖|X 已持有 B，仍在等 L 的 A。H 取消对 B 的请求后，X、L 均从 19 恢复到 120。X 必须等待 L 放锁|[同锁事件](kernadapt-cooperation/qualification.md) · [终端截图](../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/trace.png)|

~~~bash
make replay-proj63-mixed11
python3 -B tests/proj63/kernadapt-cooperation/show.py trace
~~~

第二条命令从已导出的诊断记录中读取 `chain-K4` 的第 0 轮。先比对 A、B 和任务出生时间，再找提升、撤销、加片和实际调度。L 在 188.206 µs 得到 1.8 ms 可用片额。之后 X 被送往 vCPU 1，仍等到后台 M 运行结束才首跑。选中一个 CPU、在上面首次运行、最终获得锁是三个观测点。

## 2　核验两套实验的比较基准

|实验|比较什么|复核时要注意|
|---|---|---|
|[原生锁六项 P99](../../evidence/proj63/2026-12-16-latency/README.md)|原生 Linux 6.18 与项目锁实现|该镜像关闭 sched_ext。前五项为 F，最后一项启用 L 但实际派工为零。不能把降幅计给 LockCoop 或 FIFO50 服务|
|[同锁协同](kernadapt-cooperation/README.md)|同源 PI 锁层上，仅观测、单开加片、单开放置、双开、关 PI 增量与默认配置之间的差异|检查同一锁、等待者和持有者代际，核对实写及放置。背景工作、无进展间隔和资格未过的端点也要看|
|[控制面](kernadapt-cooperation/policy.md)|新输入上的默认、固定增强和按观测选择|只用先导和前置观测选策略。三份清单均在目标启动前固定。对照结果出来后，另一次冷启动确认自适应配置的保留或恢复|

~~~bash
python3 -B tests/proj63/latency16/review/from_git.py
~~~

这条命令只需 Python 3.10 以上标准库。每个区组先算相对变化，再取 12 组的中位数。部署环境和测试目的不同的实验不混合。请求级计时条件见[时钟与计量](kernadapt-cooperation/replay.md)，开发失败与撤回的首轮见[拒收记录](kernadapt-cooperation/failures.md)。

### 从现象回到原始记录

- [双锁链](kernadapt-cooperation/chain.md)中，为什么加片有效，双开却更慢？看[交接顺序](../../evidence/proj63/2026-12-18-kernadapt-cooperation/analyses/chain-order.csv)的 `phase=blocks`，累加 K4 的 `M_between_same_cpu` 可得 12,113 次。K2 为零。
- [正常周期请求](kernadapt-cooperation/stream.md)没有 H 取消。比较 K0 与 K1 的普通完成率和工作段间隔，再看同核后台完成的工作。先分清普通调度接管的代价，再评价加片或放置。
- [双读者](kernadapt-cooperation/shared.md)中，普通竞争时先查 O → C，FIFO 竞争时先查 F → L。两个读者的工作量、额外片额、真实派工及资格在[完整对照表](kernadapt-cooperation/tables/README.md)单列。线程态读写锁的第 2 组 FIFO 干扰中，L 的读钟门槛失败，不能把表中 46.98% 当成通过检验的收益。

## 3　从原始记录复算

选择一行执行。需 Linux、GNU Make、Bash、Python 3.10 以上和[手册所列系统工具](../../tests/proj63/kernadapt-cooperation/README.md)。

|可用材料|运行命令|结果标识及范围|
|---|---|---|
|完整 Git 历史，快速检查|`make verify-coop-quick`|`QUICK PASS`，核查来源、六项 P99、120 次资格和 40 次先导|
|解压后的源码或审阅副本|`make verify-coop-data`|`DATA PASS`，重放本期数据、决策和图表。无 Git 祖先、首轮历史解析器或早期回放链验证|
|完整 Git 历史，完整检查|`make verify-coop`|`FULL PASS`，包括来源、开发期失败、首轮拒收、修订版全部区组、策略确认和重建记录|

## 4　从源码另做独立实测

备齐 [Linux 6.18 源码与 KVM 环境](kernadapt-cooperation/physical.md)，在可独占的 Linux x86_64 主机执行 `make check-coop`。通过后用 `make smoke-coop` 检查构建、三类锁、调度器和退出路径。完整复测另运行 `make retest-coop`，需要数小时。两者都在隔离客体内运行，不会替换宿主内核。

[版本与许可证](../../ATTRIBUTION-PROJ63.md) · [AI 辅助记录与待核签事项](../AI辅助开发说明.md) · [已知问题](../已知问题与适用范围.md) · [早期 Mixed 11 复建记录](MIXED11_REPRODUCE.md)
