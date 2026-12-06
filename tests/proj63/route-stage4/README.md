# 显式线程态读写锁与 LockCoop

接口是已有的 `struct proj63_thread_rwlock`。调用者处在线程上下文，使用 `proj63_thread_{read,write}_{lock,unlock}`。当 `CONFIG_PROJ63_RWLOCK_PI=n` 时临界期仍为原生读写自旋锁语义，不能在临界期睡眠。宏开启后，显式类型使用私有可睡眠 rwsem；可向可辨识的独占写持有者提供内核 PI。普通 `rwlock_t`、IRQ/BH、未包装调用保持原有实现。两名已持锁读者可以并存，这个接口当前不向私有后端的匿名读者承诺或伪造任务级捐赠。等待优先写者的所有次序或无饥饿均未得到证明。

### 两个独立开关

`CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE` 默认关闭。打开后仅为显式 API 产生具名函数入口，四个导出保持原可见范围。实测两臂均开启该诊断入口，只有 `CONFIG_PROJ63_RWLOCK_PI` 不同。另一控制为 LockCoop 的 `--thread-rwlock-pi`。它实际在同一 BPF 调度器对象接收公开调用、真实慢路进入/结束、获取返回、捐赠与恢复。缺少具名入口的旧镜像不能用这个新增选项。不开新选项时这组探针不装载。适配器默认关闭。即使采用 stats-only，只要打开集成，仍会在热路径挂探针、读取内核对象、维护 map 和计数。在部署前应按业务需要测量开销。逐条记录另加 `--thread-rwlock-pi-trace`。实测命令：

```sh
scx_lockcoop --sync-path-profile futex --boost-profile short --stats-only --thread-rwlock-pi
```

另加 `--rwsem-pi-trace` 可同时跟踪独立普通 rwsem。适配器以公开 typed 调用的地址、任务、模式去除同私有后端读 slowpath 的重复。在自旋后端用可见公开写成功/释放配对识别写持有者，地址指向 BTF 解析的 arch 授权对象。该观测只证明进入原生竞争慢路径，不能给出每轮自旋次数。PI 后端另核唯一独占 gate、真实任务出生时间、donor 实时的 `pi_blocked_on->lock/task`。同一 owner 已经是 RT 调度类时不会再因这条边追加 SCX 时间片。离开或重新获得时不保证把既存等候者转记到下一代 owner。仅实证过原 tick 上对普通 EXT 写持有者实际增加 500000 ns。其余动作站点不能据此列为实测。

### 复验

从仓库根运行 `make show-proj63-thread-rwlock` 展示已测轨迹，`make replay-proj63-thread-rwlock` 解包并重新验收八个客体。运行 `make demo-proj63-thread-rwlock` 现场启动宏开镜像。执行 `tests/proj63/route-stage4/demo.sh live NEW_OUTPUT off` 可独立启动宏关镜像。原始及输入在 `evidence/proj63/2026-12-07-route-stage4`，三臂 lean 时延的原始启动、单写者/读者公平窗口及控制由相邻的 `2026-12-07-route-rwlock` 单独保留。

从经 SHA 核验的 Linux 6.18 源归档运行：

```sh
bash tests/proj63/route-stage4/build.sh linux-6.18.tar.xz NEW_KERNEL_DIR /path/to/stage3-writer.config
bash tests/proj63/route-stage4/rebuild-tool.sh /path/to/6.18/tools/sched_ext NEW_TOOL_DIR
```

`stage3-writer.config` 在阶段三最终 `inputs.tar.gz` 的 `inputs/off/config`；两套正式镜像与配置另在本阶段完整归档。使用原 WSL 的 LLVM、bpftool、libbpf、内核工具链及 optional overlay；仅更改原工具链兼容的三个 kfunc 名称。内核保留原看门狗。调度端实时测量使用六 vCPU QEMU TCG，不能替代实机尾时延或 PREEMPT_RT 实测。PriChain 的读写互斥锁仅作公开接口和归属参考，见仓库 `docs/proj63/PriChain对照与指标核验.md`。未复制其首读者代全体持有互斥锁的实现，没有把其自报比率列入本轮结果。

编译器对功能夹具的三个独立短句给出 `-Wmisleading-indentation`；每个循环或条件实际执行的语句已由实码和双臂输出核实。未把编译警告隐藏或当作可跨架构的运行保证。

本阶段正式调度器的产品源版本为 `77cd042`。重建时须匹配 WSL 编译器、原依赖和目录中的实编输入；异机功能复现无需假定带调试信息的二进制必定逐字相同。
