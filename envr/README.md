# 复现入口

[主机、依赖及完整步骤](../docs/环境配置与复现.md) · [构建与演示目标](targets.mk) · [编译器锁定](configs/jammy-gcc11.sha256) · [Docker 运行器](docker/qemu.Dockerfile) · [Mixed 11 冷启动](qemu/mixed.py)。

根 Dockerfile 由 docker-image.sh 构造受控上下文。原有 rwsem 单项回放的构建文件留在本目录的 docker/rwsem-replay.Dockerfile。
