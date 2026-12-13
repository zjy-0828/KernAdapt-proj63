# 锁层与调度层的责任边界

```mermaid
flowchart LR
  H[等待线程] --> L[内核锁与共享读者槽]
  L --> PI[rtmutex 有效捐赠与恢复]
  PI --> RT[Linux RT 类执行]
  L -.同任务和锁标识.-> O[LockCoop 事件]
  O --> B[LockBoost 有界加片]
  O --> N[LockNest CPU 选择]
  B --> S[可由 sched_ext 调度的任务]
  N --> S
  F[FlowCausal] --> C[KernAdapt 控制面]
```

图中 RT 与 EXT 由实际调度类区分。[真实捐赠窗口](../../log/cooperation/current-c-workload.json)只能检验观察到的线程。
