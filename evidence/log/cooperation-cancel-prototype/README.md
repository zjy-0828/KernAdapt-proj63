# 取消原型的四次在线冷启动

使用 SHA256 为 1a6de51c7bb21888c0e1c559c5c8d591458b213236e7447632e469bff4177091 的独立原型镜像。proto-1 两靴使用持续运行的持锁读者，proto-2 两靴使用已休眠的持锁读者。两类各进行两次独立启动，沿用同一 init、loader、双读者、FIFO 写者、5 秒断言和前一版审计。

所有四靴均出现同一对象的确认等待、120→19 捐赠、致命信号、19→120 恢复和获取返回 -EINTR。写者未进入临界区，撤销时两个读者仍持锁，守卫和等待边回收，读者释放并重新获取，调度器正常注销。各靴 lost=0、failed=0、pressure_fault=0。在匹配的捐赠窗口中，每靴额外加片 0 次。结果仅支持原型的具名 killable 登记读者场景。此前未修复镜像中持续运行读者触发超时的串口继续保留。

复验命令从仓库根执行，输出目录需为新路径。

    python3 tests/cooperation/run-cancel.py /path/to/prototype/bzImage /tmp/cancel-proto1 --case 1
    python3 tests/cooperation/run-cancel.py /path/to/prototype/bzImage /tmp/cancel-proto2 --case 2
    python3 tests/cooperation/validate-cancel-online.py evidence/log/cooperation-cancel-prototype/proto-1-1.serial
