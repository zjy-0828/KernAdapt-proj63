# chain_release 事件表（01-off.chain.log）

- 首个事件：t=0；链路定格：+3.733 ms；violations=0，in_lock=0

| t (ms) | role | tid | cpu | 事件 | base | eff | value |
|---|---|---|---|---|---|---|---|
| 0.000 | L2 | 47 | 1 | held_B | 89 | 89 | 0 |
| 0.964 | L1 | 48 | 1 | held_A | 79 | 79 | 0 |
| 0.971 | L1 | 48 | 1 | attempt_B | 79 | 79 | 47 |
| 1.870 | L1 | 48 | 1 | blocked_B | 79 | 79 | 2 |
| 1.894 | L2 | 47 | 1 | first_donation | 89 | 89 | 48 |
| 2.911 | H | 49 | 1 | attempt_A | 19 | 19 | 48 |
| 3.710 | H | 49 | 1 | blocked_A | 19 | 19 | 2 |
| 3.725 | L1 | 48 | 1 | chain_wait_B | 79 | 79 | 2 |
| 3.729 | L1 | 48 | 1 | full_chain | 79 | 79 | 49 |
| 3.733 | L2 | 47 | 1 | full_chain | 89 | 89 | 48 |
| 3.861 | L2 | 47 | 1 | before_B_unlock | 89 | 89 | 0 |
| 3.928 | L1 | 48 | 1 | acquired_B | 79 | 79 | 0 |
| 4.021 | L2 | 47 | 1 | after_B_unlock | 89 | 89 | 0 |
| 4.074 | H | 49 | 1 | still_waiting_A | 19 | 19 | 2 |
| 4.078 | L2 | 47 | 1 | post_B_release | 89 | 89 | 48 |
| 4.082 | L1 | 48 | 1 | post_B_release | 79 | 79 | 49 |
| 4.210 | L1 | 48 | 1 | after_B_unlock | 79 | 79 | 0 |
| 4.214 | L1 | 48 | 1 | before_A_unlock | 79 | 79 | 0 |
| 4.260 | H | 49 | 1 | acquired_A | 19 | 19 | 0 |
| 4.540 | L1 | 48 | 1 | after_A_unlock | 79 | 79 | 0 |

## 派生时延

| role | tid | base | 首次继承 | 恢复到 base | 备注 |
|---|---|---|---|---|---|

ASCII 快照（定格时刻的依赖链）：

```
  H(49) --A--> L1(48)
  L1(48) --B--> L2(47)
```
