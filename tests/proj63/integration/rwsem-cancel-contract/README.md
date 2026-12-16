# #10：合成写锁生命周期验收器

这是契约检查，不是内核实验。它只读取手写的合成 JSONL 条目，不启动进程去采样、不接入锁实现、不解析历史串口。即使示例和测试通过，也不能给 KernAdapt 候选的 #10 销项。

使用 Python 3.11+，无第三方依赖：

    python3 -B verify_lifecycle.py example.jsonl
    python3 -B test_verify_lifecycle.py

示例应显示 SYNTHETIC PASS，2 个 episode（1 授予、1 取消）。任一不合约的输入输出 SYNTHETIC REJECT 和定位，退出码 1；也可用文件名 - 从标准输入读取。

首行固定为 {"schema":"lock-lifecycle.synthetic.v1","kind":"synthetic"}。事件行需有 episode、boot、lock、writer、attempt 和 event；同一标签必须始终绑定到同一组身份，合成输入的行序只表示事先声明的顺序，不推断真实事件时序。

- begin / end：生命周期边界，每个声明必须完结；不同 episode 可以交错。
- open / close：额外填写 resource_type（gate、guard、wait 或 donation）与 token。每次获取资源用全新 token；逻辑槽可用不同代次的 token 表达，关闭不得跨 episode。
- cancel_requested：声明取消请求，不改变已经承诺的写权。decision 须附 result（cancel 或 grant），同一请求只允许一次。gate 或 guard 不是授予。
- return：须附整数 rc；取消为 -EINTR，授予为 0。返回前不得残留等待或捐赠；取消还须关闭该 episode 的全部内部资源。
- enter / release：仅授予可拥有，各一次。相同 boot 和 lock 下不得重叠授予。成功路径可带内部 gate 返回，但必须在 episode 结束前关闭所有资源。

标有 synthetic 只是示例来源约定，不能证明实际输入来源或观察真实性。真实运行、信号种类、时钟和实验环境均不由本工具判定。
