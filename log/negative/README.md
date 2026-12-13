# 负面实验与适用范围

- 历史内核功能与性能。普通 rwsem 混优饱和时，两种 PI 配置的最低优先级写者各在六个 250 ms 窗口中有四个零准入，停压后获得锁。已验证选定读槽捐赠及撤销，饱和负载写者进展尚无保证或修复复测。无争用读吞吐下降 21.86%。原证据 evidence/proj63/2026-12-07-route-stage3 及 docs/proj63/路线C阶段三-普通rwsem独立审查.md。
- 历史调度协同与数据库性能。MariaDB/sysbench 六组 36 靴、54098 笔事务；双开相对原生 TPS 下降 14.06%，P99 增加 16.66%。原证据 evidence/proj63/2026-12-07-route-db/REPORT.md。
- 历史 SQLite affinity 研究候选。八靴实际均为 BG=2,3。两个 busy 候选 P99 约 20 ms，一组 spare 原生 HPET、候选 TSC，不能作性能配对。四组均保留，未提升。见 sqlite-affinity/ 的原始串口、历史审查和 replay.log。
- 当前 16 KiB 诊断候选。两批分别在第 1、2 次启动触发健康门槛，均 incomplete_raw_retained、p99_evaluated=false，有效完整配对零。见 current16k/ 下 plan、summary、串口。原始目录 ~/proj63-vm-stage1/dot-page-current16k-screen-1212。
- 历史 256 KiB 性能。典型等待比 0.996461，负例慢后台速率比 0.755412，负例 BG1 最大进展间隔比 7.141513。六个候选靴中三个跨族计数不等，内部闭环尚未验收。见 ../performance/warm256/。

- reader-mixed-toolchain 保留首次六次启动。系统在编译期间将 GCC 的 Ubuntu 包从 .3 更新为 .4，该组未纳入正式同工具链矩阵。最终 A/B/C 均用 .4 重建，Mixed 11 的容器则独立固定 .3。
