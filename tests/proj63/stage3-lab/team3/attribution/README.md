# #10 写者取消的证据与补测边界

2026-12-20 07:36:27（UTC+8）开始。Codex 辅助检查小范围历史记录和两次 smoke。没有启动新构建或客体。历史 C 与 F 的运行器、读者数量和计时点不同，不合并为速度比。

## 原始证据

| 镜像 | 能复核的事实 | 不能据此声称的结果 |
|---|---|---|
| 原 V5 C `7383e04e94a3` | [派生构建收据](../../repo/log/cooperation/cancel/derived-build.json)记录了原镜像及原配置。附夹具版只新增测试文件和 Makefile 接入 | 没有原镜像直接执行这份取消夹具的记录 |
| 只附夹具的 C `86a42e275245` | [原始串口](../../repo/log/cooperation/cancel/plain.serial)关闭 LockCoop，双读者仍持锁时写者 -4 且未进入，读者 120→19→120，边和门清空、重取成功。信号到控制者记录恢复约 922.455 ms | 这里的时间含控制者观察延迟，不能作写者 API 返回耗时 |
| 严格诊断 C `11186cd74aca` | [运行持有者](../../repo/log/cooperation/cancel-runnable-timeout.serial)发信号后至超时相差 5,289,406,945 ns，两个快照均 pending=1、onrq=oncpu=1、读者仍为 19、等待边与门不变，串口 panic。宿主 QEMU 退出 0 仍为客体失败。[睡眠对照](../../repo/log/cooperation/cancel-sleep-pass.serial)写者先离开 CPU，-4、未进入、恢复和重取通过 | 同一诊断镜像和配置，启动介质的模式不同。不能把状态快照当成连续五秒自旋的直接追踪 |
| Guard v2 `72ae332016b8` | [私有开关](../../repo/tests/cooperation/cancel/opt-in-killable-guard.patch)在发布前选择 bank，仅对该对象的 killable 写者等待 guard 使用信号感知睡眠。六 vCPU 单线程 TCG。[归档](../../repo/log/cooperation-cancel-v2/README.md)含调度关闭两轮各三场景和在线四个取消、两个无信号授予。复核一个运行取消原始串口和六个在线审计摘要 | 与当前信号补丁的作用范围不同。两个读者、无信号授予不能补齐新候选的运行读者随机竞争 |
| F `36a5f0d818d8` 与候选诊断 `b9e897a35e43` | [独立重放](observed.json)在相同调试配置、4 vCPU KVM、同一取消夹具下，运行读者槽 0/1 原 F 各 1.511315398/1.971562453 s，候选 35,958/28,454 ns。休眠槽 0/1 原 F 139,725/34,631 ns，候选 30,230/84,156 ns | F 两次未达 100 ms，均未触发 5 s 断言。不能把历史超时转述为本机 F 复现。候选原有 3,800 条定序及随机竞争结果见[先前核查](../cancel.md)，不在此重计 |

C 系列配置摘要均为 `23f7c5867f5a…`。前三类历史记录的重放结果见 [historical.json](historical.json)。候选的计时从发信号调用前到写者 API 返回。原样保留等待上限 `5 * HZ`、响应检查 `5ULL * NSEC_PER_SEC` 和 100 ms 目标。诊断 C 的 `writer_done` 也保留原 5 秒断言。

## 单因素隔离

`claim.patch`（第一位）在 guard 内重读准入，处理登记与关闸交错。固定顺序夹具先核对已登记的真实持有者，再启动写者，因而不能覆盖晚登记这个触发条件。晚登记另看 f01 和 c01。第二位 `signal.patch` 在 rwsem.c 局部包含的 rtmutex.c 的 TASK_KILLABLE 分支清空自旋提示，涵盖该局部实现的门和 guard。先尝试获得锁、再检查信号的顺序未变。取消经 drain_readers 返回 -EINTR，rwbase 在 wait_lock 内恢复读偏置并放门。w_cpu 只采发信号前一个时刻。

| 编码 | 来源 | 用途 |
|---|---|---|
| 00 | cancel01/smoke，已存在 | F 参考。早期清单没有留存该靴 rtmutex.c 的逐文件摘要，F 来源依赖原构建脚本、预映像和保存的源文件 |
| 11 | cancel02/smoke，已存在 | 两改动共同开启。保存的 rtmutex.c 与 prepare03 冻结后的摘要一致 |
| 10 | 待补，一靴 | 和 11 只差 signal。优先判定保持 claim 时是否仍出现慢取消 |
| 01 | 待补，一靴 | 和 11 只差 claim。结合 00→01 和 10→11 识别两种登记条件下的差异 |

重新生成时仅允许两个缺失编码。每个从隔离新树重建 prepare03 的三片冻结功能差分，反向去除未启用的 UDF 和一个指定锁差分，再调用原 instrument.py。实际编入的 rwsem.c、rtmutex.c、rwbase_rt.c、Makefile、夹具和内嵌配置都核对摘要。原 Makefile 唯一额外一行只给未链接的 ka3_late.o 增加参数。不要用 lab/rtmutex.c.signal 草稿，它在另一处等待实现多插入一段代码。冻结后的精确文件是 cancel02/rtmutex.c。

每靴沿用原 smoke。仅配对前八条定序，运行或休眠、槽 0 或 1、信号或授予先到各一次。随机段、释放和进展汇总只核对完整性。只形成实测差值和失败记录，不能由一靴证明稳定分布或唯一起因。若需要直接证明自旋退出点、实际检查信号次数和撤销时刻，还需另做同探针的成对机制测量，不能把旧记录当作已有追踪。

## 运行入口

默认仅重放指定的两份已有 smoke，不打开旧镜像重新启动。历史核对仅取表中关联记录。新测试只能由持有文件描述符 9 的主调度者执行。脚本按本次独立目录结构定位输入。

```bash
cd ~/ka-stage3-1220/team3/attribution
python3 -IB history.py | cmp - historical.json
python3 -IB cross.py | cmp - observed.json
# 以下仅供日后主控在 host-heavy.lock 内使用
python3 -IB cross.py --batch a01 --run --arm 10
python3 -IB cross.py --batch a01 --run > a01-report.json
python3 -IB cross.py --batch a01 | cmp - a01-report.json
```

已存在成功启动绝不重复。失败时保留 build.log、build.jsonl、部分串口、QMP、原始返回值及错误摘要，脚本非零退出。若一组失败另一组仍独立保留。补测预算只覆盖两个缺失交叉组合，不为覆盖旧失败自动重试。
