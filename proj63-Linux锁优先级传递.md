# proj63 Linux 锁优先级传递

本稿供实际承担人撰写核心设计、取舍及本人贡献。

## 问题与边界

用一次实际等待说明锁类型、持有者、等待者、调度策略及影响。哪些条件已测试，哪些仍为目标？

## 设计与实现（队员亲写）

沿 kernel/locking 定位实际修改，说明触发、传播、撤销由什么事件驱动。超时、退出与嵌套等待如何处理？附源码位置及能证伪假设的测试。

## 调度层协作（队员亲写）

对照 scheduler/LockCoop、scheduler/FlowCausal、scheduler/ControlPlane，指出此次实际运行加载了哪些组件，并给出运行标识与可复核事件。

## 验证与限制

历史入口为 tests/proj63、patches/proj63、evidence/proj63。每条结果登记内核 SHA、配置、命令、基线、原始日志、样本数与失败记录，区分新运行和归档重放。

## 来源与分工

对照 docs/原作与本届增量说明.md、docs/AI辅助开发说明.md，本人核实贡献并填写审阅记录。旧论文、答辩及视频可从 Git 2f27f50 的 papers、presentation、videos 查阅。
