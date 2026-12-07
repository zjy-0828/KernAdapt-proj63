# Phase 2 显式线程读写锁及普通 rwsem 观测回归

本阶段在 Phase 1 冻结基线上使用原 Linux 6.18 功能镜像。显式锁补丁和客体 C 夹具与原阶段四一致。运行的是当前编译的组合调度器，ELF SHA256 为 92db61c4f6bd65e4544783f262028ce147ea702ee326cc996fd39f9b3a0fdae5。实验目录位于 WSL 的 ~/proj63-vm-stage1/phase2-typed.TWpCyC。原时间、原记录和失败全部单独保留。

## 实际观察与修复

原严格矩阵 07-on-both 的 trial 3，owner 249 在 4216568229 ns 被加片 500000 ns，同对象首条 WAIT 在 4216584469 ns，动作提前 16.240 µs。源码先向 typed_waits 登记经真实后端、独占写者和任务身份核验的等待，然后 add_waiter 发布可用压力，最后才记录 WAIT。当前将 WAIT 记录移至已成功登记之后、发布通用加片压力之前。普通 rwsem 有同样的观测顺序，一并校正。保留真实竞争入口、快照与所有原加片授权条件，未改 Linux PI 或调度策略。新负例验证真实对象、增量正确但早于首条等待的动作仍被拒绝。

两次中间批的串口在正在输出的事件字段中插入 hrtimer 告警，原判定分别拒绝 06-on-trace 和 07-on-both。客体现在对完整 loader.out/err 合并文件计算 SHA256，经 gzip 与 hex 编码分帧输出。原始串口和所有 printk 均保留；解码后仍要求用户态输出字节与客体 SHA 完全相同，内核消息仍参与故障检查。两次传输方案预跑分别因 PID1 初始化取值失败和 BusyBox 缺少 base64 而未通过。真实文件均见 attempts.tar.gz。中途拒绝的批次未将未运行的靴计作成功。原 07-on-both 失败后另执行原计划第八靴保留。

## 最终边界与实测

- 显式 API，宏关/开各运行调度器适配器关闭、开启、追踪和与普通 rwsem 同时追踪四模式，8/8 完整通过。每靴 6 个 FIFO 优先级正负对照。宏开真实可识别的独占写持有者有效优先级从 120 提升到 19 后恢复到 120。适配器开启的三个 PI 靴均观察到 6 次捐赠与 6 次恢复；宏关未观察到捐赠。两次完整 PI 追踪分别有 244 和 255 次工作窗口内目标动作，每条增加 500000 ns。
- 八靴均运行两个并存的线程态读持有者；写者需等待最后读者退出。匿名读者的有效优先级仍为 120，未据此声称多读者任务级 PI。宏关显式接口仍为自旋锁，宏开后仅可在允许睡眠的线程上下文使用。
- 每靴均在独立原生 rwlock_t 上执行真实硬 IRQ 及 timer softirq。hard=disabled=1，hard_try=0，soft=1，soft_try=0，最终值 68。普通未包装的原生锁没有自动升级、多读者捐赠或在中断上下文睡眠的功能声明。
- 常规 rwsem 功能客体为原生、独占写者 PI、自动读者 PI 三种镜像与三种适配模式，共 9/9 通过。两组独立负例分别 10/10、7/7。未测 PREEMPT_RT、其他架构或硬件性能。
- 当前结果限 Phase 2 功能与观测边界。更多读者组、容量与撤销回归另有专项证据。

## 离线复验

从项目根目录执行。归档保留具名运行参数、内核/配置/ELF/串口身份；typed 的原始内核镜像仍在同级 2026-12-07-route-stage4 的 inputs.tar.gz。普通 rwsem 对照内核和最终 ELF 随 rwsem/inputs 归档。

```sh
e=evidence/proj63/2026-12-07-phase2-rw
(cd "$e" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
tar -xzf "$e/functional.tar.gz" -C "$work"
python3 tests/proj63/route-stage4/matrix.py replay "$work/hex"
python3 tests/proj63/route-stage4/check-negative.py "$work/hex/07-on-both/serial.txt"
python3 tests/proj63/route-stage3/batch.py replay --out "$work/rwsem"
python3 tests/proj63/route-stage3/check-negative.py "$work/rwsem/03-3-on/serial.txt"
```
