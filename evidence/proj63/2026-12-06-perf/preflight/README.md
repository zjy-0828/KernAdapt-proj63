# 正式实验前的尝试

按发生顺序记录，均不计入正式 50 次冷启动。

1. 首次构建直接顺序套用两个 opt-in 补丁。它们都向同一份 Kconfig.locks 的文件末尾追加，reader-group hunk 失败，尚未生成客体。initial-build.log.gz 保存原日志。最终构建把共享父配置复制到临时树，在两份父配置上分别完整应用补丁，检查公共前缀后一并追加。final-build.log.gz 记录最终五个镜像的构建。
2. 冒烟测试先单独启动 base，原始串口在 pilots.tar.gz 的 smoke-base.serial.txt。首次运行五臂采集器后，它在生成运行清单前将一个字符串传给了需要 Path 的哈希函数，抛出 AttributeError。从未进入 QEMU 启动循环。归档内 pilot/ 是它当时已写入的五份配置。
3. 修正 Path 类型后，pilot2/ 的五个镜像均成功启动。原始串口显示默认时钟会从 tsc-early 切到 tsc，启动结束时观察到两个不同的时钟源。全组校验拒绝此组作为统一时钟源的性能结果。串口及命令元数据保留在 pilot2/。
4. 启动参数随后固定 clocksource=hpet。pilot3/ 的五个镜像均完整通过，含 12,800 次计时。该目录的运行清单、串口、启动级统计和原始配置均可离线复核。正式实验仅使用此后冻结的 HPET 协议。

在空目录解出 pilots.tar.gz 后，使用 tests/proj63/perf-vm/measure.py 的 --replay --out 参数指向解出的 pilot3/，即可重建表格。包内早期试验使用的启动参数与正式方案有所不同。
