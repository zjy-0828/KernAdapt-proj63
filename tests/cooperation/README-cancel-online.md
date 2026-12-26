# 派生内核的可中断 rwsem 取消

本组冷启使用正式 C 的配置，仅在独立源码树追加测试夹具。原始正式 C 镜像不能注入模块。诊断镜像 SHA256 为 11186cd74aca4c9f2d84b2b770d0325e66d7b8ba190b0060fba7d3e7d7b859d9，初版持续运行夹具的镜像为 86a42e275245e2b08a2945450eb99ccc174981728c4bce0a946810c82eb0b280。两个新测试均以同一个 LockCoop loader 开启 full profile、rwsem PI trace 和 short boost。在线观察和内核夹具分别判定。

    python3 tests/cooperation/run-cancel.py /path/to/diagnostic/bzImage /tmp/cancel-sleep-01 --case 2
    python3 tests/cooperation/run-cancel.py /path/to/diagnostic/bzImage /tmp/cancel-running-01 --case 1
    python3 tests/cooperation/validate-cancel-online.py evidence/log/cooperation/cancel-sleep-pass.serial
    python3 tests/cooperation/cancel/audit.py evidence/log/cooperation/cancel-sleep-pass.serial --ext 1

两个登记读者持有同一把 rwsem，FIFO 写者在首个读者 guard 上调用 down_write_killable。休眠持有者场景中，在实际离开 CPU 的等待窗口向写者发 SIGKILL，BPF 记录同 guard/读者/写者的等待、捐赠 120→19、恢复 19→120 以及返回 -4。写者未进入临界区，撤销时两个读者仍持锁，gate 和 writer blocked edge 均清空；随后双方归还读锁并成功重取。LockCoop 保持在线，捐赠窗口内没有加片，正常注销。

持续运行读者的 **未修复内核** 正常到达捐赠，写者在发信号前已处于 TASK_KILLABLE，但仍 on_cpu。发信号后 state=0、oncpu=1、pending=1，读者仍在运行。5 秒时写者仍卡在同一 guard，内核夹具触发超时断言并 panic。详见 cancel-runnable-timeout.serial。切换 HPET 也出现同一断言。额外一份宿主输入回显串口被门禁拒绝；重跑时将 QEMU stdin 置为 DEVNULL。当前目录还保留初版和 /proc 快照。上述测试是窄范围取消与释放功能试验。
