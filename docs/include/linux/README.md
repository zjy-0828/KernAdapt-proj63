# 头文件精确位置

交付以对应内核补丁作为唯一编译输入。下面各项指向补丁中的头文件，展开后可与 6.18 原处比较。

| 对象 | 原路径及入口 |
|---|---|
| 普通 mutex | [mutex.h 与 mutex_types.h](../../../kernel/patches/proj63/ordinary-mutex-pi.patch#L20) |
| 普通 rwsem | [rwsem.h](../../../kernel/patches/proj63/ordinary-rwsem-pi.patch) |
| 旧线程态接口 | [proj63_thread_rwlock.h](../../../kernel/locking/rwlock/linux-6.18-v5.patch#L3) |
| 有界读者新类型 | [proj63_thread_rwlock_reader.h](../../../kernel/locking/rwlock/linux-6.18-v5.patch#L91) |
| V5 后端 | [rwsem.h](../../../kernel/locking/rwlock/linux-6.18-v5.patch#L189) |

V5 构建后真实头文件在 READER_BUILD/linux-6.18/include/linux/。
