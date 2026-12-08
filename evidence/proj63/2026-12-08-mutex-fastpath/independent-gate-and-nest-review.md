# Enqueue 与 CPU 放置复核

只读对照了 72f4570（urgent gate）与 b545b01（idle-prev），并对照 Linux 6.18 的 sched_ext DSQ 插入与 idle claim 实现。复核人负责普通 mutex 慢路工程，未实现上述两项改动。

**Boost。** pi_gate_urgent 默认关闭，用户态拒绝未开启 mutex PI 的组合。lockcoop_enqueue 先执行原有的持有者置信度、等待者数、锁类别、压力有效期及 1 ms 间隔检查。新分支仅作用于普通内核 mutex 的候选；lc_skip_slice 复用实时 owner、同锁捐赠链及有效 RT/DL 类保护。拒绝时 owner_urgent 保持 false，因而不提前 vtime、不写 last_owner_kick_ns、不发起该路径的抢占 kick。准入后原睡眠持有者的 slice 写入仍会独立复查。STAT_URGENT_OWNER_MARK 属于候选标记，不能作为实写、dispatch 或拒绝的证据。两个分开的实时检查间允许所有权变化；本实现未将用户态观察与后续调度操作变成原子操作。未发现这段新分支可绕开原限制。综合 ELF 两次严格 trace 和两次无 trace 性能 boot 的专用拒绝计数均为 0，当前覆盖没有观测到门控命中，不能提交“减少了 X 次抢占”的实测结论。

**Nest。** lockcoop_select_cpu 继续要求已登记 waiter、启用 Nest、锚点不过期且在允许的 cpumask 中、满足成熟度；prev_cpu 与锚点不同时才尝试新分支。复用的 dispatch_prev_cpu_if_idle 验证 prev_cpu 非负并在亲和集合中，通过 scx_bpf_test_and_clear_cpu_idle 原子领取空闲标记，成功则向该 CPU 的本地 DSQ 插入并立即返回；领取失败继续原路径。按该代码路径每次 select 调用只插入一次。idle 标记是最佳努力的瞬间观察，不能据它保证任务实际在该 CPU 运行或降低迁移。该分支位于 adaptive cooldown 与 anchor backlog 检查之前，匹配时改走合法的上一个空闲核，原本的 anchor 接纳/拒绝计数相应不能直接比较。默认开关关闭时原调用者仍以 adaptive_nest 控制此前的回退。综合 trace 证明同一 ELF 可运行；idle-prev 的命中与实际 placement 应以相应专门夹具数据为准。

**持有者真实运行时间。** 解析现有 proj63_mutex_action 正常 EXT 持有者夹具的 P63ACTION.cpu_ns。它从 task_sched_runtime(current) 起算，至调度 tick 已记入的 current->se.sum_exec_runtime，固定预算 64 ms。综合 E 的 PI/native 单次严格 boot 各四轮，中位值 64.363/64.565 ms；历史冻结 D 的 PI/native 单次 trace 分别为 64.588/64.552 ms。逐轮同锁地址、owner TID、调度账户与持锁墙钟为 actual-owner-runtime.csv。该夹具主动执行至固定运行预算，不能将差异解释为更快完成固定工作。原 FIFO 八轮反转夹具仅记录 ns_low、ns_unlock 等墙钟，未记录该 FIFO 持有者的 task runtime，给出的反转等待时延亦为墙钟。
