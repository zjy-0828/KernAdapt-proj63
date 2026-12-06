# 普通 rwsem 批次交接的独立调试夹具

此夹具使用同一个显式选择的普通 rwsem。读取等待树和链表时持有原 rtmutex 的 wait_lock。每个线程都走公共 down/up 接口，读写者检查临界区互斥以及前一写者留下的数据。

| 客体参数 `proj63.rwsem_progress=` | 运行的对照 |
|---|---|
| `baseline` | 旧版只预记账。中优先级 M 运行期间，H 持有 rtmutex 并停在一份尚未兑现的读引用上。 |
| `head` | 2 ms 到期撤回，旧的四名读者回到队首。下一次写释放仍没有选中另一个 CPU 上可运行的第五名读者。 |
| `reclaim` | 到期的四名读者按原相对顺序回到队尾。下一次写释放时，第五名读者拿到读锁，M 此时仍然运行。 |

普通批限场景让六名读者依次进入真实 rtmutex 等待树和 FIFO，检查首批四名、迟到读者与更高优先级写者的顺序。另有授予前的 killable 取消、授予后有信号且预留仍有效、downgrade 加两名共享读者、单独任务的失败写 trylock，以及读者退出后由不同任务归还 non-owner 引用。每个场景结束时核对计数、等待树、FIFO、登记槽与临界区均已清空。

控制线程在 CPU0，低读者及 FIFO45 的 M 在 CPU1，FIFO80 的首名写者在 CPU2，FIFO90 的后到写者在 CPU3。第五名可运行读者在 CPU0。为精确观察某一批，短暂将另一个 FIFO95 工作线程固定在相应写者 CPU 上，随后显式停止。M 的进展通过独立计数确认。串口的 `medium_observation_ns` 是整段观察耗时。申请预留的 2 ms 从授予时刻起算，观察耗时还包括线程调度和观测代码。

在已经应用相应产品补丁的临时 Linux 构建树运行安装脚本，使用正常的内核构建与 QEMU 启动命令，保留实际配置、镜像摘要、完整命令和串口。至少需要四个在线 vCPU 和 `CONFIG_PROJ63_RWSEM_PI=y`。正式计时客体始终使用原固定负载。

```sh
bash tests/proj63/rwsem-progress-check/install.sh "$scratch_source"
python3 tests/proj63/rwsem-progress-check/judge.py --mode reclaim --reader-pi 1 --lockdep 1 --expect 3 boot-1.serial.txt boot-2.serial.txt boot-3.serial.txt
```

串口判定器要求指定版本和期望启动数，核对锁保护下的身份、预记数、逐阶段线程签名、中优先级任务进展和正常关机。预留一旦在等待锁内被消费就成为真实读引用。该夹具对未兑现的预留给出有限调度对照。已消费且长期持有的读引用仍可阻塞写者。
