# 优化待办
1. K 为研究基线。SQLite 繁忙负载已证明减少 donor 就绪轮询仍无法消除进程组开销。复核 CPU0 竞争线程、L、H、W 与两个后台的分段 CPU，分别判断计算、唤醒和调度记账。来源见 evidence/proj63/2026-12-10-rq-sqlite。
2. 先复算后台允许 CPU2/3 的全部八靴，核验双方亲和性、donor 负载、实际工作率和逐请求零进展。仅作适用范围实验。保留原 CPU2 共置门槛。
3. 压力门控能修复特定队列等待；同 ELF 忙时 CPU 比 1.229，慢后台比 0.920。延后票据核验没有证明 CPU 改善。真实 TID 复用、错误 owner 测试保留作回归。
4. 有界同伴轮换降低连续饥饿，却损失相对 K 的后台速率。仅 W 进入 EXT 在同核 FAIR 饱和时已被反例否决，参见 docs/checkpoint/partial-status.md。不要重复固定时间片搜索。LockBoost 与 Helper 保持独立记账，LockNest 只在实际 CPU/迁移证据支持时调整。
5. 物理机、SMT、RISC-V 和 LoongArch 单独复测。x86_64 QEMU 结果只支持其实际环境。继续保留三类锁回归、原模块兼容性和完整工程入口。
