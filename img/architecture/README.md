# 系统架构与机制插图

|图|内容|数据或设计说明|
|---|---|---|
|[1　KernAdapt 总体架构](proj63.svg)|锁层、真实依赖核验、调度动作与批次控制|[架构与来源](../../docs/proj63/kernadapt-cooperation/architecture.md)|
|[2　递归捐赠与取消](chain.svg)|H 等 B、X 等 A 的两次传递，撤销后 L 获得额度，X 首跑及获锁|[chain-K4 第 0 轮](../../docs/proj63/kernadapt-cooperation/qualification.md)|
|[3　共享读者的两类服务](readers.svg)|W 的真实等待对象与额外服务对象，以及四个同轮时间区间|[r8-both-C 第 0 轮](../../docs/proj63/kernadapt-cooperation/readers.md)|
|[4　控制面按批次执行](control.svg)|被动画像、策略检查、三臂轮换评测和独立确认|[策略与执行路径](../../docs/proj63/kernadapt-cooperation/policy.md)|

SVG 文件本身可编辑，无脚本、外部图像或外部字体下载。优先使用 Noto Sans CJK SC、微软雅黑或苹方。图 2 的纵向间隔只表示先后，图 3 右半部分的横坐标与时间成正比。`python3 -B tests/proj63/kernadapt-cooperation/illustrations.py --quick` 复核示例时间、条形位置与诊断截图旁的文字稿。

另有两张直接从消融结果生成的数据图。[双锁链 P50](../../docs/proj63/kernadapt-cooperation/chain-p50.svg)在相同刻度下比较持锁者、等待者与后台任务，黑线是启动值范围。[持续竞争](../../docs/proj63/kernadapt-cooperation/stream.svg)保留每一次正式启动的点，两组负载分列。数据与图形一致性分别由 `plot_chain.py` 和 `plot_stream.py` 检查。

构图参考了原作 [LockCoop 论文](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/c69ae749f5a18ce993204f8be65c1d57e7a2da86/papers/E1-LockCoop.pdf)、[KernAdapt 论文](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/c69ae749f5a18ce993204f8be65c1d57e7a2da86/papers/E2-KernAdapt.pdf)的组件划分，以及华中科技大学 [PriChain 技术报告](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/proj62-Linux%20%E9%94%81%E4%BC%98%E5%85%88%E7%BA%A7%E4%BC%A0%E9%80%92.md)的任务关系与时序表达。四图按本项目源码和实验重新绘制。工作流调度 FlowCausal 是独立模块，保留在[原作总体设计](../../docs/architecture.md)中。
