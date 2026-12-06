# 普通 EXT 持有者与六名真实的同锁等待者

夹具与原来的八轮 FIFO 翻转场景一起内建到测量客体。先启动原 LockCoop 的全量 sched_ext 调度，再从 CPU0 触发以下 sysfs 参数。本夹具只使用内核公开的普通 mutex，保持既有产品补丁与策略阈值。

```sh
taskset 1 sh -c 'echo 1 > /sys/module/proj63_mutex_action/parameters/run'
```

每轮先创建并绑定所有普通线程，CPU1 上的 L0 获锁并开始工作，CPU0 收到持锁信号才唤醒 CPU2/3 上的 W0 至 W5。L0 的循环按调度器周期 tick 自身累积的执行时间（至少64 ms）结束。工作批次之间读取已更新的计数器，不调用调度器强制记账，也不等待实际等待者入队、授予或采样。第1、3轮在六方请求已发出后另唤醒同核普通计算线程 C0。其余两轮 CPU1 没有夹具竞争者。客体配置为周期 tick、HZ=1000。各角色共享基础优先级120。

`P63ACTION` 给出 owner TID、内核锁地址、公开持有区间、实际调度类和优先级、运行时间，以及竞争线程工作量。`P63WAITER` 有每名等待者的请求、获取、释放返回和首次观察到的睡眠时刻。睡眠采样在 CPU0 异步读取请求标志，逐人取时间戳，再读 on_rq、不可中断状态与持有者工作结束标志；轮询看到的人数只是这次采样覆盖，等待树顺序须另据权威事件判断。观测端应核对相同 public lock、owner TID、waiter TID、请求和持有窗口，并记录实际调度器回调上的 slice 增量。单靠合计数或本夹具输出无法证明执行了提升。

已有 `route-observer` lab 可作为构建输入。脚本复制独立源码树，核对原 FIFO 源码并要求新旧同一臂的完整 .config 字节相等。运行本地复核可使用如下入口。

```sh
tests/proj63/route-mutex-action/build-images.sh "$route_observer_lab" "$new_lab"
python3 tests/proj63/route-mutex-action/audit.py --pi 1 "$serial"
```

[功能先导原始证据、失败样本与结果](../../../evidence/proj63/2026-12-07-mutex-action-fixture/README.md)

带决策事件的串口可用 `audit-actions.py --pi 0|1 <serial.txt>` 逐轮重建。输出包含真实加片数、单次增量、发生的回调、当时至少四笔活动等待的次数与同核竞争者的实际运行批次。要从已建夹具的原生配置只启用 `CONFIG_PROJ63_MUTEX_PI`，运行 `build-mutex-only.sh <action-lab>`。该脚本对完整配置差异逐行断言后才编译。
