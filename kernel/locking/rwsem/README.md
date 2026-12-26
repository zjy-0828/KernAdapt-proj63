# 读写信号量

[独占写者增量](../../patches/proj63/ordinary-rwsem-pi.patch)与[共享读者增量](../../patches/proj63/rwsem-reader-pi.patch)分别核对。共享路径按被选读者逐个捐赠。两个槽位以外的读者仍约束写者进入，无法据此保证任意数量的读者都获得任务级捐赠。

[同锁同线程审计器](../../../tests/proj63/route-stage3/audit.py) · [本轮普通 rwsem 实时串口](../../../evidence/log/rwsem/cold-on/serial.txt) · [饱和写压与性能边界](../../../evidence/log/negative/README.md)
