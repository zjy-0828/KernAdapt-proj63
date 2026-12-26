# 跨锁方向与取消

[夹具](../../../tests/proj63/mixed-vm/fixture.c)建立 mutex→rwsem、rwsem→mutex 及高优先级等待者退出的三种用例。核实 L2 的有效优先级 89→59→19→59→89，重点是高优先级撤销后保留中间层捐赠。11 表示两种 PI 宏同开。[容器内冷启动原件](../../../evidence/log/mixed/docker-11/container-boot/)和[宿主 QEMU 原件](../../../evidence/log/mixed/docker-11/measurement/)使用同一组镜像，各一次。
