# Phase 4 · 反转、多等待者、双锁链的四配置固定负载对照

使用 Phase 1 完成重试验收的两个 Linux 6.18 x86_64 镜像及 Phase 3 的 241e823 工具（ELF SHA256 a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af）。每次从冷启动执行原八个夹具场景，未更改 kernel 或工作线程。16 次启动按四序列平衡；每臂四个冷启动，合计 128 个场景均通过原正确性判据、80 个具名线程的等待被计时。CPU 拓扑在 cpu.txt，QEMU 绑定宿主逻辑 CPU 0,2,4,6（四个不同物理核），应用实验绑定 12,14,16,18，二者不共用这些核心和它们的 SMT 同胞。共享内存和宿主运行背景仍可影响两组。仅形成本机结论。

| 毫秒；每靴最差等待的四靴中位数 | Normal | LockCoop Only | PI Only | PI + LockCoop |
|---|---:|---:|---:|---:|
| 单锁反转，高优先级 H | 18.765 | 18.287 | 1.122 | 1.882 |
| 单锁多等待者，H/W 两人取最大 | 1.266 | 1.766 | 1.601 | 1.754 |
| 双锁链，H 等 A 和 L1 等 B 取最大 | 1.195 | 2.337 | 1.722 | 2.403 |

waits.csv 包含每次实际 TID、角色、锁编号、请求/取得时间。summary.csv 另列观测到的最差单线程等待、该靴编号和角色。每次实际获取和释放、有效优先级以及所有权顺序以原判据复核。反转场景对 PI 的响应明显；多等待者和锁链在这一门控负载上没有相同方向的收益。门控与干扰时间均进入等待，因此不可读作无干扰锁实现成本。四臂每个命名场景只有 4 或 8 个等待值，不估计 P99、P99.9 或饥饿上限。

cpu.csv 保留 /proc/stat 客体全 CPU 合计的原始忙/总 tick 和百分比，窗口含整个八案夹具、串口与两次计数采样，不代表单个线程或调度器独占 CPU 成本。每靴总量仅 49–104 ticks，量化误差明显。原夹具没有单线程 CPU 计数。此实验为有限次数的核内任务，性能指标使用等待，不为它们构造 TPS。

## 离线复验与重跑

```sh
e=evidence/proj63/2026-12-07-phase4-kernel
t=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$t"
python3 tests/proj63/kernel-four-mode/analyze.py "$t/matrix" "$t/results"
for f in waits summary cpu; do cmp "$e/$f.csv" "$t/results/$f.csv"; done
tar -xzf "$e/input.tar.gz" -C "$t"
tar -xzf evidence/proj63/2026-12-07-mutex-retry/kernels.tar.gz -C "$t"
python3 tests/proj63/kernel-four-mode/run.py --repo "$PWD" --images "$t/kernels" \
  --initrd "$t/root.cpio" --qemu-lab "$HOME/proj63-vm-stage1" --out "$t/rebuilt"
python3 tests/proj63/kernel-four-mode/analyze.py "$t/rebuilt" "$t/recomputed"
```

每一格命令、开始与结束时间、宿主负载、镜像和串口校验值、完整原始串口在 raw.tar.gz 的 matrix/ 内。该组 16 靴未作择优重试或样本剔除。
