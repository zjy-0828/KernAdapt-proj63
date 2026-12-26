# 撤销一个等待者，保留另一份捐赠

```mermaid
sequenceDiagram
    participant L2 as 内层持有者 L2
    participant L1 as 外层持有者 L1
    participant H as 高优先级 H
    Note over L2: 基础 89
    L1->>L2: 请求内层锁
    Note over L2: 有效 59
    H->>L1: 请求外层锁
    Note over L1,L2: 两层有效值均为 19
    H-->>L1: 中断返回 -EINTR
    Note over L2: 仍有 L1 等待，恢复至 59
    L2-->>L1: 释放内层锁并交接
    Note over L2: 恢复基础值 89
```

见 [Mixed 11 容器串口](../../../evidence/log/mixed/docker-11/container-boot/01-11.serial.txt)，按 case=cancel 筛选。
