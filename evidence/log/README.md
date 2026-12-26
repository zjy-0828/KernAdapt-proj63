# 原件与复算

从仓库根运行 sha256sum --quiet -c evidence/log/SHA256SUMS。它覆盖本轮日志、V5 输入、补丁、调度夹具和工具清单；历史批次另用各自清单。根 Makefile 对原始数据和异常条件分别检查。

| 分类 | 直接核对 |
|---|---|
| mutex | [两次新启动](mutex/cold-off-on/) |
| rwsem | [本轮 trace](rwsem/cold-on/serial.txt) |
| rwlock | [十二靴与构建日志](rwlock/) |
| mixed | [干净容器构建](mixed/docker-11/)，其中 measurement 为宿主启动、container-boot 为容器启动 |
| cooperation | [生命周期与负载](cooperation/)，[已知失败](cooperation/workload-rwsem-mttcg.serial) |
| performance | [历史数据复算](performance/README.md)，[原输入清单](performance/warm256/original-package/manifest.json) |
| negative | [不利及失败记录](negative/README.md) |
| regression | [迁移前对照与现场命令输出](regression/) |

历史证据仍在 evidence/proj63 下，保留原目录与原校验关系。
