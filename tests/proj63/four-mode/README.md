# 四模式协同运行协议

在本协议中，模式有两个输入：启动镜像是否启用普通 mutex PI，以及是否实际挂载 LockCoop。它们构成四种可以独立复现的运行配置；每一把锁是否发生 PI 或 LockBoost 取决于当次等待和持锁者状态。

| 配置 | 启动／进入 | 竞争期间 | 退出 |
|---|---|---|---|
| Normal | 普通 mutex PI 宏关闭，SCX disabled | CFS 持锁者继续留在 fair class | 正常释放、唤醒等待者 |
| LockCoop Only | 同一原生镜像挂载 LockCoop，实际类为 EXT | 合格的锁依赖可使当前 EXT 持锁者在原预算内得到加片；FIFO 等待本身不会让其成为 RT | 等待解除后失去该依赖；主动注销使 SCX disabled |
| PI Only | PI 内核，SCX disabled | 真实 FIFO 等待转化为内核捐赠，持锁者 fair → RT | 捐赠解除后回到 fair/base |
| PI + LockCoop | 相同 PI 镜像挂载 LockCoop | 无 RT 捐赠的普通 EXT 工作可按原策略加片；发生实际捐赠时 EXT → RT，该期间不产生被测锁上的额外加片 | 释放撤销捐赠后回 EXT/base；注销后 SCX disabled |

PI 配置位不能在同一次启动中翻转。SCX 可加载、注销；内核的实际类切换发生在同一持锁任务身上。四臂不声称已实现按负载自动热切换内核镜像的控制器。

内核使用 repo 既有四核 mutex 两个宏位镜像的相同源码，仅追加测试参数 solo。单个调用线程固定在 CPU0，对一把私有普通 mutex 做 32768 次获取/释放；首批预热，五批测量。每靴取五批 wall/CPU 每对中位数，对四个冷启动 block 做比较。墙钟是客体 HPET 单调时钟，任务 CPU 时间来自 task_sched_runtime；VM 调度、追踪器及计时开销均未扣除。每靴还执行八次三角色普通 mutex 反转和同一个现成 pthread convoy。正式性能矩阵关闭 ringbuf 导出，两个额外追踪客体专门核对真实动作。通过时间窗内的缺乏重复加片、进入 RT、退出后归还基础优先级来验证协同；没有调用 tick 的 RT 任务不要求出现逐次 skip 事件。

run.py 的全矩阵执行基于已有路线审查实验的四阶 Williams 顺序。coop 和 both 都对同一调度器以 --mutex-pi 开启适配，即使内核为宏关也能观察原生普通等待。solo.inc 仅加入临时测试内核，不进入系统产品。

当 --mutex-pi 开启时，若普通 mutex_lock 与 mutex_unlock 的 BTF 原型确认均为 void(struct mutex *)，本阶段候选使用两处 entry 和一处 exit 的直接 tracing 链接。loader 报告 MUTEX_ORDINARY_LINK 三条记录。LOCKCOOP_MUTEX_KPROBE_COMPAT=1 可要求普通调用使用原 kprobe/kretprobe 路径；该环境变量不改变调度策略、内核同步语义或已有 interruptible 的 BTF 选择。普通默认未启适配的内核路径保持已有 profile 选择。
