# 双槽读者 R 的证据索引

[适用范围](../../../docs/proj63/stage3/acceptance.md) · [补丁输入](../../../kernel/patches/stage3/README.md) · [按启动核对](guest-index.json) · [文件摘要](SHA256SUMS)

本目录保存 R 的源码、构建和诊断回执。按 `boots` 中的目录定位启动身份，对照内核、配置、镜像、QMP 和串口，再检查对应测试的业务断言。收据中的运行目录是原始路径，镜像、模块、启动盘和完整客体日志按各自归档保存。

| 要核对的问题 | 原始记录或复算结果 |
| --- | --- |
| 32 个补丁如何对应源码 | [输入顺序](series-source.json) · [应用与逆向检查](series-receipt.json) · [联合构建](joint-check.json) |
| 无探针内核使用了哪些配置 | [构建](plain-build.json) · [输入](plain-receipt.json) · [挂载记录](plain-guest.json) |
| 读者登记、恢复与取消 | [状态模型](model-readers.json) · [顺序一致模型](model-readers-sc.json) · [契约](contract.json) · [组合诊断](combined.json) |
| UDF 的两种后端 | [镜像](udf-images.json) · [初始诊断](udf-replay42.json) · [同次启动](udf-full.json) · [交叉核验](udf-independent.json) · [输入清单](udf-seal.json) |
| 配置、回归与稳定性 | [配置矩阵](matrix-48.json) · [历史回归](replay72.json) · [运行区间](soak-intervals.json) · [复核](soak-review.json) |
| 写者进展与吞吐代价 | [压力原表](pressure-R.json) · [复算](pressure-independent.json) · [机制归因](pressure-mechanism.json) · [镜像核对](soak-image-audit.json) |

R 的零服务窗和到期仍在等待的请求均保留。P、Q 另按同期对照报告，见[最终两轮实验](../../../docs/proj63/stage3/final.md#两轮同期四臂实验)。
