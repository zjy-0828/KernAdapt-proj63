# MariaDB 五组候选验收

项目沿用上轮固定的 MariaDB 10.6.7 与 sysbench 1.0.20。每靴四个 vCPU、八客户端、四张各 2000 行的表，校验预热后的四表校验和，再测六秒事务。验收逐项核对串口和镜像 SHA、调度器状态、各客户端提交数、查询组合、重试与直方图。CPU 为该窗口的客体总忙 tick，调度计数覆盖整次启动；二者测量窗口不同。P99.9 为对数直方图桶中心，六秒窗口不足以估计最坏情况。

正式比较见下表。A 为普通 mutex PI 宏关且不加载 LockCoop，B 仅开 PI，C 仅开 LockCoop，D 开 PI 并使用上轮组合，E 保留 LockCoop 与 PI 并只启用普通 mutex 慢路观测。D 使用原冻结 ELF，E 使用候选 ELF，并在对照配置相同的内核上增加具名慢路入口。两者的差异是整体候选差异。同 ELF、同内核的单项消融保存在分区原始记录中。主结果仅引用 final-five，KVM、TCG 与开发期组合分别统计。

本批为 WSL x86-64 上的四核 KVM 客体。五个区组轮换启动顺序，每组五靴；宿主绑定 8、10、12、14。开发期间同机另有任务，数据只用于本地比较。

| 方案 | 严格通过 / 计划 | TPS 中位 | P99 ms 中位 | P99.9 桶中心 ms 中位 |
|---|---:|---:|---:|---:|
| A 原生 | 5/5 | 1194.08 | 17.63 | 29.19 |
| B 仅 PI | 5/5 | 1092.59 | 18.95 | 28.16 |
| C 仅 LockCoop | 5/5 | 652.27 | 75.82 | 248.82 |
| D 原始组合 | 4/5 | 362.20 | 42.27 | 48.34 |
| E 优化组合 | 4/5 | 585.27 | 27.50 | 64.66 |

D/E 共同有效的三个区组为 1、2、4。E 相对 D 的配对中位 TPS +58.50%（−13.39% 至 +120.90%），P99 −30.23%（−45.78% 至 +101.86%），P99.9 桶中心 +94.69%。该批数据库负载未观察到普通 mutex 实时捐赠；上述差异不能归因为消除重复捐赠。E 仍低于原生的吞吐，尾部没有稳定改善。原始配置与组合数据见[五组逐靴结果](derived/final-five/boots.csv)、[相同区组的配对比较](derived/final-five/both-paired.csv)。

第三区组 E 的关机 printk 插入 SCX_END 终止符，第五区组 D 的关机 printk 插入 DONE 标记。两个原始串口均保留，继续按照原判据拒绝。此前 TCG 的另一类失败发生在挂载 mutex_unlock 的 ftrace 路径，客体出现 int3/panic；原因尚未最终确定。两个问题分别记录，[失败索引](derived/final-five/failures.json)和历史 runs.tar.gz 可复核。

关机输出修复在最后一条用户态记录后通过终端的 TCSADRAIN 等待发送完成，再调用 poweroff。修复后相同判据的 D、E 各一次启动通过，保留在 console-fix，不补入正式统计。

## 复验

从仓库根目录运行 `make replay-proj63-candidate-sql`。该命令重建使用过的 initramfs 并验证原始串口，逐靴重新生成 CSV、失败与中止清单和配对指标。已知失败仍应被严格判据拒绝；重放会打印拒绝项。新空目录需预留约 1 GB。开发期对照和中止于用户收敛要求的消融保存在同一份 runs.tar.gz；中断的串口和未开始的靴分别列示。

重新启动正式五组可使用下面的命令。需要 QEMU、可用的 KVM 设备、Linux 源码构建所用的 gen_init_cpio，以及清单中对应的输入。普通账号需能打开 /dev/kvm；本轮通过一次性进程组权限运行，宿主用户组未改。调整宿主 CPU 时记录新集合。

```bash
repo=$PWD
e=$repo/evidence/proj63/2026-12-08-candidate-sql
tmp=$(mktemp -d)
gzip -dc "$repo/evidence/proj63/2026-12-07-phase4-sql/root.cpio.gz" > "$tmp/base.cpio"
tar -xf "$repo/evidence/proj63/2026-12-07-route-db/product-replay/images.tar.gz" -C "$tmp"
gzip -dc "$e/scx-candidate.gz" > "$tmp/scx_candidate"
gzip -dc "$e/sql-candidate.bzImage.gz" > "$tmp/slow.bzImage"
python3 tests/proj63/candidate-sql/study.py run --out "$tmp/final-five" \
  --base "$tmp/base.cpio" --elf "$tmp/scx_candidate" --generator "$GEN_INIT_CPIO" \
  --kernels "$tmp" --candidate-kernel "$tmp/slow.bzImage" --lab "$QEMU_LAB" \
  --cpus 8,10,12,14 --accel kvm --rounds 5 --arms plain pi coop both candidate-slow
python3 tests/proj63/candidate-sql/study.py replay "$tmp/final-five" "$tmp/results"
```

使用发行版 QEMU 时可将 QEMU_LAB 设为新建目录。使用本仓库历史私有 QEMU 目录时，QEMU_LAB 下须有 qemu/usr 运行时。gen_init_cpio 可由 Linux 6.18 的内核构建产生。构建候选的入口为 `tests/proj63/candidate-sql/build-kernel.sh linux-6.18.tar.xz NEW_DIR`。在全新目录从上游源码包重建时，19 个变动源码及配置哈希一致，新内核成功挂载候选并完成一次独立 MariaDB 靴。两次 bzImage 哈希不同；不同的构建路径进入调试信息，BTF 字节也有差异。正式实验的原镜像单独归档，未用重建产物替代。输入哈希、串口与失败在[逐靴数据](derived/)和[构建记录](clean-source-build.txt)。
