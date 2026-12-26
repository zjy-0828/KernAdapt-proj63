# 普通互斥锁

从[内核差分](../../patches/proj63/ordinary-mutex-pi.patch)的 init/Kconfig、include/linux/mutex.h、mutex_types.h、kernel/locking/rtmutex_api.c 定位编译选择与普通接口包装。复用 Linux rtmutex 的等待链与优先级撤销。不要把直接调用 rt_mutex 的早期对照计作普通 mutex 新增实现。

[夹具](../../../tests/proj63/mutex-vm/proj63_fixture.c) · [两级等待与取消判据](../../../tests/proj63/mutex-vm/chain_checks.py) · [宏关与开复算](../../../tests/mutex/replay.sh) · [本轮串口](../../../evidence/log/mutex/cold-off-on/)
