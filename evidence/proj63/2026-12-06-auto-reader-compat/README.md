# 普通读者 PI 与现有 R3 的组合兼容性

在三次独立 x86-64 QEMU TCG 四核冷启动中，同时启用了普通 rwsem 写者 PI、初始化选择的普通读者 PI、原 R3 线程 rwlock 写者优化及锁调试。每次通过两项新边界测试、三项原 R3 场景以及六项原生 rwlock 契约检查，共 33 项。

- 选定的静态普通 rwsem 上，FIFO 10 低优先级线程通过公开 down_read_trylock 成功。FIFO 80 写者在 down_write_killable 中实际处于不可中断的可杀等待状态，原 rwsem 已有争用，写者的 pi_blocked_on 为空，两槽均未登记。低读者的 Linux 内部基本优先级、等待时有效优先级和取消后有效优先级均为 89。SIGKILL 后写者返回 −EINTR，低读者持有期间写试取继续失败，读释放后写试取成功。
- 同一任务分别获得静态选定实例和另一动态选定实例的普通读锁。两个侧表各自记录当前任务，内层释放后外层记录仍在，最终两个实例及持有者均清零。
- 同一客体继续运行原 R3 的写者—读者、写者—写者和双读者—写者场景，以及原生 read/write、IRQ-save、BH 六类检查。原 R3 读者没有被普通 reader PI 错误登记。每次均验证原优先级、等候者状态、共享/独占占用及原生 preempt/IRQ/BH 行为。

真实 R3 组合测试源码、配置、原始串口和命令见 [源码哈希](build/combo-source.sha256)、[启动清单](measurement/run.json)、[逐启动验证结果](measurement/summary.csv)。初版静态侧表含内嵌复合字面量，GCC 在 kernel/sys.o 中拒绝其常量初始化，失败构建日志保留为 build/obj-build.log.gz。正式补丁使用可静态初始化的原生 raw wait_lock，rtmutex owner 和空等待树零初始化。修正后的普通补丁、组合补丁均零模糊应用；相关编译器、补丁与原始包标识保存在 build/provenance.txt。

两份额外的 x86-64 配置只改变 PROJ63_RWSEM_READER_PI 开关，其中 LOCK_STAT、PROVE_LOCKING、DEBUG_RT_MUTEXES 的设置相同。由真实 kernel/sys.o 符号大小可见，关闭时 uts_sem 为 160 B，打开时为 168 B，文件级选中的独立两槽侧表占 224 B。未选实例在此配置下只增加 8 B 指针，无单独侧表。三臂功能客体关闭 LOCK_STAT，分别为 144 B、152 B，侧表为 208 B。两种配置均直接读取 x86-64 kernel/sys.o；[三臂配置的尺寸、对象和配置指纹](build/fixture-layout.txt)保留原始结果。其它架构与调试选项应重新测量。

```bash
python3 tests/proj63/auto-reader-compat/run.py --replay \
  --out evidence/proj63/2026-12-06-auto-reader-compat/measurement
```
