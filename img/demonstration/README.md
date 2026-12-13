# 答辩取景单

建议先展示普通双锁取消，再切换到两名读者和一名匿名读者。每张图保留当前配置、运行标识与至少一段原始串口。

| 取景 | 现场复核 | 证据位置 |
|---|---|---|
| 失去最高捐赠后仍保留中间捐赠 | make replay-mixed | [原始快照](../../log/mixed/docker-11/container-boot/snapshots.csv) |
| C 组先后两个读者真正被推进 | make replay-rwlock | [第一轮 C](../../log/rwlock/round-1-C/guest.serial) |
| LockBoost 在捐赠前加片，捐赠内抑制 | python3 tests/regression/coop_witness.py | [原始记录](../../log/cooperation/current-c-workload.serial) |
| 暖读尾时延与后台代价 | python3 tests/performance/replay-warm256.py | [配对图](../experiment/warm256.svg) |

现场讲解由队员结合亲自复现的画面完成。原作幻灯与视频只用于溯源。
