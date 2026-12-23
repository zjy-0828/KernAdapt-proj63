# 同一线程取消后重试普通 mutex

阶段一在原链式夹具中增加一次受争用的可中断成功返回。基线为 f4a2a12，夹具为 ca55549。普通 mutex 的持有者 L1 等待 L2 持有的 B。高优先级 H 两次调用 mutex_lock_interruptible(&chain_a)，第一次收到测试信号，第二次通过原有释放路径接管 A。调用、信号处理和重试均在同一个内核线程内。测试先从实际等待状态醒来并返回 -EINTR，再由 H 清除本测试的 SIGUSR1、通知控制线程，控制线程在撤销采样后开启第二次调用。两个完成量和第二次 TASK_INTERRUPTIBLE 的离队检查把重试与等待测试门区分开。事件 attempt_A 和 retry_attempt_A 标识一、二次调用；生产事件按 TID、地址与两段互斥时间窗匹配。H 在成功返回后与 unlock 后均读取 mutex_get_owner()。现有 chain_l1、chain_l2 的互斥协议与七案默认入口继续复用。

## 实测

环境为 x86-64 Linux 6.18、四核 QEMU TCG、1536 MiB；native 与 pi 两配置仅 CONFIG_PROJ63_MUTEX_PI 不同，镜像的普通 mutex/rtmutex 源文件与上一轮逐文件相同。适配关闭、适配开启、开启并跟踪三种模式各与两内核组合，每组合两靴。沿用前一轮 fixed-03.cpio 和 tool-03/scx_lockcoop（完整 SHA256 见 build-inputs.sha256）。每轮冻结计划、实际 QEMU 命令、镜像与串口摘要在 raw.tar.gz。各次启动均检查原负载前后 LockCoop 在线及正常注销关机。

| 批次 | 新重试专项 | 包含旧正控的完整判读 |
|---|---:|---:|
| formal-01 | 12/12 | 11/12 |
| formal-02，同镜像、同 ELF、同根文件系统 | 12/12 | 12/12 |
| 同一 PI 镜像另走早期启动参数 | 未启用重试 | 原七案 102 条事件通过 |

首批 08-native-trace 原 EXT 正控第 2 轮（从 0 编号），owner=233 的 work_end=3918604070 ns，第六个等待者 232 的 WAIT=3918986110 ns，晚 382040 ns。保留该靴与原审计失败；第二批重跑完整矩阵。第二批保留全部 84 个原场景和 12 个新场景，旧 FIFO 正控 32 条目标等待、原 EXT 同对象 532 次加片。四份逐事件串口各自零丢失、零 map 失败，八个打开适配的启动均取消 4 次、清理匹配等待 5 次、歧义 0。无逐事件输出模式只核对夹具与累计计数。宏关时两次真实等待、返回、接管及释放仍成立，受控链没有实际 PI 提升。单一配置和 QEMU 运行不支持吞吐或尾延迟结论。

下列实例取 formal-02/06-pi-trace。A=ffffffff82020280，B=ffffffff82020260，H=257、L1=256、L2=255。

| 纳秒 | 客体观测 |
|---:|---|
| 4047963547 / 4047977987 | 第一遍 H→L1、L1→L2 分别使 L1/L2 由 79 提升到 19 |
| 4048326167 / 4048344777 | 信号撤销使 L1、L2 从 19 回到 79，B 的直接捐赠者仍为 L1 |
| 4048369317 | 第一次公开返回 −4；有匹配等待，A 的实际 owner 仍为 256 |
| 4048500167 / 4048641137 | H 清空测试信号后 pending 为 0，控制线程随后开放第二次调用 |
| 4048954537 / 4049016747 / 4049571997 | A、B 两跳再次提升至 19；同一 H 在 A 上再次被观测为可中断睡眠 |
| 4049713777 / 4049937167 | L2 释放 B 恢复至 89；L1 释放 A 恢复至 79 |
| 4049984747 / 4050431547 / 4050453297 | 第二次公开返回 0 且实际 owner=257；H 的独立底层读取为 257，正常释放后读取为 0 |

## 回放与重建

从本仓库根运行。新镜像在 sysfs 后加载入口运行八案，驱动传 --retry。旧七案镜像继续使用原参数。新镜像早期入口仍运行七案。

```bash
e=evidence/proj63/2026-12-07-mutex-retry
old=evidence/proj63/2026-12-07-mutex-interruptible
( cd "$e" && sha256sum -c SHA256SUMS )
work=$(mktemp -d)
tar -xzf "$e/raw.tar.gz" -C "$work"
python3 "$e/history.py" "$work" | diff - "$e/boot-history.txt"
python3 tests/proj63/route-stage1/audit.py "$work/formal-02" "$work/replay"
python3 tests/proj63/route-stage1/check-negative.py "$work/formal-02" | diff - "$e/negative-controls.txt"
tar -xzf "$e/kernels.tar.gz" -C "$work"
tar -xzf "$old/inputs.tar.gz" -C "$work" frozen/fixed-03.cpio tool-03/scx_lockcoop
python3 tests/proj63/route-mutex-interruptible/run.py --retry "$work/new-matrix" "$work/kernels" "$work/frozen/fixed-03.cpio" "$work/tool-03/scx_lockcoop" "$HOME/proj63-vm-stage1"
python3 "$e/early-compat.py" "$work/new-early"
```

本机 QEMU 路径及从源码构建所需的 Linux 6.18 底座沿用旧 README。独立全量构建入口如下。本轮实际使用旧 kernels-reuse 的独立副本增量构建；源和输出路径会影响重建产物字节，精确复验使用本目录封存镜像。原版 LockCoop、Linux 锁和既有夹具沿用原许可，新增夹具与审查的工具参与见[团队说明](../../../docs/AI辅助开发说明.md#ai-辅助开发)。

```bash
bash tests/proj63/route-mutex-interruptible/build-images.sh "$HOME/proj63-vm-stage1/route-mutex-action-r1" "$work/rebuilt-kernels"
```
