# Phase 3 · 四种运行配置、无竞争代价和调度类转换

当前实验与同仓库 tests/proj63/four-mode/README.md 合读。真实冷启动输出及全部失败尝试保存在 raw.tar.gz。运行目录 ~/proj63-vm-stage1/phase3-modes.HXvuLw。相同 Linux 6.18 x86-64 测试内核只有 CONFIG_PROJ63_MUTEX_PI 一位不同，HPET、4 vCPU TCG、相同 guest、相同启动顺序、相同固定工作量。collector 的 stdout/stderr 应分开记录，测试输入以归档为准。

| 当前 BTF 入口，四靴/臂 | 无争用 wall ns/锁对 | CPU ns/锁对 | FIFO 受阻至获取 µs | 放行低优先级线程至高优先级接手 µs | 受控反转 32 轮 |
|---|---:|---:|---:|---:|---|
| Normal | 56.84 | 56.94 | 4155.64 | 3402.86 | M 先于 L 32 次，fair 全程 |
| LockCoop Only | 6557.22 | 6557.37 | 4543.13 | 3443.73 | M 先于 L 32 次，EXT 全程 |
| PI Only | 54.95 | 57.56 | 1174.38 | 366.18 | L 先于 M 32 次，fair→RT→fair |
| PI + LockCoop | 6311.37 | 6309.27 | 1637.70 | 448.21 | L 先于 M 32 次，EXT→RT→EXT |

上表高优先级线程的时间起点是开始请求，包含夹具同步等待。无竞争结论来自 16 靴各 1 次预热 + 5 次实测，每次真实的普通 mutex 获取和释放 32,768 对。逐靴中位数和配对值均保留。相较相同 PI 宏的无 SCX 配置，全套观察调度在 QEMU 中对私有 mutex 高频快路径的负担很大。该对照同时改变 SCX 和公共调用观测，无法单独归因 BPF 或调度器。端到端 convoy 使用原 pthread 负载；其 p99 仅可精确到直方图区间。本实验不能推出实机速度、全负载性能提升。

新增的 BTF public mutex 观测与旧 kprobe 使用同一正文函数、同一压力和决策逻辑。三个入口在 --mutex-pi 下根据 BTF 实际 void(struct mutex*) 原型选择；内核回报的 FENTRY、FEXIT、FENTRY 链接及 ID 逐一验证。无匹配 BTF 或设置 LOCKCOOP_MUTEX_KPROBE_COMPAT 时用旧普通 kprobe 入口；已有 interruptible 接口继续独立按自身签名验证。已匹配 BTF 但不允许 trampoline 的内核，加载可能报错，可显式选择兼容路径。无需改内核布局或调度算法。

阶段二旧 ELF 92db61c4… 的同样 16/16 合格、128 个反转样本；四臂 solo wall 95.69ns、10307.32ns、60.30ns、15017.45ns。新旧两批按先后运行，没有随机交错；静态前后对比仅用于勾勒代价，不能作新入口的因果性能收益。新 ELF 的功能时间批另有 2 个决策追踪客体 f-d2，记录正常 EXT 上各 30 次、243 次有明确有效来源的同锁短加片；后者八个真实 FIFO 捐赠区间没有实际重复加片，撤销后 EXT/base 恢复。配置改变与运行时类/预算决策范围见测试目录 README。

## 保留的不利样本

早期旧 ELF 的 traced/01-both 在工作全部完成后、用户态注销期间出现内核 NULL 异常；不能由现有栈点名具体探针。另一次独立串口记录因 stdout/stderr 共用文件而交错，无法审计。第一次尝试分离日志时 PID1 读取未创建的 stderr 文件，set -e 导致退出，旧新两个 pilot 均保留。最后使用独立日志文件且只在干净样本作定向审计。新增 BTF 入口避开这些普通 mutex 程序的 perf-kprobe 链接，不证明内核根因消失。初次编译 CPU 计时夹具少一个头文件的失败日志也已保留。

## 核验与再运行

```sh
e=evidence/proj63/2026-12-07-phase3-four-mode
w=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$w"
python3 tests/proj63/four-mode/analyze.py "$w/f-matrix" "$w/verified"
python3 tests/proj63/four-mode/check-cooperation.py "$w/f-d2"
```

inputs.tar.gz 含两 bzImage、两份完整 config、普通和追踪 initramfs、实际新工具。解开后可使用相同 run.py，--repo "$PWD" --images "$w/kernels" --initrd "$w/f-root.cpio" --qemu-lab "$HOME/proj63-vm-stage1" --profile futex --out NEW_DIR 重跑 16 靴，或把 initrd 换作 f-d2.cpio 并加 --pilot --arms coop both 重跑两个追踪组合。编译使用上一阶段普通 mutex 系列镜像的 kernel/locking/proj63_route_probe.c 追加本次 solo.inc，两种宏位不变，原版工作与 Pi 机制不变。快照按四个冷启动区组汇总，重复粒度是客体而不是同一客体内 32768 对操作。

## 新 ELF 的普通 mutex 历史夹具回归及兼容路径

同一最终 ELF 下强制环境变量选旧 kprobe 的两个独立客体均正常通过。共有 16 个 FIFO 反转窗口，宏关／开分别有 11／252 个可校验正加片。没有普通 BTF 探针链接记录。相同 ELF 在默认 BTF 入口的两个客体各报告三条由内核证实的普通 tracing 链接。

原冻结压力矩阵原样测试两批，分别 11/12 与 10/12。首批 05-native-trace 的第 0 轮，TID 228 的有效等待在工作结束后 223390 ns 才被观测，229 没有匹配记录。第二批 05-native-trace 的独立 sleep witness 失败，07-pi-trace 的串口一行含有 clocksource watchdog 在加载器消息中间的异步打印，无法按旧格式无歧义验收。所有这些均按原判据拒绝并保留。

另设确定性准备条件的正控，独立测试补丁 ready-control.patch 仅用于新建测试内核。六名等待者发起真实调用、均已不可运行且为 TASK_UNINTERRUPTIBLE，CPU0 才开放持锁者开始执行原来的 64 ms CPU 工作量，原 FIFO、归因、取消与重试断言照常执行；未将这个工作量改为等待时间。复用此前 typed 场景的 gzip/hex/SHA256 串口封装，验真后才重放。该独立批次最终 12/12，32 个 FIFO 对照、1039 次有独立来源的实际加片；33 个定向负例全被拒绝。这项有准备屏障的功能结果不用于替换原来两批的分母。原冻结标签保持不变。

回放这一批可执行：

```sh
python3 tests/proj63/route-stage1/audit.py "$w/ready" "$w/ready-verified"
python3 tests/proj63/route-stage1/check-negative.py "$w/ready"
python3 tests/proj63/four-mode/check-cooperation.py "$w/compat"
```
