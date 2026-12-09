# Windows 物理 SMT 干扰对照

GetLogicalProcessorInformationEx(RelationProcessorCore) 返回单组16个物理核，每个掩码两位（0x3、0xc…0xc0000000），共32个逻辑CPU。旧 MinGW 头文件没有 EfficiencyClass 成员，读取 Windows ABI 的 Flags 后第一个字节；同一实验仅比较该字节一致的核。相邻8区组依次固定服务线程在物理核0–7的第一个逻辑CPU。两个普通优先级背景线程都做相同的持续整数运算；其中一个放在服务线程的SMT同胞或另一个同类物理核，第二个始终放在第三个物理核。每个区组内固定服务线程/固定背景线程的 CPU，相邻区组反转运行顺序。亲和性仅针对自身线程。独立物理核在本实验指未分配其他实验线程，不保证宿主OS等没有任务使用该核。

服务代理每轮256项同一寄存器依赖链，逐项保持30万步、最终校验和完全一致。原始数据保存16轮全部服务时延以及背景工作量、最大两次进展间隔和CPU时间。每轮约0.1秒，本机 GetThreadTimes 数据高度量化，宏观CPU结论需长窗口独立确认。固定背景线程在两种放置下均有进展；此负载没有呈现稳定尾延迟收益。最长间隔包括实验启动后宿主中断和线程轮转等因素，不足以归因于纯SMT效应。Windows 无管理权限变更、无RT/PI、无BPF；不作为Linux目标机或真实completion链实验。

复跑：在 Windows x64 用 gcc -O2 smt.c -o host.exe 编译并运行 host.exe 保存标准输出。Linux 或 Windows 上运行 python3 analyze.py raw.csv 可复算 summary.csv。P99 是每轮第254小值，单轮不足以估计P99.9。对照是同胞/独立核间放置，不是相同物理核心资源消耗的吞吐测试。最初 MinGW 编译因 bind 命名冲突与旧SDK缺字段而失败，修正后执行了全部正式轮次。
