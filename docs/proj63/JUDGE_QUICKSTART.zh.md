# KernAdapt-PI 评审速查

[项目首页](../../README.md)　[资料索引](../README.md)　[技术文档](../../proj63-Linux锁优先级传递.md)　[逐项实现](../../evidence/proj63/2026-12-16-latency/acceptance/topic.md)　[实验手册](../../tests/proj63/kernadapt-cooperation/README.md)　[原作与增量](kernadapt-cooperation/architecture.md)

**Q 评审入口**　[终验与适用边界](stage3/final.md)　[无探针构建](../../kernel/patches/stage3/Q.md)　[压力结果](../../evidence/proj63/2026-12-20-final/Q.md)

在仓库根目录执行 `python3 -IB kernel/patches/stage3/prepare.py --input review` 可只读校验 R 底座的补丁及回执。Q 还需应用 first4.patch。连续控制 98 组使用共同基线，单独运行 `make verify-control-continuous`。两条命令均不重跑 Q 客体。

**历史批次可运行 `make verify-proj63`。** 在仓库根目录执行，使用 Linux 或 WSL、GNU Make 和 Python 3.10 及以上版本，临时目录建议预留 2 GiB。前三节只读仓内记录，不需要虚拟机、网络或管理员权限。若只看六项 P99，运行第 2 节的 Python 命令即可。

## 1　取消请求与剩余捐赠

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

|命令|检查范围|
|---|---|
|`make verify-proj63-locks`|[三份诊断串口](../../tests/proj63/judge/pi.py)的事件次序、五项宏全开与全关、撤销、读者退出，以及六项时延、固定负载和退化对照|
|`make verify-proj63-coop`|[重放协同实验](../../tests/proj63/judge/coop.py)，检查 120 次资格启动、40 次先导和八组消融的 80 次预检与 480 次正式启动，另用独立解析器复算，逐文件核对报表和交接顺序|
|`make test-proj63-judge`|对核验程序做回归测试，包含保留 PASS 行却破坏捐赠顺序、重复请求和对照错配等负例。测试用例不计入实验样本|

**请求去重。** 六项展示与固定负载两份导出共享 28 次启动的 84 个场景与启动组合。[交叉检查](../../tests/proj63/judge/latency.py)核对重叠串口和每个请求的全部字段，包括预热。重叠的 107,520 条请求只计一次。两份导出合计 210 次不同的启动、1,254,400 条请求，排除预检和预热后有 860,160 条正式请求。每个场景仍按 12 对冷启动统计，不把这些请求当作独立重复实验。

### 如何读同一区组内的收益与代价

[联合分析](../../tests/proj63/judge/impact.py)从重新生成的 [differences.csv](../../evidence/proj63/2026-12-18-kernadapt-cooperation/report/differences.csv) 按负载、对照和区组匹配两个指标。第一项配置是基准。两列都以正数表示改善，时延和切换次数越少越好，吞吐和同核率越高越好。同核率用百分点，其余用百分比。两列分别取 12 个配对变化的中位数。

`Wins` 统计主指标严格改善的区组数。`Wins with cost` 只统计主指标改善且另一指标在**同一区组**变差的次数。任一计时指标未过门槛则显示 `N/A`，不计算联合次数。以下是诊断性观察，未用于挑选样本、判定显著性或重新训练策略。

|对照|主指标变化|同时观察的指标|伴随代价的改善组数 / 改善组数|
|---|---|---|---|
|双锁链 K0 → K1，默认 PI 到仅接管观测|X 等待 P50 增加 0.45%|M 完成 P50 增加 212.22%|3 / 3|
|双锁链 K1 → K2，观测后开启加片|X 等待 P50 缩短 18.95%|M 完成 P50 增加 4.91%|12 / 12|
|双锁链 K0 → K2，默认 PI 到单开加片|X 等待 P50 缩短 18.64%|M 完成 P50 增加 227.84%|12 / 12|
|普通后台下的 rwsem，O → C|写者等待 P50 缩短 7.72%|第二个后台任务的最长无进展间隔增加 15.00%|12 / 12|
|FIFO 干扰下的 rwsem，F → L|写者等待 P50 缩短 47.16%|同一后台指标缩短 0.13%|4 / 12|

K0 → K2 包括接管和观测成本。单独评价 LockBoost 的额外影响应看 K1 → K2。最后一行说明，仅看中位数可能遗漏部分区组的代价。完整口径见[预注册方案](../../tests/proj63/kernadapt-cooperation/protocol.md)。

## 复核控制面和独立重建

上面的 `make verify-proj63` 覆盖锁层和八组机制消融。查[七组新负载](kernadapt-cooperation/holdout.md)时，先看控制器把哪些配置实际交给客体，再看下一次启动是否照做。

~~~bash
python3 -B tests/proj63/kernadapt-cooperation/show.py control
python3 -B tests/proj63/kernadapt-cooperation/check_segments.py evidence/proj63/2026-12-18-kernadapt-cooperation/control-report
~~~

- [终端留样](../../evidence/proj63/2026-12-18-kernadapt-cooperation/screens/README.md)给出策略和动作计数。84 个正式区组中，49 组直接用默认、25 组保留增强、10 组回退。回退全部出现在长读段。
- [逐次核验记录](../../evidence/proj63/2026-12-18-kernadapt-cooperation/analyses/control-check.csv)将 98 次观察与 98 次确认一一配对。另有一次独立故障注入。控制面跨两次 WSL 启动，每个输入分 9 和 3 个正式区组报告，不能把时延合并为连续 12 对。
- 完整 Git 检出执行 `make verify-coop`，核验[独立构建](kernadapt-cooperation/physical.md)、原始数据、两段计划与历史版本。在源码 ZIP 中可执行 `make verify-coop-data`，跳过 Git 祖先和历史回放。`make verify-coop-quick` 只用于快速核对清单、资格与先导。

## 4　从源码另做独立实测

备齐 [Linux 6.18 源码与 KVM 环境](kernadapt-cooperation/physical.md)，在可独占的 Linux x86_64 主机执行 `make check-coop`。通过后用 `make smoke-coop` 检查构建、三类锁、调度器和退出路径。完整复测另运行 `make retest-coop`，需要数小时。两者都在隔离客体内运行，不会替换宿主内核。

[版本与许可证](../../ATTRIBUTION-PROJ63.md) · [AI 辅助记录与待核签事项](../AI辅助开发记录.md) · [已知问题](../已知问题与适用范围.md) · [早期 Mixed 11 复建记录](MIXED11_REPRODUCE.md)
