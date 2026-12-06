# 普通 rwsem 与 LockCoop

`--rwsem-pi` 在 KernAdapt 原 LockCoop 中跟踪普通 `down_read`、`down_write` 和 `down_write_killable`。不加此选项时不加载这组等待与 PI 程序。`--rwsem-pi-trace` 另外开启逐事件记录，用于个例和演示。Linux 6.18 的三种实测配置均可使用 `scx_lockcoop --sync-path-profile futex --boost-profile short --stats-only --rwsem-pi`。隐式 profile 同样采用 futex，保留原用户态锁路径。显式 full profile 涉及原调度器其他内核符号，本轮没有验证其适用于所有内核。

## 对象与动作

每次公开获取调用绑定任务的 TID、出生时间、读写模式与公开地址。原生只在写持有状态有独占 owner 时注册该依赖。PI 后端的写者须已占有独占计数，仅握住 rtmutex 准入门等待活跃读者的写者不算独占 owner。对选择读者 PI 的实例，两个槽分别需要登记的 task 与真实 guard owner 一致。RT 捐赠还要核查 donor 的实时 `pi_blocked_on->lock` 与 `->task`。撤销事件本身没有 donor 时，关联的是该 owner 前一条已经证实的边。新 donor 替换独立计数。

确认的边进入原 LockCoop 等待路径。原策略准备分配时间片时还要复核当前持锁者、持锁世代、此世代同底层对象仍活跃的等待数及 RT 状态，再由原预算逻辑决定。普通等待者观察表有 4096 项，不驱逐须撤账项；满时拒绝新登记。持锁世代由独立递增序号产生。世代和活跃数在同一个 64 位字上以 CAS 同时验证；序号饱和或无法可靠撤账时停止本次挂载后续的读写信号量加片。活跃数或身份缺失时禁止沿新路径加片。取消、公共返回、进入下一个真实 guard 都结束已登记的旧边，写降级终结原写持锁世代。地址相同的内部自旋锁可能额外产生成功的 contention_end；公共接口返回和实际负 errno 用于区分操作结局。有限的片额不会在取消时回拨，测试核查取消后是否又产生新的加片。

## 演示和重放

从仓库根目录运行 `make show-proj63-rwsem` 显示已测 H、L、公开锁、等待/捐赠/撤销时间与真正的动作。运行 `make replay-proj63-rwsem` 从压缩原始串口重算所有 9 个功能及 18 个计时客体。`make demo-proj63-rwsem` 使用归档内核、同一调度器和根文件系统现场启动选择读者 PI 的客体；串口保存在新建临时目录。也可运行 `./tests/proj63/route-stage3/demo.sh live NEW_DIR native` 或将最后一个参数改为 `off`、`on`。

实测平台为 x86-64 QEMU TCG、6 vCPU、1536 MiB、HPET、SCHED_CLASS_EXT 与 BTF。整个虚拟机进程可以在 WSL 可见 CPU 12、14、16、18、20、22 中调度，未宣称每个 vCPU 固定一颗主机核。默认 `QEMU_LAB=$HOME/proj63-vm-stage1`，沿用 `tests/proj63/mutex-vm/run.py` 的本地 QEMU 安装。需要新的本地输出目录，不需要网络、推送或更改主机调度器。

## 重建和增加区组

1. 解开证据目录中的 `inputs.tar.gz`，得到 `inputs/{native,off,on}/config`、镜像、实编源码指纹、调度器和 initrd。
2. 运行 `bash tests/proj63/route-stage3/rebuild-kernels.sh linux-6.18.tar.xz NEW_KERNEL_DIR EXTRACTED/inputs`。脚本校验上游 6.18 归档的 SHA-256，叠加仓库已有 ordinary-mutex、ordinary-rwsem、reader-pi、reader-fast 与 writer-progress 补丁。三臂 mutex PI 均关闭。原 stage1 编入内核的默认关闭夹具保留。native 关闭普通 rwsem PI；off 仅开写者 PI；on 再开启读者 PI。三内核采用相同来源且有效配置逐个相差一个选项。新机器的编译器和绝对调试路径可能改变二进制哈希，精确重放使用归档镜像。
3. 调度器使用 `bash tests/proj63/route-stage1/build-tool.sh "$PWD" "$HOME/wsl-sched-ext-6.18.58.1/source/tools/sched_ext" NEW_TOOL_DIR`。原项目的 `scripts/build-kernel.sh` 已安装新增头文件。目标 WSL 工具链沿用该既有构建入口记录的三处 6.18 kfunc 命名适配。
4. `batch.py freeze --suite latency --id NEW_ID --out NEW_BATCH --kernels NEW_KERNEL_DIR --tool EXTRACTED/inputs/scx_lockcoop --initrd EXTRACTED/inputs/initrd --qemu-lab "$QEMU_LAB" --qemu-tools tests/proj63/mutex-vm` 冻结输入。然后用 `batch.py run --out NEW_BATCH` 依次启动，`batch.py replay --out NEW_BATCH` 重新计算。功能矩阵将 suite 改为 `functional`。所有脚本通过 Python 3 调用即可。

## 适用范围

普通读者没有一概获得个体 PI。被选择的两个真实 guard 顺序服务；溢出者、未选择实例、原生匿名读者不被当作可证明的单个受益者。读槽受捐与普通 EXT 写持有者获得额外片额是两项单独的实测。仅实际到达的动作站点可作动态结论。普通读锁的 trylock/non-owner 转交沿用原业务语义。这里没有验证 PREEMPT_RT 或 IRQ rwlock 的新动作，也不推断应用数据库收益、实机时延或全局无饥饿。

## 采样全程在线

四个 250 ms 窗口各有五个 FIFO 工作线程。先全部创建并绑定，再唤醒五个线程，沿用原就绪条件和公共起点。等候初始门的线程不会阻止尚未创建的同窗工作线程就绪。真实内核的看门狗与测量热路径保持原样。每靴严格要求唯一一次调度器挂载、工作负载前后都为 enabled/lockcoop、完成后主动卸载。初版中途回退的原始样本仅用于逐段分析，位于 historical-r3/。

若要逐字对应本阶段交付的调度器，请使用本地提交 `d2aa7cd` 的源版本，或直接取证据中已冻结的 ELF 与内核。后续阶段向同一产品又加入了可选入口，仓库当前 HEAD 不保证重新链接得到原二进制。
