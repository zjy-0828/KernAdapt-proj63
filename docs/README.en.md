# KernAdapt-PI

Xinjiang University · Team -xju- · Proj63 · Linux lock priority propagation

Download the [official v1.0.0 release](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0) for the source code, offline checks, slides and video.

Start with the [competition overview](../README.md), [design report](../proj63-Linux锁优先级传递.md) and [review guide](proj63/JUDGE_QUICKSTART.zh.md). The kernel propagates priority along lock dependencies and withdraws donations on cancellation or handoff. LockCoop checks lock and task identity before extending a time slice or choosing a CPU.

LockCoop, LockBoost, LockNest and the control plane originate from the KernAdapt-PI team’s [original work](原作与本届增量说明.md).

## Reading the results

- [Writer reservation Q](proj63/stage3/final.md) covered 12 reachable PI configurations across four debug settings. Two tested cancellation chains restored priorities in the order 19 → 59 → 89. The 4 ms threshold triggers reservation aging. The longest completed wait in this study was 7.524 ms.
- [Six lock comparisons](原生锁时延原表.md) use native Linux 6.18 locks as the baseline with sched_ext disabled. Each case uses 12 paired cold boots. The [offline replay](../tests/proj63/latency16/review/from_git.py) reads archived timestamps.
- In a [separate scheduling study](proj63/kernadapt-cooperation/continuous-tables.md), adaptive control reduced writer wait P99 by 44.35% against default PI under FIFO interference. Long read sections increased background task M1 completion P50 by 142.04% against the same baseline. All 12 long-read trials reverted on the next boot.

These measurements cover x86-64 guests. Only explicitly migrated, sleepable rwlock call sites use the PI path. The [evidence index](README.md) links to limitations, attribution, team responsibilities and AI use.

## Kunpeng ARM64 functional validation

[Supplementary video (10:44)](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64.mp4) · [Evidence](../evidence/proj63/arm64-kunpeng/README.md) · [Offline package](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)

Linux 6.18 was built natively on a Kunpeng ARM64 cloud instance and booted under QEMU TCG. Each of the three batches passed six boots. After releasing A while still holding B, the bridge thread kept priority 44 with one waiter and returned to 79 after both waiters withdrew. Run `python3 -IB evidence/proj63/arm64-kunpeng/verify.py --all` from the repository root to replay all batches and test the checker on a modified copy. The performance figures above remain specific to x86-64.
