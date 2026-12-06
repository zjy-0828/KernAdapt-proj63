# 旧测量与实际内核指令

本路径保留两份优化前后 perf 开臂真实 vmlinux 的符号、反汇编、文件 SHA-256 及对应源码哈希。旧版从 team.perf.R2/build-rwlock 取样，新版从 team.rwlock-opt.R3/perf/build-rwlock 取样。指令和地址仅对应此 x86-64 构建。

- 旧 down_write 跳至 rwbase_write_lock。取得 rtmutex 后先清 READER_BIAS、进入 rt_mutex_pre_schedule 并获取 IRQ-save wait_lock，随后才判断是否需要等待读者。旧 up_write 也进入 _raw_spin_lock_irqsave，对读数执行 lock xadd，退出 _raw_spin_unlock_irqrestore，再 cmpxchg 释放 rtmutex 或进入 rt_mutex_slowunlock。
- 新 proj63_thread_down_write 的第一条 lock cmpxchg 在取得 rtmutex，失败仍进原 rt_mutex_slowlock。第二条 lock cmpxchg 在读者计数上尝试将 0x80000000 变为 0x40000000，成功直接返回。失败分支保留 lock subl、调度准备、IRQ-save wait_lock 和等待读者。此次性能夹具只对目标 rwlock 做写锁操作，持有 rtmutex 后没有活跃读者，满足空门条件。此判断来自固定输入和锁的不变量。
- 新 proj63_thread_up_write 使用 movl 恢复 0x80000000，随后用 lock cmpxchg 释放 rtmutex。有等候者时仍走 rt_mutex_slowunlock。x86-64 上 release store 可生成为普通 mov；跨架构保证来自源码的 atomic_set_release。新 up_read 仅在末读者锁内决定是否需要唤醒。通常读者仍执行原有的原子减法。
- [历史串口的同一轮分解](../../2026-12-06-rwlock-diagnosis/)覆盖旧正式和独立两批。开臂第 127 秩的同一轮在两批均已获得优先级提升。受控交接的末段计时包含整个释放、高优先级线程调度和后续获取，串口不能独立分辨每一段。上面能够直接确认被删除的固定写者工作，其对最终延迟占比仍要用新旧同期数据评价。
