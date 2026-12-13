# 参照作品与答辩素材

华中科技大学 proj62 [PriChain 参考版本](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)。

| 参考材料中的做法 | 本队答辩如何使用自己的证据 |
|---|---|
| include/linux/rb_mutex.h 列出 owner、waiters、held_locks、blocked_lock；drivers/PriChain_codes 分列三类锁及构建入口 | 选一次真实阻塞，从本队日志定位等待者和持有者，再指到本队源码及状态清理位置 |
| tests/rb_mutex/rb_mutex_test.c 创建两个内核线程并输出死锁计数；7 月 13 日日志专门比较 rtmutex 与 rb_mutex | 把触发条件、失败判据、日志行并列。回答检测到环、避免死锁和恢复执行分别需要什么证据 |
| 根目录有专项报告、PDF 与幻灯；幻灯从翻转现象进入实现与时延；README 提供精简版和讲解版视频 | 短演示只跑一个能复现的检查，完整讲解再展开配置、基线与失败记录。逐图标出本队运行编号 |

现场追问：哪一条事件直接证明持有者被推进？解锁后如何检查优先级恢复？多读者时如何确认目标持有者？时延样本对应什么工作量和环境？仅在能定位版本、配置和原始输出时引用结果。
