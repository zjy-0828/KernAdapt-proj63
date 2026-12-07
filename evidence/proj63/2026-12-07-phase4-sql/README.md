# MariaDB 实际事务四臂复测

Linux 6.18 x86_64 QEMU TCG，四个 vCPU，宿主限定 24,26,28,30。复用原 seed、标准 sysbench 事务、固定预热与逻辑校验和。候选工具 a1dd7eef；宏开/关镜像相同于先前 SQL 实验，唯一内核对照为普通 mutex PI。四臂运行次序按正反两轮；每臂两靴，仅描述这批负载。其他性能实验在不同宿主物理核运行，仍共享机器。

| 配置 | TPS 中位 | P99 ms 中位 | 两靴成功事务数 |
|---|---:|---:|---|
| plain | 177.57 | 75.86 | 1053, 1097 |
| coop | 164.66 | 69.98 | 948, 1048 |
| pi | 176.94 | 72.50 | 1104, 1041 |
| both | 145.40 | 87.79 | 852, 911 |

原始输入与运行命令保存在各 boot.json。组合臂开启 --mutex-pi，coop 臂使用原 futex 调度配置。P99.9 为直方图桶中心描述，样本较少，不估计精确尾界。每靴逐客户提交数、校验和、行数、重试和完整语句组合通过既有 analyze.boot 核对；所有客户端有进展。

从仓库根目录离线复验：

```bash
e=evidence/proj63/2026-12-07-phase4-sql
d=$(mktemp -d)
tar xzf "$e/raw.tar.gz" -C "$d"
python3 "$e/replay.py" "$d/sql" | diff - "$e/boots.csv"
```

重新冷启动可解开本目录 root.cpio.gz 和上一版 route-db/product-replay/images.tar.gz，用 tests/proj63/route-db/run.py 传入两个内核所在目录、该 initrd、--cpus 24,26,28,30 和 --pilot plain coop both pi pi both coop plain。使用新输出目录。
