# 阶段二数据库实验

运行真实 MariaDB / sysbench OLTP 事务，比较普通 mutex PI、原 LockCoop 和阶段一的同锁集成。每次启动恢复共同的 InnoDB 数据。宿主四个可见核心，客体四个 vCPU，内核为 Linux 6.18。完整数据、部署身份及适用范围见[实验报告](../../../evidence/proj63/2026-12-07-route-db/REPORT.md)。

从仓库根目录运行 `make demo-proj63-db` 会用归档的 Linux 镜像、MariaDB 数据和调度器实际冷启动，返回 TPS、p99、Jain 及串口位置。可用 `DB_ARM=plain make demo-proj63-db` 选择其他臂。运行 `make replay-proj63-db` 复算正式与诊断数据，`make show-proj63-db` 展示六臂结果。运行 `tests/proj63/route-db/demo.sh show` 可打印逐臂结果。使用 `demo.sh verify` 从串口重算，使用 `demo.sh boot <新目录> both` 运行真实数据库演示。演示靴独立于正式样本。运行靴需与项目原实验相同的 WSL/QEMU TCG 工具环境，或设置 `QEMU_LAB` 指向含 QEMU 工具或可使用主机 QEMU 的目录。

## 重建输入

以下 `base` 是用 route-observer 及 route-mutex-action 部署的原生和严格 mutex-only 源码/构建实验室，`loader` 指阶段一 build-06 的 scx_lockcoop。准备阶段在用户的独立实验目录下启动和关闭一个只监听 Unix socket 的 MariaDB 实例。

```bash
mkdir "$lab"
python3 tests/proj63/route-db/fetch.py evidence/proj63/2026-12-07-route-db/provenance/packages.json "$lab/debs"
tests/proj63/route-db/prepare-seed.sh "$lab"
tests/proj63/route-db/build-kernels.sh "$base" "$lab"
python3 tests/proj63/route-db/package.py "$lab" "$lab" "$loader" "$lab/formal.cpio"
python3 tests/proj63/route-db/run.py "$lab/formal.cpio" "$lab/formal" --kernel-lab "$lab" --qemu-lab "$qemu_lab"
```

新初始化的 MariaDB 会生成内部时间字段、日志和实例状态，重新生成的 cpio 可能具有不同 SHA。精确重放使用归档的 cpio 与两份内核。正式审核器绑定归档样本的身份和逻辑校验和，新增数据应独立保存并核验它自己的构建指纹。

## 负载和指标

原项目的 src/agent/run_mariadb_sysbench.py 使用 sysbench 的标准 oltp_read_write 事务。这里依旧执行该发行版本的 Lua 事务，选用四表、每表 2000 行、八客户端与六秒窗口以适应 TCG。workload.lua 为各线程累计正常返回的事务数和原重试钩子的 SQL errno，在该线程停止后输出。特殊诊断靴会额外记录内核事件。调度器的汇总计数覆盖整个 attach 区间。

每靴先由单线程执行32笔固定种子事务，使用 CHECKSUM TABLE ... EXTENDED 读取四张表的逻辑校验和，再运行八名客户端。延迟是 sysbench 完整事务事件用时。可重试错误按原配置重试，它们消耗服务时间。p50、p95 使用原对数直方图桶中心，p99 还与 sysbench 的摘要读数交叉校验。每靴的最大值是计时器实测值。Jain 指数为八个成功事务次数的和的平方除以八倍平方和。
