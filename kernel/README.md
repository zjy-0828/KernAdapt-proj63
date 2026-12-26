# 先选构建目标，再应用补丁

所有路径均以校验后的 Linux 6.18 归档为起点。各行是独立镜像，不应顺次叠在同一棵源码树上。

| 目的 | 内核入口 | 独立测试与真实配置 |
|---|---|---|
| 普通 mutex，关闭与开启 PI | [互斥锁](locking/mutex/README.md) | [双锁资料](../evidence/log/mutex/cold-off-on/) |
| 普通 rwsem，写者与共享读者 | [读写信号量](locking/rwsem/README.md) | [三组历史构建](../tests/proj63/route-stage3/rebuild-kernels.sh) |
| 显式线程态读写锁，A、B、C | [V5 补丁与清单](locking/rwlock/README.md) | [三组构建器](../tests/rwlock/build.sh) |
| mutex 与 rwsem 混合链 | [Mixed 11](locking/mixed/README.md) | [容器构建](../envr/docker/mixed11/entry.sh) |

[补丁顺序](patches/README.md) · [内核头文件定位](../docs/include/linux/README.md) · [配置入口](configs/README.md)。原接口与新增接口分别核对。
