# #10 · a01 单因素补测复核

[归因原始收据](../../../logs/xtra02/attribution.json) 的阶段返回码为 1。两次新增启动中，01 完成，10 在第 7 轮触发原始 5 秒等待断言。两次 QEMU 退出码均为 0。[10 的客体收据](../a01/claim-only/smoke/result.json) 记为 `ok=false`，无 END、DONE、SHUTDOWN 及运行后绑定快照。`missing=["10"]` 指缺完整有效单元，已有失败记录及 6 条完整行均保留。

## 命令及计数

[队列第 63 行](../../../logs/xtra2.sh#L63) 的 `python3 -IB "$a/cross.py" --batch a01 --run` 只加载 00、11 的历史串口，再分别启动 10 和 01 各一次。[启动入口](../cross.py#L186) 传入 `ka_cancel=smoke`。去掉 `--run` 的读取命令不新增重取。各靴内核参数均为 `console=ttyS0,115200 loglevel=7 panic=-1 nokaslr ka_cancel=smoke`。

| 串口与因子位（claim、signal） | 来源 | ordered 明细 | 竞争明细 | progress 汇总 | release 汇总 | 本靴已确认 | cross.py 有序汇总 |
|---|---|---:|---:|---:|---:|---:|---:|
| [00 F](../../../cancel01/smoke/serial.log) | 旧 | 8 | 9 | 3 | 4 | 24 | 8 |
| [11 两改动](../../../cancel02/smoke/serial.log) | 旧 | 8 | 9 | 3 | 4 | 24 | 8 |
| [10 claim-only](../a01/claim-only/smoke/serial.log#L249) | 新 | 6 | 未执行 | 未执行 | 未执行 | 6，无 END | 无 |
| [01 signal-only](../a01/signal-only/smoke/serial.log#L249) | 新 | 8 | 9 | 3 | 4 | 24 | 8 |

[夹具第 437–443 行](../a01/claim-only/ka3_cancel.c#L437) 在每次 `run_one` 末尾执行一次写锁 trylock、校验、释放、复查空锁，随后 `rechecked++`。每条完整 ROW 都是 1 次，双写者行也只计 1 次。[有序汇总](../cross.py#L166) 的 8 次含信号先到和授权先到各 4 次，已计入整靴。[运行顺序](../a01/claim-only/ka3_cancel.c#L537) 和 [01 串口](../a01/signal-only/smoke/serial.log#L267) 对应如下。

| n | 子命令或用例 | 01 每行重取 | 10 每行重取 |
|---|---|---|---|
| 1、2、3、4 | ordered(1) 休眠读者，槽 0、1 各信号和授权 | 1、1、1、1 | 1、1、1、1 |
| 5、6 | 运行读者槽 0 信号和授权 | 1、1 | 1、1 |
| 7 | 运行读者槽 1 信号 | 1 | 当轮中断，无 ROW，未确认 |
| 8 | 运行读者槽 1 授权 | 1 | 未执行 |
| 9、10、11 | races(3) 的 run | 1、1、1 | 未执行 |
| 12、13、14 | races(3) 的 sleep | 1、1、1 | 未执行 |
| 15、16、17 | races(3) 的 reuse | 1、1、1 | 未执行 |
| 18、19、20 | progress(1) 的 last、cancel、downgrade | 合计 3，按源码每轮 1 | 未执行 |
| 21、22、23、24 | releases(4) 的四次双写者 | 合计 4，按源码每轮 1 | 未执行 |

尾部 7 次不输出逐轮 ROW，由两行汇总、末尾 `serial == rechecked` 及 END 交叉确认。01 的 END 为 `total=24 cancel=8 within100ms=8 grants=16 reacquire=24`。新补测计划共 48 轮，30 次重取有证据，10 的第 7 轮中断，其后 17 轮未启动。未执行轮不记为失败或响应时间样本。

## 超时证据与归因边界

[10 串口第 257 行](../a01/claim-only/smoke/serial.log#L257) 对应运行读者、槽 1、单写者、信号先到。[原断言](../a01/claim-only/ka3_cancel.c#L100) 为 `wait_for_completion_timeout(event, LIMIT)`，`LIMIT=5*HZ`，本配置 HZ=1000。串口记录 `send=1812916942 sent=1812919146 now=7174061013` ns。从发送前、发送返回到 panic 取时分别为 5,361,144,071 和 5,361,141,867 ns。信号发送成功，具体等待点可能为第 367、414 或 415 行。缺少 ret、rc，API 响应时长删失，不能将上述间隔当作响应时间或其下界。未触发[第 424 行独立的响应上限断言](../a01/claim-only/ka3_cancel.c#L424)。

| 信号先到，ret − send，ns | 休眠槽 0 | 休眠槽 1 | 运行槽 0 | 运行槽 1 |
|---|---:|---:|---:|---:|
| 00 | 139725 | 34631 | 1511315398 | 1971562453 |
| 11 | 30230 | 84156 | 35958 | 28454 |
| 10 | 48437 | 34125 | 1390904344 | 删失 |
| 01 | 25940 | 71592 | 97320 | 56623 |

两次补测使用相同的嵌入配置、夹具、QEMU、BIOS、initrd 和宿主启动标识。KVM 4 vCPU 依次绑定宿主 2、4、6、8。PREEMPT=y、PREEMPT_RT 关闭，启用 PI 和调试。10 仅有运行前绑定记录。字段 `w_cpu` 采样 `on_cpu` 状态，不能作 CPU 编号。10 第 5 轮为 1，01 第 5、7 轮为 0。

可作完整描述性比较的边只有 00→01（signal）和 01→11（claim）。运行读者两槽在 00→01 均从秒级降至 100 µs 内。10 的槽 0 仍慢，槽 1 无可用时长。10→11 与 00→10 只可对照已完成的相同用例。01 与 10 同时改变两因素。00 的 rtmutex 源码依赖留存的 F 前像。每个有序条件仅一次，读者先登记，调度状态有差异。无法据此判定 claim 无效、断言确切根因、估计交互作用或时延分布。

在此目录执行 `python3 -IB review.py | cmp - check.json` 可只读复核。[明细](check.json) 保留每个 ROW 的串口行号、返回码及重取计数，汇总推得的轮次单列。复核成功表示与原失败记录一致。
