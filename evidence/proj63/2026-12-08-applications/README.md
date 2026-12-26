# 普通 mutex 观测优化的应用验收

2026-12-08，WSL 2，x86-64 Linux 6.18 客体。研究保留两项可选实现：争用后才进入普通 mutex 加锁探针，以及在公共解锁探针内部提前跳过可确定无关的状态查询。证据支持降低无争用观测成本。当前没有一项真实应用通过事先登记的吞吐、尾延迟、CPU 与功能联合门槛。应用默认配置保持冻结版本。

## 结论和适用范围

| 工作负载 | 比较和结果 | 判定 |
|---|---|---|
| 无争用普通 mutex，TCG，同内核、同 ELF、ABBA 两轮 | 已有慢路方案每对 1850.30 ns，加释放过滤为 862.11 ns，降低 53.41% | 此机制在本地微基准有效。样本为 4+4 次冷启动 |
| 源码缓存恢复，KVM，705 个真实文件，逐文件 SHA-256 | 筛选 E 比原组合 D 快约 13.5%；独立八个 A–E 五组区组 40/40 通过。配对平均耗时的中位比值为 +4.26%，P95 +8.48%，P99 +6.32%，CPU +4.50%，RSS 相同。对仅 PI，耗时 −2.36%，P99 +17.46% | 未通过；单独诊断中，D 的加锁入口和返回各 520 次，E 两者均为零。三至五秒实际工作中这两个程序的节省只在毫秒量级 |
| Nginx 1.18 短连接探活，KVM，2 workers、8 客户、每靴 16384 个验证响应 | 慢路相对原组合的完整筛选为 9415 对 10080 请求/秒。独立消融使用相同内核及 ELF，开启/关闭过滤为 9585 对 9670 请求/秒，P99 为 1.022 对 1.210 ms，P99.9 为 1.422 对 1.509 ms，整机忙 tick/请求降低 10.56%，worker tick/请求降低 20%，最慢客户端完成时间增加 0.88% | 两次未达预登记的吞吐 +5% 筛选门槛。CPU 和时延是单对观测。诊断靴记录 72906 次空释放、205 次仅持有者记账和 223 次完整路径，均为整靴计数；零降级、零实际 FIFO 捐赠 |
| MariaDB 10.6，八客户端，同一 ELF 释放过滤 | 九靴均通过；相对未过滤，吞吐配对变化 +33.06%、−24.83%、+641.07%，中位 P99 −42.77%、CPU/事务 −24.85%。相对同内核仅 PI，TPS −49.75%、P99 +35.89%、CPU/事务 +101.49% | 未通过稳定性和仅 PI 对照。不可将 +33.06% 单独作为项目收益 |
| SQLite FULLMUTEX 共享连接，八客户端 | 九靴均通过数据检查，相对原组合吞吐三组均提升，中位 +4.42%，P99 −11.75%；相对仅 PI 的配对吞吐 −41.15% | 未达该协议的 +10% 吞吐门槛 |
| MariaDB 与两个后台哈希任务 | 九靴均通过。优化组合相对原组合 TPS +39.52%、P99 −25.03%；相对仅 PI，数据库 TPS −64%、P99 +105%，后台吞吐增加 | 优先服务和后台工作之间有明显取舍 |
| 长临界区共享队列代理，双 CPU 干扰 | 18 次中 17 次严格通过，原组合一次 ftrace panic；相对仅 PI，候选 E 六对吞吐全降，中位 −9.96%，P99.9 桶上界均增至四倍；相对原组合仅五对可比 | 未通过。不推广 idle-prev 放置策略 |

各工作负载的 E 以相应协议为准。使用慢路、单项释放过滤和 idle-prev 的实验独立统计。早期 MariaDB 五组 A–E 结果、拒绝批次与指标定义见[五组原表及判定](../2026-12-08-candidate-sql/README.md)。闭环服务承担的实际请求速率随配置而变，因此无法从本批推出固定到达率时的尾延迟效果。数据也不支持原生 Linux PI 的通用性能提升。

## 实现与独立审查

