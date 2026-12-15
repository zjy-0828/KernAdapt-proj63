# 历史统计与图形输出

**两种独立实现都重现了历史表。** 这是同一数据的两种算法检查，不是两个独立实验室重复测量。

| 原始批次 | 启动设计 | 全部有效行 | 摘要组 | 已核对的时间值 |
|---|---|---:|---:|---:|
| 2026-12-06-mutex-chain | 宏关/开各 20 靴，每靴 7 场景 | 280 | 14 | 24 |
| 2026-12-06-stage2 | 宏关/开各 20 靴，每靴 5 场景 | 200 | 10 | 24 |

每臂 20 个样本的中位数取第 10、11 个有序值的平均，P95 取第 19 个，另核对最大值。反转场景分别算公开请求到获锁和闸门放行到获锁；多等待者及无争用场景只算 wait。取消、致命信号和双锁功能场景不填等待时延，不以 0 补缺。这里不报 P99 或性能显著性。

本包 `check_history.py` 在解析之前先检查 41 个 Git 原件的 SHA-256，解析时要求两批 `pair × group × case` 无重复、无缺项、每一条有效，复核 H 请求/获锁时间戳及反转放行时间戳。两个批次分别在内存中去掉一行、重复一行、改动等待值，均应拒绝。两份历史 Mixed 串口各 3 子例，另各改一次 e2，均应拒绝。共 8 次拒绝非 8 次实际内核错误。见 [independent.txt](independent.txt)。

另在隔离目录使用收到的 v3 版本 `recompute_wait_stats.py`（SHA-256 `ced1d42980f5f5600a483522589c1e18b77aa3db1053b03127a170892d5cd997`）和 `viz_chain.py`（`0cd046be63f8b6673b2906c76c70861b47074acff645f635a726fa81b821a695`）。前者原样输出见 [mutex-chain](mutex-chain-v3.txt) 与 [stage2](stage2-v3.txt)。只运行这两个已检查的离线工具，不假设其所属 Makefile 已在工程中安装。原工具和私有仓库不随包重发。

```bash
# REPO、V3、OUT 设为仓库、收到的 v3 目录及全新输出目录的绝对路径
D="$REPO/evidence/proj63/2026-12-06"
for b in mutex-chain stage2; do
  python3 -I -B "$V3/02-离线工具/recompute_wait_stats.py" --evidence "$D-$b" || exit 1
done
for arm in on off; do
  for case in chain_release chain_cancel; do
    python3 -I -B "$V3/02-离线工具/viz_chain.py" --log "$D-mutex-chain/01-$arm.chain.log" \
      --case "$case" --name "$case-$arm" --out "$OUT" || exit 1
  done
done
```

四组 `.mmd` 图及 `.events.md` 事件表来自普通 mutex 双锁实验第 01 对。仅将图视为两条已证实等待边的 full_chain 时刻快照；开始请求不等于已阻塞，读数出现时间不等于内核动作发生时间。该批中 L1 为 **79**，不是 Mixed 11 的 **59**。尤其注意 `chain_cancel-on.events.md` 派生表只连接首次提升与首次回到基础值，不能省略原事件表里 L2 的 89→79→19→79→89。日志输入含原始串口时序；没有模拟或补造新样本。
