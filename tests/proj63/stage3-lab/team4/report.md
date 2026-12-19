# 第 4 组复核交接 · 2026-12-20 05:30:51 +08:00

**当前未通过新矩阵。** 主控已完成首个内核与外部模块的编译。在隔离负例退线程时触发夹具断言，作业 rc=1，未到正常客体结束标记。本快照的 #13 为 0/28 个完整组，#14 为 0/8 个完整目标组，#16 尚待 4 vCPU 调试正例与独立负例复验。#18 已复核历史三槽和两例真实候选，正式两槽第三读者的新一千轮仍待执行。当前快照与后续实跑分列，最终以主控更新后的验收记录为准。

分支 `research/ka-stage3-1220`，WSL2 Ubuntu-22.04。工作目录 `~/ka-stage3-1220/team4`。首次 Windows 只读时间 05:15:37，WSL 首次核对 05:16:19。最后核查仓库 HEAD 为 `01b6cc8`。第 4 组只在独立目录留档，未自行启动构建、客体或后台监控。Codex 辅助复核。

## 首组故障与修正

- 初次构建见 `../logs/cfgbuild01.log`。Linux 已有 idle_task，主控以 `d5adce9` 修正同名问题。增量构建 `../logs/cfgbuild02.rc` 为 0。镜像 `../cfg02-11111-11/bzImage` SHA-256 为 `c39a35c00ef907b1f7fb7394c76c5984d51e7d3a647e16ce76bcf4b837779ddf`。保存配置、导出和入口核查通过，D=1、H=1、PROVE_LOCKING 与 DEBUG_RWSEMS 均开。
- `smoke01/11111-11/module.log` 显示外部模块 CC、MODPOST 和 LD 成功。先用原 busy.cpio 运行独立负例，未进入含模块的正例，不能据编译结果认定加载、卸载或 WW 争用成功。旧串口记录 mutex、ww_mutex、ww_acquire_ctx、rwsem、显式线程态锁大小依次为 136、144、136、160、616 字节，仅代表该配置。
- `smoke01/11111-11/guest-negative/serial.log` 先记录完整八项 REJECT，随后在第 307 行 `ka_config_idle(current) && !signal_pending(current)` 断言 panic。QEMU 进程退出码虽为 0，`result.json` 的 ok=false 且缺少 END、KA_GUEST_DONE 与结束绑核快照，必须保留失败。串口摘要为 `298cfbf43eab751fe9818a38801ec2f22627d5fa214456be7349542e761ae109`。
- 退出通知可解释该断言。Linux `kernel/kthread.c` 第 786–789 行在 kthread_stop 中设置 TIF_NOTIFY_SIGNAL。`include/linux/sched/signal.h` 第 381–395 行表明 signal_pending 同时包含这一通知与真实信号标志。旧串口无法拆分断言内两个条件的值。已交 `retire.patch`，主控通过 `0855e62` 应用。RETIRE 仍检查 PI、blocker、优先级和 task_sigpending，其他操作保留完整 signal_pending 检查。修正版 configtest.c SHA-256 为 `7e49c77fbefcfc7fce22055276a1ea9113d3f79d25de32b4be081c14914c7e27`。该修正尚待重编启动。

## 可复核结果与续跑

两批历史三槽串口均通过离线判定，每批 20 靴、60 场景、20 次 -ENOSPC 和 180 次 -EDEADLK。各批独立拒绝 6 处证据变异，原始身份与计数见 `history.json`。静态追加候选中 KSMBD 的 shares_table_lock 可继续核验，ADFS 的 adfs_dir_rwsem 因回调、I/O 及实验性写路径暂时排除。详见 [判据、配对和候选](scope.md) 与 [调用点](sites.tsv)。

`audit.json` 是交接时的快照。复核脚本已验证首轮失败记录及严格模式缺项返回，成功组的端到端验收需等真实客体数据。主控须持有 fd9 的 host-heavy.lock、确认其他作业未占用客体后再运行。旧 cfg02 夹具已过期，不再用 reuse。可保留旧构建产物并复用其对象目录以节省重编时间。第一组通过后方可用 rest 顺序补齐余下 27 组。

```bash
S="$HOME/ka-stage3-1220"
unset KA_LEGACY
KA_OBJ="$S/cfg01-11111-11/obj" bash "$S/team4/matrix.sh" smoke02 11111-11
bash "$S/team4/matrix.sh" batch01 rest
python3 -IB "$S/team4/audit.py" "$S" --complete > "$S/team4/audit-final.json"
```

上述批名均为接续示例。已有同名目录时改用新名。缺组时可按 `summary.missing` 向 matrix.sh 传入具体组合，完整复核前不能把计划数量计为已运行。
