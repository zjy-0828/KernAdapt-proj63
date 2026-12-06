# 候选和预试记录

R1 的空门写获取与原子释放可以编译。审查发现原末读者进入 wait_lock 后取 rtmutex owner 的生命期需要明确保障，R1 未进入性能评估。R2 增加显式类型的末读者锁内重检，保留同一 rtmutex 的排队和唤醒。R3 再将三个专用入口的入参收紧为迁移类型，避免普通 rw_semaphore 被误传。R1、R2、R3 都在不同目录构建，保留各自 build 日志和补丁摘要。只有 R3 用于测量。

pilot.tar.gz 中是 R3 的一个非正式四臂区组，4 次冷启动、32 个分布、10,240 轮通过解码，不计入正式样本。它可用同一 rwlock-opt/measure.py 以 --replay --out 参数重算。lock-stat-check.log 和 lock-stat.config 保存另一独立 x86-64 LOCK_STAT=y 配置下 rwsem.o 的编译及符号验证，本项没有启动客体。
