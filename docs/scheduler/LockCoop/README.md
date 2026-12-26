# LockCoop · LockBoost · LockNest

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。

[调度与观测](../../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) · [加载器](../../../src/lockcoop/src/sched_ext/scx_lockcoop.c) · [PI 头文件](../../../src/lockcoop/src/sched_ext/include/scx/) · [clean C 实验](../../../tests/cooperation/README.md)。

LOCKCOOP_LOCKDEP_PROBES 只在明确指定的调试配置中启用。默认构建维持历史符号路径。6.18 的 contention_begin 只接收明确的 MUTEX、READ、WRITE 类别，排除 SPIN 和 RT 组合。全局标志仅用于分流，实际关联要求同一对象、任务、角色和后端 guard。无重复加片的判断限于已测窗口。[LockNest 既有位置验证](../../../evidence/proj63/2026-12-07-nest-placement/)与当前 C 组运行分列。
