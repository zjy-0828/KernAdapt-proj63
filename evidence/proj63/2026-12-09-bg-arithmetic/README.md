# 后台进度与公平性复验

从仓库根目录独立复算，路径参数是新建的空目录。三个 diff 均应无输出。

```bash
p=tests/proj63/pi-completion
e=evidence/proj63/2026-12-09-bg-arithmetic
w=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar xzf "$e/uart.tar.gz" -C "$w"
python3 "$p/bg-arithmetic-summary.py" "$w" | diff - "$e/bg.csv"
python3 "$p/bg-arithmetic-summary.py" "$w" charge | diff - "$e/charge.csv"
python3 "$p/bg-intervals.py" "$w" | diff - "$e/intervals.csv"
```

0 为原生，9 为 K 模式，q 为新的运行时间记账。冻结 K 和新工具同 ELF 的关闭组分别在两批独立对照运行；跨批直接相除不能当作单因素效果。间隔由相邻正例的累计算术工作差得出。全频原生 87 次停顿中，43 次仅后台线程 0 无进展，44 次仅线程 1 无进展。稀疏采样为 32、45 次。两种频率均未观察到两个后台线程同时停顿。K 各为零。当前原生对照的逐间隔失败发生在 LockCoop 完全关闭时，候选代码自身无法修复这个对照臂。结论不外推到物理机。

独立审查确认运行时间候选以单 CPU 亲和及线程名称前缀筛选，覆盖范围可能大于实际登记的服务线程。关闭组为默认。候选的 P99 与 CPU 相对同 ELF 关闭组均退化，撤下候选。每靴只有 128 个正例。运行权限限本地 WSL/QEMU；物理目标机尚未提供。本轮未证明真实应用中的联合优势。