保留公共解锁探针可以清理通过慢路接手、最后走快速解锁的持有者。新增单调 Bloom map 记录可能需要清理的 mutex 地址，单调 TID 位图记录需要原有 LockBoost 记账的线程。地址碰撞或复用会增加完整检查。发布失败后，本次挂载永久恢复完整检查。冻结功能矩阵 12/12，其中八靴实际启用过滤、四靴为关闭对照；另两靴在调度器在线时检查四把目标锁，均完成持有者清理。审查确认过滤器关闭时仍创建最小 Bloom map；并行首次发布、故障注入、长期地址饱和与目标架构尚无充分证据。微基准部署仍须显式选择。实现与原始数据位于本地提交 258aff0，MariaDB 同 ELF 消融位于 9effe4f。

## 可复现证据

从本分支根目录运行：

```bash
bash tests/proj63/replay-applications.sh
```

脚本从两份压缩包复算源码恢复 44 靴与 HTTP 12 靴的原始记录、拒绝项及门槛。Linux x86-64 上还逐文件检查实际二进制和重建最终 HTTP initramfs。源码输入可由 `git archive --format=tar 43dd7cb src` 原样重建。HTTP 的六批均在 [http-runs.tar.gz](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-08-applications/http-runs.tar.gz)，包含起初超时、worker 创建失败以及串口中断，而源文件和原始判据见 [HTTP 实验协议](../../../tests/proj63/http-epoll/README.md) 与 [源码恢复协议](../../../tests/proj63/source-restore/README.md)。

首次小内核关闭了 MULTIUSER，发行版 Nginx worker 的 setgid 返回 ENOSYS。D 和 E 同源内核对称打开该选项后各自归档配置。一次初筛中 E 的时延文件受到串口时钟提示插入，原判据继续拒绝。后续批次在样本输出之后独立输出完整 dmesg，所有样本仍核对 SHA。选中的包、两份内核和 ELF 在 [frozen-inputs.tar.xz](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-08-applications/frozen-inputs.tar.xz)，包来源与版权见 [http-package-notices](http-package-notices/)。实验均为 loopback，CPU 为客体 tick，包含样本导出，无外部网络、目标板或硬实时负载结论。

如需重新启动最后一组，在上面脚本打印的重放目录执行以下命令，其中 REPO 指向本工作树，REPLAY 指向该次输出目录。QEMU_LAB 指向本机已有 QEMU 运行时目录；安装了发行版 qemu-system-x86_64 时可用新空目录替代。运行者需能访问 /dev/kvm，宿主需具备指定 CPU。

```bash
python3 "$REPO/tests/proj63/http-epoll/study.py" --out "$REPLAY/new-filter-pilot" \
  --inputs "$REPLAY/frozen/inputs" --base "$REPLAY/base.cpio" \
  --kernel "$REPLAY/frozen/kernels/slow-pi" --elf "$REPLAY/frozen/filter-elf" \
  --db "$REPLAY/frozen/db" --lab "$QEMU_LAB" --cpus 0,2,4,6 --release-filter --pilot
```

独立工作树保留原有分支关系，可直接用以下命令读取对应报告：

```bash
git show 9effe4f:evidence/proj63/2026-12-08-release-filter-mariadb/README.md
git show 0ab825c:evidence/proj63/2026-12-08-sqlite-index/README.md
git show 669de9e:evidence/proj63/2026-12-08-sql-cpu-neighbor/README.md
git show 167782d:evidence/proj63/2026-12-08-long2-holdout/README.md
```

本轮决定为保留可选优化、结束这批参数搜索。正式应用性能奖项材料仍缺独立达标结果；下一项有判别力的验证是目标拓扑上的留出负载、固定 CPU/NUMA 和背景干扰，以及每次真实捐赠、加片和迁移与请求等待的一一对照。缺少真实捐赠的服务只用于评估观测成本。

## 干净副本复验

从 e89be84 全新本地克隆后，离线结果和最终 HTTP 镜像 SHA 均一致。只用重放目录解出的输入与本机 QEMU 重新启动关/开两靴，全部 32768 个响应通过。复验中开启过滤的 worker CPU/请求下降 19.03%，整机忙 CPU/请求下降 9.26%，吞吐下降 2.65%，P99.9 增加 8.38%。这两靴只验证交付入口，独立归档在 [clean-reproduction.tar.gz](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-08-applications/clean-reproduction.tar.gz)，不加入原筛选或作留出检验。两次 CPU 方向一致，仍应保留吞吐与尾延迟的代价。
