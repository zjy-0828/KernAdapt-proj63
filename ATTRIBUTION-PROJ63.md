# proj63 赛题实现：来源与改动范围

本说明只覆盖本次锁优先级传递交付中点名的组件，不是新的许可证。保留原文件版权、许可和署名。请同时参阅 [第三方依赖与工具](docs/第三方依赖与工具说明.md)、[许可文本](docs/licenses/) 及 [原作者引用信息](CITATION.cff)。

| 组件或材料 | 可核对的来源 | 本次交付如何使用 |
| --- | --- | --- |
| KernAdapt 调度器、控制面及已有实验 | [上游项目](https://gitcode.com/qq_51183872/KernAdapt)；本仓库继承版本 [c69ae749](https://github.com/zjy-0828/KernAdapt-proj63/tree/c69ae749f5a18ce993204f8be65c1d57e7a2da86)；引用文件署名 OSKernel | LockCoop、LockBoost、LockNest、FlowCausal 和控制面不作为队伍从零实现。与 [ffac872](https://github.com/zjy-0828/KernAdapt-proj63/tree/ffac872eced4a772b3ded8cf881b64a84d1b9949) 对比，`scx_lockcoop.c` 和 `scx_lockcoop.bpf.c` 在基线上有改动；`src/flowcausal/src/bpf/scx_flowcausal.bpf.c` 在这两个提交的 Git blob 相同。 |
| Linux 6.18 普通锁与 rtmutex | [Linux 6.18 源码包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)，SHA-256 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b` | 在上游内核现有锁、等待队列、PI 传播/撤销及调度机制上增量实现，不将 Linux、rtmutex 或 sched_ext API 称为本项目原创。内核及其文件按上游 COPYING、版权头及各自 SPDX 处理，不适用本仓库控制面的 MIT 许可。 |
| 本项目的普通 mutex 与 rwsem 实验增量 | [ordinary-mutex-pi.patch](patches/proj63/ordinary-mutex-pi.patch)（SHA-256 `d27f76e997432e9b7a57a24d2fd056064aae4df7cb724ba943128ae33fa50311`），随后 [ordinary-rwsem-pi.patch](patches/proj63/ordinary-rwsem-pi.patch)（`3b8a5e1f1034f266e92446195384919a7e722e7e558a40f2318b2d92b358a92c`） | 两份是相对上游内核文件的差异，不是全新编写的 Linux 源文件。分别涉及 12、4 个路径，其中 `kernel/locking/Makefile` 重合。保留原始补丁字节，便于对照实验和重放。 |
| 跨锁测试夹具及测量 | [fixture.c](tests/proj63/mixed-vm/fixture.c)（SHA-256 `6e8cef8352e4be84207d772f3eecd45d822bd8c13116cf36184e593954505cf6`）；[历史构建配方](tests/proj63/mixed-vm/build.sh)与[测量脚本](tests/proj63/mixed-vm/measurement.py) | 该夹具在上述 KernAdapt 基线中不存在，随赛题项目加入，文件头标记 GPL-2.0-only。它构造 mutex→rwsem、rwsem→mutex 和取消三类场景；这些功能证据不自动证明原生 IRQ 自旋读写锁 PI、LockCoop 本轮在线联动或优于原生的性能。 |

## 分发材料

根 [LICENSE](LICENSE) 是原 KernAdapt 对其适用原创控制面和文档的 MIT 许可，不替代内核、同步观测库及其他有单独版权头组件的许可。原作演示、论文和实验记录应继续标作原作成果。对于实际随包分发的 Linux、BusyBox、QEMU 或历史应用二进制，逐项核对版本、许可文本及相应源码和构建材料；未完成核对的二进制不要新增到发布包，不能把一份根 LICENSE 当作全包授权。
