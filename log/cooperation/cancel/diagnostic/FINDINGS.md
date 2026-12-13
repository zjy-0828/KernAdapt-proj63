同一诊断镜像、同一完整 C 配置、相同触发入口的两次在线冷启动，分别观测了持续运行与睡眠持锁读者。持续运行组失败原始串口 SHA256 为 eca656c8c2b747d6e0838308d136c29cda4737949e772dffcdd7a6196a62ad11。睡眠组通过串口 SHA256 为 46d7011e8af60917facd8910aaf917056ec1dda81beb8771517d81b3d97d8d19。

持续运行组的三个 kernel 快照均显示 writer onrq=1、oncpu=1；发信号后及超时点 SIGKILL pending=1。两个快照的等待边和 gate 地址相同，首个读者的有效优先级仍为 19，controller 因收不到 writer_done 触发原始 5 秒断言。远端正在运行的任务栈仅给出带问号的回溯，不能用来断定该五秒期间每条执行指令。

Linux 6.18 kernel/locking/rtmutex.c 的文件 SHA256 为 283f203dd3d8fc9d5c2fba93b28bd484578f10ad01a0f31355bc3d552bac80de。rt_mutex_slowlock_block 的第 1628 行检查 signal_pending_state，第 1645 行进入 rtmutex_spin_on_owner。其第 1490 和 1507–1509 行检查持有者变更、owner 是否在 CPU、重调度及队首状态，循环内没有待决信号检查。这个路径与状态快照、待决信号、持续存在的 PI 边和睡眠组对照一致。数据支持这一机制解释，尚无自旋循环逐指令取样或内核修改对照，不能证明其为唯一原因。

普通 rwsem 的休眠持有者模式在写者已经 TASK_KILLABLE、off_cpu、off_rq 的前提下通过取消及清理。实际业务可使用有界临界区并保证读者独立释放，从而避免由取消决定持锁期的循环依赖。该原则不能保证任意持续运行持锁者均能在固定期限内响应 SIGKILL。5 秒限时及严格 lockdep 维持原值。冻结内核和被测锁实现均未更改。
