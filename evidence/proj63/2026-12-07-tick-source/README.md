# Phase 1 · LockBoost tick 压力来源诊断

基准 9c7e446，实验目录 ~/proj63-vm-stage1/tick-source.VJ0iHE。项目运行源码未改。observe.patch 只应用于实验室源码副本；calibration.patch 仅应用于第二份校准副本。历史失败及上一轮候选完整保留。

## 原因和边界

原串口里 owner 230 首次加片时，224 和 225 已发起请求；它们均在加片后才打印普通 WAIT。该靴未记录 contended_tasks 的来源时间，不能事后指定其中一人为来源。tick 读取的是按 owner 聚合的 waiter_count/last_contention_ns/active_key，并不选择某个独占“捐赠者”。add_waiter 先发布压力，再刷新锚点和统计，最后才发出原 WAIT。不同 CPU 因此可以观察到相反的日志顺序。

诊断事件 14 在普通内核 mutex 压力写入之前记录 owner、waiter、公开地址以及即将写入 last_contention_ns 的原始 now；事件 15 在实际加片路径报告衰减判断附近采样的时间戳、计数和 tick 入口时钟，紧接着使用旧 kind=8 核对真实 slice 增量。这些附加读取与调度器读取之间没有新增锁；它们不能构成全局原子快照。原衰减门槛为 200 ms。按同锁、同 owner 和唯一来源时间匹配，再查原夹具各 waiter 请求、实际等待、底层返回和取得锁的时间。这里“新”指 tick 决策时该来源的公开 WAIT 尚未打印；“既有”指它已经打印。过期按实际等待结束或超时判断。不能匹配、缺记录或读取相互矛盾保留为未知。确认无来源需要完整生命周期反证；不可把不能匹配直接算作幽灵压力。本分析覆盖持锁工作窗口中的 site=4 短加片，并不穷举系统全局压力。

## 实验和严格回归

- 原矩阵：12/12，539 个目标加片均关联既有有效等待，原 28 项负例全部拒绝。
- 只增加来源观测的追加组：预列 24 靴，宏开／关交替。严格 23/24；18-native-trace 未过旧 EXT waiter/owner。3296 个动作中，3286 对应既有等待，10 个在其最新来源的公开 WAIT 之前做出决策。每个动作均成功关联。没有一次动作记录早于同对象全部 WAIT，不能据此宣称自然复现原 78.960 µs。
- 阳性校准：单独的 ELF 在普通 mutex 发布压力之后、原 WAIT 打点之前进行 1024 次取时，故意拉大观测窗口。两次 PI 靴被原 action eligibility 拒绝，第三份可读取的宏关串口未过普通夹具快照。三份共 491 次加片，459 个既有、31 个新、1 个证据不足。9 次实际加片记录早于同轮首个公开 WAIT。另一次宏关客体在注销路径 kernel panic，缺少完整事件状态，整个样本不纳入归因。四靴严格通过数 0/4；校准改变时序，不能作为发生率估计或正常回归。panic 堆栈涉及 unregister_ftrace_function、disarm_kprobe_ftrace、perf_kprobe_destroy，未确定具体探针或根因。
- 一个直接证据是校准 01-pi-trace trial 1，owner=222、waiter=215，压力时间 3547950310，tick 时间 3548231520，加片记录 3548257110，首条 WAIT 3548982230 ns。对应请求仍在同一把锁上，底层返回与获取均在动作之后。证实新的真实等待压力可以导致原严格判据拒绝；历史那一条的精确来源仍未知。未发现可确证的过期或无来源加片。

## 建议的最小修复（待审批）

在普通 mutex 等待路径给已核验的等待实例分配明确身份，把压力发布前后的时间与对象、实际 owner 绑定。在 tick 取证中引用所见的来源身份并验证等待有效区间；保留 action 和原 WAIT 各自真实时钟。只允许有同对象、同持有者且在动作时有效的等待授权动作，不允许用较早的请求、未来的 WAIT 或宽松时间窗放行。先验证并发时一致性、拒绝旧代、已撤销与无来源的负例。注销异常单独跟踪，不与压力归因合并。此次未实施上述修复，Phase 1 未冻结。

## 复验

在仓库根目录设 e=evidence/proj63/2026-12-07-tick-source，创建新临时目录 d，解开 raw.tar.gz 后运行：

```sh
e=evidence/proj63/2026-12-07-tick-source
d=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$d"
python3 tests/proj63/route-stage1/audit.py "$d/matrix" "$d/replayed"
python3 tests/proj63/route-stage1/check-negative.py "$d/matrix"
python3 "$e/replay.py" "$d"
python3 "$e/cal-replay.py" "$d"
for arm in matrix follow cal; do python3 "$e/analyze.py" "$d/$arm" > "$d/$arm.csv"; done
```

两个 ELF、BPF 对象、initramfs 在 tools.tar.gz，内核沿用上一轮 retry 的 kernels.tar.gz。各 boot.json 含完整命令与输入和串口 SHA。追加及校准逐靴沿用 audit.inspect；额外时间分类见 CSV。代码差异在两份 patch。本轮 Astra 子智能体因额度限制未完成独立审查。
