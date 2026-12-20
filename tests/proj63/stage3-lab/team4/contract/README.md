# #16 配对边界和双实例队列补测

2026-12-20 北京时间 08:00 开始静态准备。WSL2 Ubuntu 22.04，Linux 6.18 x86-64 非 RT，Codex 辅助。交接时未编译本模块、未生成补测镜像或启动客体。已按原 Module.symvers 核对所需主要导出，run.sh 和 init 做语法检查，verify.py 做 AST 语法检查。实际模块链接、运行及判读待主控完成。

## 原镜像与运行入口

复用 team4/smoke02/11111-11/build/bzImage，SHA-256 为 `33f7f1802ee4cf2f397e62e6a1084a88807b91adc2f5354337570056aec0eaf3`。脚本固定检查原 .config、System.map、Module.symvers、镜像和 cfg01-11111-11/obj 对应副本，且构建前后核查候选功能源。仅通过 M= 编译 GPL 外部测试模块。开启 PROVE_LOCKING、DEBUG_LOCK_ALLOC、DEBUG_RWSEMS、LOCKDEP、DETECT_HUNG_TASK_BLOCKER。未使用不可导出的 rwsem_owner 或私有 rtmutex 等待者 API，直接核对初始调试布局中的 write_owner，并使用已导出 lock_is_held_type 和内联 rt_mutex_owner。

主控已有 host-heavy.lock 的排他 fd9 并确认其他客体退出后，执行以下命令。check01 需使用未占用的批名，任何失败保留现场。脚本不获取第二把宿主锁，不执行宿主 insmod。测试只由客体 /init 载入，内核命令行仅附加 rdinit=/init，保持内建 ka_config 默认关闭。

```bash
S="$HOME/ka-stage3-1220"
bash "$S/team4/contract/run.sh" check01
```

只读回放使用同一份原始镜像、运行目录和输入文件。

```bash
set -o pipefail
D="$HOME/ka-stage3-1220/team4/contract/check01"
(cd "$D" && sha256sum -c evidence.sha256)
python3 -IB "$D/verify.py" "$D" | cmp - "$D/checked.json"
```

## 两个独立客体

1. **真实配对状态。** 1,000 轮，两个动态初始化并独享 bank 的实例。主任务持 A，实际 kthread 在自身上下文读取 lockdep、A 的任务、guard owner、depth 和物理计数，尝试请求普通释放。夹具在调用前拒绝。确认 A 未改变后，主任务持 B 再按 B、A 顺序释放。另测 A 释放后获准重新获取，成功的 try-read 在 lockdep 中可见且没有登记槽，non-owner 不进入 lockdep 且无槽，经明确完成量交接由真实工作线程释放。每轮检查普通读混 try、重复普通读、错误对象、外来线程、普通按 non-owner 释放、重复释放、try 再混普通和 non-owner 按普通释放，共八个拒绝条件。只有配对正确的调用交给 Linux。
2. **两个方向的队列。** 分别令 A 和 B 为活动实例，另一把全程为空。每把各 100 轮。控制任务写持有时，在 gate 的 wait_lock 内确认读者等待队列仅有工作线程，其授权尚未发出，读者登记在 PI 树且 blocker 指向该对象。控制任务读持有时，观察工作线程持内部 gate 但无独占 write_owner、实际读数为 1，并受阻于唯一登记的 guard。分别读取 gate 和 guard，避免嵌套取得这两把自旋锁。此状态禁止再次 down_read。每次返回都检查两个实例的 reader_waiters、reader_grants、writer_admission、writer_spare、过期字段、计数睡眠标志、两槽、门锁及等待树清空。writer_recent 是历史提示，不要求归零。

Linux 6.18 的 include/linux/rwsem.h 第 373–389 行明确禁止同一实例递归。down_read_nested 仅用于不同对象。开闸持读和写者已关闸时都拒绝递归，仅验证释放后重新获取。本测试不主张同锁 2→1→0 受支持。普通读未占槽时不能只凭无槽判定所属任务。本夹具控制只有一份读引用，并以明确交接区分 non-owner。该判断不能推广到任意匿名读者或并发转交。

## 判定边界

错误码由测试夹具在观察实际状态后返回。没有生成内核错误解锁、生产 API 拒绝码、lockdep 告警或故意崩溃。若发现状态不符，记录 FAIL 并在匹配释放和线程退出后令模块加载失败。若线程无法返回，客体外部 120 秒看门狗处理，不在活动线程仍可能访问代码时强制卸载。串口首轮快照和汇总依赖内核逐轮检查，未记录完整逐轮事件流。

verify.py 核对外部模块符号、原始软件身份、两份 initramfs 中的实际文件、QMP、绑核、退出码和串口顺序，拒绝调试关闭、漏卸载、错误队列或错误释放判定等证据变异。其中变异只针对内存内串口副本，未向内核注入故障。验证通过后才生成 passed 与 evidence.sha256，结果仍只适用于该镜像及测试配置。
