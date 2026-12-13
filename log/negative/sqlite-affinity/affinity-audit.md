# Dot takeover: SQLite CPU2/3 affinity screen, 2026-12-10

Reference checkpoint: ffac872eced4a772b3ded8cf881b64a84d1b9949; K remains reference. No original files modified.
Input: /home/zhoujingyi/proj63-vm-stage1/rq-sqlite-bg-affinity-1210/block-*-on-affinity/*.serial
sqlite-result-audit.py re-run read-only on all four blocks: 1024 positive and 64 negative results, documented checksums, serial SHA, donation and recovery all verified. New independent row audit uses 128 positive rows per boot, nearest-rank P99, min of BG0/BG1 work divided by positive window wall time. No new guests executed.
| Block | clock e/f | native e P99 ns | candidate f P99 ns | f/e CPU | f/e slower BG rate | zero e/f |
|---|---|---:|---:|---:|---:|---|
| ef busy | TSC/TSC | 820177 | 20184806 | 2.592 | 1.295 | 0/0 |
| fe busy | TSC/TSC | 201751 | 20206246 | 5.079 | 0.899 | 0/0 |
| ef spare | HPET/TSC | 415530 | 225477 | invalid | invalid | 0/2 |
| fe spare | TSC/TSC | 801634 | 983199 | 0.520 | 1.805 | 0/0 |

Decision: no promotion. Two busy f runs have 249 total helped positives out of 256. Both seq0 and seq1 miss help and spend about 20 ms, principally from worker notification to return from its wait; FE seq76 and 109 also miss help; FE seq100 is helped but has 15.725 ms wait and only 0.118 ms dispatch, so multiple delay classes exist. No causal attribution to time slice based on numerical coincidence.

Important negative controls: both busy f runs spend ~378ms in 8 normal negative requests, while e runs spend ~4ms. All 16 candidate negative requests have wait ~20.89–41.99 ms, and no assistance, compared to ~0.11–1.06ms native. Some candidate waits remain ~20ms despite short dispatch, so the ordinary path must be examined as well. PROOF polls/reads=8/8 on both negative arms. The positive-window CPU ratio is not contaminated arithmetically by negative-window CPU, but any lifecycle effects remain to be checked.

Positive-window CPU: 68%/64% of extra group CPU in busy ef/fe is background CPU; the rest is not assigned to BPF. The positive windows are 2.77x/5.48x longer; average occupied cores actually decrease. Retain frozen full CPU and background fairness criteria. Separate H/L/W CPU and other residual instead of subtracting away background cost.

Next: preserve all samples and generate a separate, non-promotional diagnostic fixture using four existing timestamp partitions with no new timed reads. Then isolate default ordinary scheduling, eligibility timing, actual worker dispatch and post-worker completion delay. Compare to existing CPU2 co-location under qualified same conditions. No blind parameter search, no removal of startup samples. Delivery work in parallel.
