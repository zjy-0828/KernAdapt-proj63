# V5 之外的登记读者取消原型 v2

这里的对象为有两个登记读者的私有 rwsem。原始 V5 C、仅附加夹具的诊断 C、旧原型 v1 与此次 v2 独立。仅此原型在发布 reader bank 前选择 killable 写者的等待方式。构建输入、镜像和配置见 build.json。运行环境为六个 vCPU、单线程 TCG。原始串口以 .serial 结尾。

| 文件 | 真实测试 | 判读 |
|---|---|---|
| plain-1、plain-2、plain-3 | 调度器关闭，运行持有者取消、休眠持有者取消、无信号获锁分别一次 | 3/3。原始启动脚本没有单独写宿主收据，哈希为事后盘点 |
| confirm-1、confirm-2、confirm-3 | 独立重启上述三项 | 3/3。附启动脚本退出值和镜像、initramfs、串口哈希。脚本在启动前后比较镜像 |
| live-1 与 live-2，各两次 | LockCoop 在线，运行或休眠持有者分别撤销一次写等待 | 4/4。信号前写者已经离开 CPU，取消返回 -EINTR，未进临界区。等待边被清除，两个读者仍持锁时选定读者已恢复。随后重新获取成功 |
| grant-2 与 grant-3 | LockCoop 在线，不发信号 | 2/2。两个 guard 依次接受捐赠并恢复。第二个读者退出前写者未进入。写者返回 0、实际进入，源码执行 up_write，之后同一把锁可重取。没有单列释放时间戳 |

在线六靴的关联事件按公开锁、guard、读者、写者和时间顺序重算。每次检查丢失、失败、压力异常和捐赠窗口内额外加片均为 0。结果不代表一般公平性、吞吐量或原生 rwlock_t 具备 PI。首个在线成功路径试采时验证器尚未安装，保留于 ../negative/online-grant-validator-missing.*，未计入两次正式对照。原型 v1 不支持模式 3，拒绝证据位于 ../negative/proto-v1-grant-unsupported.*。

复算请运行 make replay-cooperation。重建见 [原型命令](../../../tests/cooperation/cancel/README.md)。在通用化之前还需覆盖取消与解锁竞争、同一 bank 并发复用和多写者。
