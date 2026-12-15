# chain_release 事件表（01-on.chain.log）

- 首个事件：t=0；链路定格：+2.654 ms；violations=0，in_lock=0

| t (ms) | role | tid | cpu | 事件 | base | eff | value |
|---|---|---|---|---|---|---|---|
| 0.000 | L2 | 48 | 1 | held_B | 89 | 89 | 0 |
| 0.668 | L1 | 49 | 1 | held_A | 79 | 79 | 0 |
| 0.695 | L1 | 49 | 1 | attempt_B | 79 | 79 | 48 |
| 0.884 | L1 | 49 | 1 | blocked_B | 79 | 79 | 2 |
| 0.888 | L2 | 48 | 1 | first_donation | 89 | 79 | 49 |
| 1.917 | H | 50 | 1 | attempt_A | 19 | 19 | 49 |
| 2.635 | H | 50 | 1 | blocked_A | 19 | 19 | 2 |
| 2.647 | L1 | 49 | 1 | chain_wait_B | 79 | 19 | 2 |
| 2.651 | L1 | 49 | 1 | full_chain | 79 | 19 | 50 |
| 2.654 | L2 | 48 | 1 | full_chain | 89 | 19 | 49 |
| 2.728 | L2 | 48 | 1 | before_B_unlock | 89 | 19 | 0 |
| 2.818 | L1 | 49 | 1 | acquired_B | 79 | 19 | 0 |
| 2.911 | L2 | 48 | 1 | after_B_unlock | 89 | 89 | 0 |
| 2.981 | H | 50 | 1 | still_waiting_A | 19 | 19 | 2 |
| 2.988 | L2 | 48 | 1 | post_B_release | 89 | 89 | 49 |
| 2.993 | L1 | 49 | 1 | post_B_release | 79 | 19 | 50 |
| 3.481 | L1 | 49 | 1 | after_B_unlock | 79 | 19 | 0 |
| 3.491 | L1 | 49 | 1 | before_A_unlock | 79 | 19 | 0 |
| 3.680 | H | 50 | 1 | acquired_A | 19 | 19 | 0 |
| 3.852 | L1 | 49 | 1 | after_A_unlock | 79 | 79 | 0 |

## 派生时延

| role | tid | base | 首次继承 | 恢复到 base | 备注 |
|---|---|---|---|---|---|
| L2 | 48 | 89 | +0.888 ms（first_donation，89→79） | +2.911 ms（after_B_unlock，79→89） | |
| L1 | 49 | 79 | +2.647 ms（chain_wait_B，79→19） | +3.852 ms（after_A_unlock，19→79） | |

ASCII 快照（定格时刻的依赖链）：

```
  H(50) --A--> L1(49)
  L1(49) --B--> L2(48)
```
