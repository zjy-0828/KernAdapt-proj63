# RT mutex 自适应自旋的分支见证

独立诊断靴沿用 K 的冻结 ELF、同一 slow-pi 内核及原生 PI 对照，顺序 BK/KB。sha256 为 7a1a5b6f0a04a92604d63508e5c8fb8a72532584c9dd00d9e651a969c351837c 的 bzImage 与 multiuser-E/arch/x86/boot/bzImage 一致。生成器还对照该构建的 vmlinux 反汇编检查探点目标。函数 rt_mutex_slowlock_block.constprop.0 内，+0xec 进入内联 owner 自旋检查前的 RCU 读区；+0x36 标记退出后调用 rt_mutex_schedule；+0x133 标记 owner 已变化，随后重取 wait_lock 并重试。所有地址均避开 PAUSE 及循环回边。探点只在本镜像上有此解释。注册在独立客体内，按 H TID 过滤、每 16 个请求采一个；禁录期间挂载探点仍有开销，正式统计使用独立无探点客体。

4 靴、32 个捕获的私有 PI 锁调用全部匹配同一 H 的入/出边，B 的 16 次全入 sleep 出口，K 的 16 次全入 retry 出口。每次只进该逻辑一次。B/K 的两边界间墙钟中位数各为 53.5/241.0 µs；所有区间内均无 H sched_switch 切出。H 获取锁的线程 CPU 样本中位数为 117.1/299.8 µs。边界时长含条件检查、探点、可能的中断或虚拟化停顿；没有测得 PAUSE 的次数或专属 CPU，无法把两中位数之差直接算成自旋成本。owner 首次比较就已变化也可能走 retry 出口。上层已验证真实捐赠与恢复。

从仓库根目录将 raw.tar.gz 解压到空目录，运行 python3 tests/proj63/pi-completion/h-futex-spin-results.py 临时目录/spin-diagnostic，输出应与 branches.csv 相同。原始计划里附每个输入摘要及 QEMU 命令；诊断源由 h-futex-spin-probe.py 在已有 h-futex-profile.py 输出上生成。结果仅作机制诊断。
