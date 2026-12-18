# 复现入口

[锁协同实验](../tests/proj63/kernadapt-cooperation/README.md)在完整 Git 检出上提供两条离线路径。`make verify-coop-quick` 检查来源、资格与先导，`make verify-coop` 复核完整证据。只有源码 ZIP 时，解压后用 `make verify-coop-data` 复算当前数据，无法核查 Git 来源和历史回放。`make check-coop` 只读检查本机。准备好 [Linux 6.18 源码与 KVM](../docs/proj63/kernadapt-cooperation/physical.md)后，`make smoke-coop` 从源码短测，`make retest-coop` 在全新目录执行整套实验。重新测量需要多个小时，命令按需单独运行。

[主机、依赖及完整步骤](../docs/环境配置与复现.md) · [构建与演示目标](targets.mk) · [编译器锁定](configs/jammy-gcc11.sha256) · [Docker 运行器](docker/qemu.Dockerfile) · [Mixed 11 冷启动](qemu/mixed.py)。

根 Dockerfile 由 docker-image.sh 构造受控上下文。原有 rwsem 单项回放的构建文件留在本目录的 docker/rwsem-replay.Dockerfile。
