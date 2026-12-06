# 受控 rwlock 交接的调度观测

在两份已有 perf 源树的独立副本中编入相同探针。夹具线程优先级、固定整数工作和 CPU 绑定位保持原协议。每次启动按原顺序运行八种负载，仅在 H 获取迁移 rwlock 的 128 个争用窗口收集调度和锁事件。

```bash
base=/home/zhoujingyi/proj63-vm-stage1
old=$base/team.perf.R2
new=$base/team.rwlock-opt.R3/perf
lab=/tmp/p63-rwlock-sched-diag
bash tests/proj63/rwlock-sched-diag/build.sh "$old" "$new" "$lab"
python3 tests/proj63/rwlock-sched-diag/run.py --lab "$lab" --qemu-lab "$old" \
  --blocks 2 --out /tmp/p63-rwlock-sched-diag-run
python3 tests/proj63/rwlock-sched-diag/run.py --replay --out /tmp/p63-rwlock-sched-diag-run
```

旧关、旧开、新开各使用相应既有实际 .config，构建时以 cmp 逐字节核对。生成的 instrumented.sha256 记录两个专用源码树的探针和关键内核源文件，initrd 直接复用相应原镜像。观测事件、实际样本与时间解释见[诊断报告](../../../evidence/proj63/2026-12-06-rwlock-sched-diag/REPORT.md)。
