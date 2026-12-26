# 配置核对

[普通 mutex 关闭](../../evidence/log/mutex/cold-off-on/off.config)与[开启](../../evidence/log/mutex/cold-off-on/on.config)控制 PROJ63_MUTEX_PI。
[Mixed 11 完整配置](../../evidence/log/mixed/docker-11/container-boot/11.config)启用普通 mutex 与 rwsem 写者 PI。
V5 的 [A](../locking/rwlock/A.config)、[B](../locking/rwlock/B.config)、[C](../locking/rwlock/C.config)均开启严格 lockdep。B/C 保持同一后端与调试检查，仅切换 PROJ63_RWLOCK_READER_PI。Kconfig 依赖导致 A 中从属项可能没有生成对应行。
