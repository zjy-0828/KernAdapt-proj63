# 真实 PI 校验代理的线程 CPU 分解

独立诊断，CPU 16/18/20/22。基准源为 526c301 的 fixture.c，B/C/G 分别使用该轮已知的 Linux PI、学长原版、整段 CPU 预算和缓存身份方案。独立编译控制及探针程序，正式夹具未改。控制及探针各两次冷启/臂，顺序 BCG/GCB/BCG/GCB，12/12 完成。探针按请求、按线程采集 CLOCK_THREAD_CPUTIME_ID，每个线程段用同一线程内时间戳相减。所有新增逐请求日志延迟到正例窗口结束后再输出。原正式夹具自身日志在窗口内。

boots.csv 中时间单位为 ns/请求。L_reference 是参考页校验，prewait 等待 W 休眠，donation_check 包含取得锁、通知 H、检查 owner 字及真实捐赠；publish 包含统计读取、预算与注册；completion 包含唤醒与等待；unlock_verify 包含解锁、等待 H 与正确性校验；retire 包含统计和票据退休；log 是正式夹具原有逐行输出。H_lock 包含系统调用、阻塞与返回的线程 CPU（不含离 CPU 等待），H_unlock 在 H 发出完成信号前结束。W_notify_prep 在发通知之前结束，不是通知 syscall 成本；循环头及信号等其余 CPU 可以通过全窗线程 CPU 与已覆盖片段之差审视。W_enter/notify_prep 很短，时间戳开销不可忽略。进程 CPU 包含 BG；没有直接测 BPF 自身的执行时间。

G 两个诊断靴平均的 L 发布为 11.6µs，捐赠检查 237.8µs，完成 121.6µs，解锁与检查 190.6µs，记录 29.2µs；H_lock 377µs，W 校验17.1µs。原夹具/诊断夹具整窗进程 CPU µs/请求，B 746/913、C 22048/21997、G 4268/1845。这里测得的是打开诊断后整项运行的变化，包含调度与宿主噪声；每臂只有两对，尤其 G 无法从差值估计固定探针成本。数据不足以称票据发布为主要 CPU 瓶颈。

从根目录解包 serials.tar.gz 到空目录，再运行 python3 tests/proj63/pi-completion/segment-replay.py 解包目录，输出应与 boots.csv 一致。生成仪表化源可运行 build-segment-probe.py 输入fixture.c 输出probe.c；输入应从固定 526c301 获取。

J 使用 2bb29b3 的相同工作量，再跑两靴控制和两靴探针。在四个通过靴外保留一次启动失败（最初缺失 /progress 包装路径），不替换数据。J 探针两靴平均，L 发布相关段12.85µs、身份及捐赠确认348.01µs、完成等待线程 CPU 160.23µs、解锁及核验253.40µs、退休1.35µs、正式行日志41.49µs；H_lock 494.59µs，W 校验22.12µs。J 原程序／探针进程 CPU 2065／2515µs 每请求，观察到+21.8%差异。不同批次、波动与观察者效应下，无法凭这些数据宣称 J 发布比 G 快；诊断仅定位时间分布。

J 的 generation CAS 用于避免旧请求退休时误删已复用的槽，helper TID 哈希碰撞时发布失败需要回退。用户态以 release 发布，BPF 使用 READ_ONCE 检查状态然后读取 payload，领取 CAS 在读取之后；本机 x86 证据没有证明弱内存序平台的可见性。领取后的取消仍依赖真实工作线程完成确认。

独立追加 J 两靴（一控制、一诊断）。notify.csv 记录 128 次真实捐赠下分别围绕 sem_post、sem_wait、pthread_mutex_unlock、L 持有者核验的调用者 CPU。时间戳包含 libc 与内核实际花费在该线程的时间；POSIX semaphore 可走用户态快路，因此不能假设每次都发生 futex syscall。该诊断量到 W 发出完成通知和 H 发出完成通知的调用直至返回。跨通知的右端写入固定使用进入前保存的请求号，在线程 join 后导出。逐请求时间戳和两靴原串口在 notify-serials.tar.gz。
