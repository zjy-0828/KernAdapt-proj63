# chain_cancel 事件表（01-off.chain.log）

- 首个事件：t=0；链路定格：+1.007 ms；violations=0，in_lock=0

| t (ms) | role | tid | cpu | 事件 | base | eff | value |
|---|---|---|---|---|---|---|---|
| 0.000 | L2 | 50 | 1 | held_B | 89 | 89 | 0 |
| 0.502 | L1 | 51 | 1 | held_A | 79 | 79 | 0 |
| 0.503 | L1 | 51 | 1 | attempt_B | 79 | 79 | 50 |
| 0.569 | L1 | 51 | 1 | blocked_B | 79 | 79 | 2 |
| 0.569 | L2 | 50 | 1 | first_donation | 89 | 89 | 51 |
| 0.936 | H | 52 | 1 | attempt_A | 19 | 19 | 51 |
| 1.002 | H | 52 | 1 | blocked_A | 19 | 19 | 1 |
| 1.005 | L1 | 51 | 1 | chain_wait_B | 79 | 79 | 2 |
| 1.006 | L1 | 51 | 1 | full_chain | 79 | 79 | 52 |
| 1.007 | L2 | 50 | 1 | full_chain | 89 | 89 | 51 |
| 1.053 | H | 52 | 1 | signal | 19 | 19 | 10 |
| 1.163 | H | 52 | 1 | interrupted | 19 | 19 | -4 |
| 1.251 | L1 | 51 | 1 | still_waiting_B | 79 | 79 | 2 |
| 1.255 | L1 | 51 | 1 | after_cancel | 79 | 79 | 52 |
| 1.259 | L2 | 50 | 1 | after_cancel | 89 | 89 | 51 |
| 1.330 | L2 | 50 | 1 | before_B_unlock | 89 | 89 | 0 |
| 1.354 | L1 | 51 | 1 | acquired_B | 79 | 79 | 0 |
| 1.410 | L2 | 50 | 1 | after_B_unlock | 89 | 89 | 0 |
| 1.427 | L2 | 50 | 1 | post_B_release | 89 | 89 | 51 |
| 1.432 | L1 | 51 | 1 | post_B_release | 79 | 79 | 0 |
| 1.473 | L1 | 51 | 1 | after_B_unlock | 79 | 79 | 0 |
| 1.474 | L1 | 51 | 1 | before_A_unlock | 79 | 79 | 0 |
| 1.476 | L1 | 51 | 1 | after_A_unlock | 79 | 79 | 0 |

## 派生时延

| role | tid | base | 首次继承 | 恢复到 base | 备注 |
|---|---|---|---|---|---|

ASCII 快照（定格时刻的依赖链）：

```
  H(52) --A--> L1(51)
  L1(51) --B--> L2(50)
```
