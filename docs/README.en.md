# KernAdapt-PI

Xinjiang University · Team -xju- · Proj63, Linux lock priority propagation

The [competition overview](../README.md) lists the current presentation and video status. The [design report](../proj63-Linux锁优先级传递.md) covers priority inheritance, withdrawal and scheduling. The [evidence index](README.md) separates the native-lock comparisons, the independent scheduling experiments and the writer reservation study.

## Review the implementation

- [Lock paths and configuration](../kernel/patches/stage3/Q.md). Native non-RT spin locks retain their original semantics. Only explicitly migrated, sleepable rwlock call sites use the PI path.
- [LockCoop and the controller](proj63/kernadapt-cooperation/architecture.md). The host selects a configuration for the next guest boot. The guest checks lock and task identity before allocating time or selecting a CPU.
- [Reproduction and limits](proj63/JUDGE_QUICKSTART.zh.md). The main comparisons use x86-64 Linux 6.18 guests. The [six-case replay](../tests/proj63/latency16/review/from_git.py) reads the archived inputs offline.

## Earlier KernAdapt work

[Original architecture](architecture.md), [tools](quickstart.en.md) and [benchmark notes](benchmarks.md) describe the underlying platform. See [source attribution](原作与本届增量说明.md) for the scope of this competition entry.
