# Proj63 代码、数据与材料来源

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。版本沿革见[原作与本届增量](原作与本届增量说明.md)，本届署名、原作来源和适用许可见[软件引用](CITATION.cff)、[署名说明](NOTICE.md)和[许可文本](licenses/)。

| 组件或材料 | 可核对的来源 | 本次交付如何使用 |
| --- | --- | --- |
| KernAdapt 调度器与控制面 | [团队原作](https://gitcode.com/qq_51183872/KernAdapt) · [基线 c69ae749](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/c69ae749f5a18ce993204f8be65c1d57e7a2da86) · [源码变更表](data/upstream-to-main.tsv) | 本届在既有调度机制上核验同锁身份、任务代际、加片及选核条件，并在控制面加入锁负载的批次选择与回退。FlowCausal 单列为既有工作流调度能力。 |
| Linux 6.18 普通锁与 rtmutex | [Linux 6.18 源码包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)，SHA-256 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b` | 在上游内核现有锁、等待队列、PI 传播/撤销及调度机制上增量实现，不将 Linux、rtmutex 或 sched_ext API 称为本项目原创。内核及其文件按上游 COPYING、版权头及各自 SPDX 处理，不适用本仓库控制面的 MIT 许可。 |
| 本项目的普通 mutex 与 rwsem 实验增量 | [ordinary-mutex-pi.patch](../kernel/patches/proj63/ordinary-mutex-pi.patch)（SHA-256 `d27f76e997432e9b7a57a24d2fd056064aae4df7cb724ba943128ae33fa50311`），随后 [ordinary-rwsem-pi.patch](../kernel/patches/proj63/ordinary-rwsem-pi.patch)（`3b8a5e1f1034f266e92446195384919a7e722e7e558a40f2318b2d92b358a92c`） | 两份是相对上游内核文件的差异，不是全新编写的 Linux 源文件。分别涉及 12、4 个路径，其中 `kernel/locking/Makefile` 重合。保留原始补丁字节，便于对照实验和重放。 |
| 跨锁测试夹具及测量 | [fixture.c](../tests/proj63/mixed-vm/fixture.c)（SHA-256 `6e8cef8352e4be84207d772f3eecd45d822bd8c13116cf36184e593954505cf6`）；[历史构建配方](../tests/proj63/mixed-vm/build.sh)与[测量脚本](../tests/proj63/mixed-vm/measurement.py) | 该夹具在上述 KernAdapt 基线中不存在，随赛题项目加入，文件头标记 GPL-2.0-only。它构造 mutex→rwsem、rwsem→mutex 和取消三类场景；这些功能证据不自动证明原生 IRQ 自旋读写锁 PI、LockCoop 本轮在线联动或优于原生的性能。 |

## 分发材料

[MIT 许可原文](LICENSE) 适用于 KernAdapt 原作中以 MIT 许可发布的控制面和文档。内核、同步观测库及其他带独立版权头的组件分别沿用各自许可。原作演示、论文和实验记录归原作者。相关版本、许可文件、对应源码及构建材料见[组件来源](第三方来源与许可证.md)。

<a id="p0-origin"></a>

## 2026-12-15：P0 定向复验路线与分发边界

本节补充一条独立的功能候选路线，输入取自 `2b35893a962987959c99762af96886c0fe455393` 和 P0 功能补丁。上文的普通 rwsem 与 Mixed 路线仍作历史对照，**不要把两条补丁序列叠加**。基线归属见[原作与本届增量](原作与本届增量说明.md)，职责和复核范围见[AI 辅助开发说明](AI辅助开发说明.md)。

| 顺序 | 来源或实际修改 | SHA-256 前 16 位 |
|---|---|---|
| 1 | 固定提交中的 [ordinary-mutex-pi.patch](../kernel/patches/proj63/ordinary-mutex-pi.patch)，按原字节提取 | `d27f76e997432e9b` |
| 2 | 同提交 [ordinary-mutex-typed-slowpath.patch](../kernel/patches/proj63/ordinary-mutex-typed-slowpath.patch) | `4c05f77f758e6371` |
| 3 | 从 [V5](../kernel/locking/rwlock/linux-6.18-v5.patch) 仅去掉三个 `.orig` 备份段，余下 15 段按原序保留 | `d817e76f2bdefdf7` |
| 4 | 本轮候选 `0004`：旧夹具改由默认关闭的 `PROJ63_LEGACY_VM_TESTS` 控制，整理测试代码的控制流 | `a58b6962e85e1477` |
| 5 | 本轮候选 `0005`：从同提交恢复 [rwsem](../tests/proj63/rwsem-vm/fixture.c) 与 [rwlock](../tests/proj63/rwlock-vm/fixture.c) 测试源，逐字节一致，保留 GPL-2.0-only 头，不计作新算法 | `5df6db68bb5861b4` |

P0 保留[原功能包目录](../kernel/patches/p0-1215/)和[249 份原件的逐文件来源](../evidence/proj63/2026-12-15-p0/origin/files.tsv)。原功能包仅随附第 3–5 片，前两片从获授权的本地 Git 对象提取。包内 `patches.sha256` 记录五片全值；`both.config` 为本次测试配置，不等于生产默认值。复验 ZIP 的 SHA-256 为 `760cba1d2d49dc06cd0e677f0fb708ff49c12a31fa478f3f7a00b6bc53d5272d`，解压后 `SHA256SUMS` 本身应为 `6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb`。当前[清单](../kernel/patches/p0-1215/SHA256SUMS)仅更新了说明页摘要，复核程序同时比对历史清单和当前清单。

团队留存的 v3 `SERIES` 原件摘要以 `fa6efd4a827e2222` 开头。对列出的 10 个差分逐片做 `git apply --numstat`，累计 **+1260 / −127**，39 次路径记录、21 个不同路径。这里不采用旧说明里的 −427。该统计不证明补丁能连续应用，也不等于净增量、个人贡献或本候选采用了 v3 全套实现。

原始版权与作者信息按来源保留。内核差分、第三方程序、图像及其他材料分别适用各自的许可和使用条件。文件级依据、源码地址及清单覆盖范围见[第三方来源与许可证](第三方来源与许可证.md)。

## 2026-12-18　依赖感知协同调度

- [审计报告](proj63/kernadapt-cooperation/audit.md)和[来源与贡献表](proj63/kernadapt-cooperation/architecture.md)区分 Linux 6.18、KernAdapt-PI 团队原作、本届已有锁层和本次扩展。相对 `cd8fd1f`，本次保持 Linux 锁层、六项时延、旧原始数据及 FlowCausal 源码不变。[源码增量](../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/special-src.tsv)逐项列出实测时的控制面、策略卡、LockCoop 及其头文件。封存后补充的两项离线审计改动见[增量说明](原作与本届增量说明.md)。
- [构建输入与软件来源](proj63/kernadapt-cooperation/inputs.md)记录实测测试镜像、工具、源包、原始分发说明和获取方式。新协同实验使用单独生成的内核和加载器，镜像只作核验，默认离线复算不启动这些程序。
- [四张技术图](img/architecture/README.md)按本项目实现与事件重绘，[双锁对照图](proj63/kernadapt-cooperation/chain-p50.svg)由计时记录生成。没有将上游演示或 PriChain 的现成图片作为本次实测。设计、编程、测试及写作的工具参与范围见[AI 使用说明](AI辅助开发说明.md)。
