# chain_cancel 事件表（01-on.chain.log）

- 首个事件：t=0；链路定格：+1.966 ms；violations=0，in_lock=0

| t (ms) | role | tid | cpu | 事件 | base | eff | value |
|---|---|---|---|---|---|---|---|
| 0.000 | L2 | 51 | 1 | held_B | 89 | 89 | 0 |
| 0.711 | L1 | 52 | 1 | held_A | 79 | 79 | 0 |
| 0.714 | L1 | 52 | 1 | attempt_B | 79 | 79 | 51 |
| 1.342 | L1 | 52 | 1 | blocked_B | 79 | 79 | 2 |
| 1.344 | L2 | 51 | 1 | first_donation | 89 | 79 | 52 |
| 1.865 | H | 53 | 1 | attempt_A | 19 | 19 | 52 |
| 1.961 | H | 53 | 1 | blocked_A | 19 | 19 | 1 |
| 1.965 | L1 | 52 | 1 | chain_wait_B | 79 | 19 | 2 |
| 1.965 | L1 | 52 | 1 | full_chain | 79 | 19 | 53 |
| 1.966 | L2 | 51 | 1 | full_chain | 89 | 19 | 52 |
| 1.978 | H | 53 | 1 | signal | 19 | 19 | 10 |
| 2.128 | H | 53 | 1 | interrupted | 19 | 19 | -4 |
| 2.269 | L1 | 52 | 1 | still_waiting_B | 79 | 79 | 2 |
| 2.274 | L1 | 52 | 1 | after_cancel | 79 | 79 | 53 |
| 2.278 | L2 | 51 | 1 | after_cancel | 89 | 79 | 52 |
| 2.374 | L2 | 51 | 1 | before_B_unlock | 89 | 79 | 0 |
| 2.410 | L1 | 52 | 1 | acquired_B | 79 | 79 | 0 |
| 2.467 | L2 | 51 | 1 | after_B_unlock | 89 | 89 | 0 |
| 2.484 | L2 | 51 | 1 | post_B_release | 89 | 89 | 52 |
| 2.490 | L1 | 52 | 1 | post_B_release | 79 | 79 | 0 |
| 2.567 | L1 | 52 | 1 | after_B_unlock | 79 | 79 | 0 |
| 2.568 | L1 | 52 | 1 | before_A_unlock | 79 | 79 | 0 |
| 2.571 | L1 | 52 | 1 | after_A_unlock | 79 | 79 | 0 |

## 派生时延

| role | tid | base | 首次继承 | 恢复到 base | 备注 |
|---|---|---|---|---|---|
| L2 | 51 | 89 | +1.344 ms（first_donation，89→79） | +2.467 ms（after_B_unlock，79→89） | |
| L1 | 52 | 79 | +1.965 ms（chain_wait_B，79→19） | +2.269 ms（still_waiting_B，19→79） | |

ASCII 快照（定格时刻的依赖链）：

```
  H(53) --A--> L1(52)
  L1(52) --B--> L2(51)
```
