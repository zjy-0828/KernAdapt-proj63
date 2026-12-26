# 普通 rwsem 写者快路径与读者准入

本目录的构建器把同一份观察夹具编入 disposable Linux 6.18 客体。产品补丁位于 `kernel/patches/proj63/rwsem-writer-progress.patch`。它与读者快路径补丁按 `ordinary-rwsem-pi`、`rwsem-reader-pi`、`rwsem-reader-fast`、`rwsem-writer-progress` 顺序应用。原有构建命令可继续复现历史版本。

## 生效范围

普通 `CONFIG_PROJ63_RWSEM_PI` 写者仍先持有真正的 rtmutex。若没有持读者，单次 acquire CAS 将读计数从开放空闲值转为独占值。释放时，观察到 gate 的 owner 没有 waiters 标记可走 release store，再按原有 rtmutex 语义放行。延迟到达的末读者在 wait_lock 下重新核对读计数仍为零，随后才取 owner 并唤醒。普通未选择实例使用原有读慢路径，保留写者快路径。

`DECLARE_RWSEM_READER_PI(name)` 或 `init_rwsem_reader_pi(&sem, &bank)` 同时选择有限批量读者准入。开、关读者 PI 宏的两个已打补丁的臂采用相同批次策略。选中的动态 bank 必须专属该实例且覆盖实例及所有用者的整个生命周期。每个普通写者 PI 实例多一个可空侧表指针。只有选择的实例分配两条队列。静态侧表首次进入慢路径时在原 rtmutex 的 wait_lock 下初始化。已有的读者捐赠选择契约仍要求登记的 blocking reader 由同一任务释放。

已阻塞的普通读者在原 rtmutex 等待树中维持 PI，同时在同一 wait_lock 下进入准入队列。写释放、降级或关闭读门后的取消最多为四名尚未获服务的排队者预记读份额，在发布读门时一次计入。读者取锁后会从队列撤出。已获准者即使没能取到目前的 rtmutex，也能按原生 remove_waiter 规则移除自己的 PI 等待并消费读份额。取消操作若先于授予则撤回队列项并返回负错误。已授、尚未被写者收回的份额优先于信号，成功返回后由正常 up_read 释放。

每份预留自发出时产生固定的 2 ms 单调时钟截止。等待排空的写者使用绝对 hrtimer 唤醒，虚假唤醒不会续期。尚未消费且过期的份额在同一 wait_lock 下扣回，读者保留原有 PI 等待，并按该批原相对顺序移到准入队尾。可运行的后续读者因此能获得下一次服务机会。若当时没有写者需要回收，调度稍迟的读者仍能消费已有份额。写者实际恢复时间还受内核调度影响。

该时限只针对尚未消费的预留。已经取得读锁或已经提交消费的读者仍可以推迟后续写者。底层写者之间继续按 rtmutex 优先级竞争。每批上限、定时回收及有限试验都不足以证明任意调度条件下无饥饿。

## 功能及性能入口

从仓库根目录运行，指定独立的新目录。baseline、head 输入分别为本轮证据保存的 R2、R3 中间补丁，reclaim 使用当前 R4。调试构建直接保存冻结的夹具、补丁、镜像、配置以及源码指纹。判定器核对实际 FIFO、PI 树、owner、读计数、有效优先级、工作完成与排空。

```sh
q=/home/zhoujingyi/proj63-vm-stage1
t=tests/proj63/rwsem-progress-vm
bash "$t/build.sh" "$q/cache/linux-6.18.tar.xz" "$q/my-progress-r4" reclaim
python3 "$t/run.py" --lab "$q/my-progress-r4" --qemu-lab "$q" --mode reclaim --out "$q/my-progress-r4/boots"
python3 tests/proj63/rwsem-progress-check/judge.py --mode reclaim --reader-pi 1 --lockdep 1 --expect 3 "$q/my-progress-r4/boots/"*.serial.txt
```

标准功能三臂使用 `auto-reader-vm/build.sh ARCHIVE LAB --optimized`。目标机准备使用 `auto-reader-target/target.py build --optimized` 加其原有必填参数。标准相对吞吐/等待测量沿用相同 C 与 PID1。性能构建器可选 `--optimized`、`--writer-only`、`--reader-only`。冻结协议时可使用对应的 `--stack optimized|writer-only|reader-only|original` 核实已记录的补丁身份。
