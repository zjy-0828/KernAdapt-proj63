# 第三阶段本地证据索引

本目录与 [阶段验收](../../../docs/proj63/stage3/acceptance.md) 配套。以下相对目录以 Zhou 的 WSL `~/ka-stage3-1220` 为起点。原始验证记录.zip 是该目录的选摘，保留原始字节、路径、启动器、参数、配置、串口、独立内核消息、QMP 和时钟数据，内附 `index.json` 和 `SHA256SUMS`。镜像、内核目录、模块实物和启动盘留在 WSL 原位置，不在 ZIP 或本目录中。部分历史工具依赖本地目录布局。使用这些原件进行离线核对，不在原目录重新运行实验。

[逐靴索引](guest-index.json) 与 ZIP 的 index.json 相同。先从 boots 的 folder 找到 identity.json，再核 cmd 中的内核和启动盘、配置摘要、镜像记录、checkout 或相应 build、source、日志 revision。launcher 返回状态仅表示启动器判据。每个专项还需检查下表的业务断言与纳入规则。历史诊断核、自旋对照、上游 RT 和 P 都有独立的配置与源码改动。不能给所有镜像填同一个提交号。

| 看板 | 复算回执 | 原始证据与解释 |
|---|---|---|
| 03–06 | [旧栈终态](team6-source.json)、[32 片](series-receipt.json)、[评审单片](plain-receipt.json)、[无探针构建](plain-build.json)、[启动](plain-guest.json) | series01、plain02、logs/verify01/plain.log。plain01 和 pair01 预检未通过 AMD P-state 配置要求，未作为有效启动。保留每份补丁的独立检查结果 |
| 07、12 | [初批](team1-replay42.json)、[同对象补测](ops.json)、[最终构建](udf-seal.json)、[同靴 20 对](udf-full.json)、[独立复算](udf-independent.json) | team1/smoke03、paired03、ops01、team1/full/pair02。初批有一靴墙钟逆序，未声称计时。smoke02 输出交错，未纳入。最终同靴使用串口与独立日志，原业务无新增取消入口 |
| 08、17 | [两万轮](team2-readers.json)、[顺序一致模型](team2-readers_sc.json) | f01、c01、results/model01.json。五个窗口、两种 CPU 数，晚发布与匿名引用分开 |
| 09、10、15 | [同行复读](team6-peers.json)、[单因素](attribution.json)、[进展组合](results-progress-audit.json)、[兼容后端](backend.json) | cancel01、cancel02、team3/attribution/a01、team3/backend/b01。保留 claim-only 断言及漏采、原进展中断、初次 RT 串口拒收。RT 续采按 rt02 核验 |
| 13、14、16、18 | [初批 28](configs-28.json)、[完整 48](matrix-48.json)、[实际持锁](contract.json)、[历史接口](team4-history.json) | team4。两个矩阵为包含关系。负例、重建、H=0 读值及调试范围依 [适用边界](../../../tests/proj63/stage3-lab/team4/scope.md) 单列 |
| 19 | [双向跨锁](team6-joint.json)、[原夹具](combined.json)、[独立 72 靴](replay72.json) | joint03/joint 和 legacy01。原 V5 第一次的 v5-01-A 串口拒收，包含有效再试在内共 73 次。跨锁和匿名挡写由联合夹具核验 |
| 11、23 | [历史故障](team5-history.json)、[压力镜像](team5-image-audit.json)、[原三臂](pressure-R.json)、[诊断](pressure-mechanism.json)、[试验](pressure-trial.json)、[独立复核](pressure-independent.json) | press03-N/W/R、team5/press03、first01。导出同时保留 06-P 的墙钟异常与单调时间。原批 24 靴、带探针 6 靴、无探针 P 12 靴分别统计 |
| 24 | [在线采样](soak-live.json)、[时钟与结果](soak-review.json)、[推进间隔](soak-intervals.json) | joint03/soak01。一次连续运行，以客体完成轮次和时间为准。没有组合短测，未替换为无探针镜像 |
| 27、29 | [原编号快照](board.json)、[队列记录](queue.tsv)、[隔离构建](../../../tests/proj63/stage3-lab/README.md) | 交付目录另附可筛选 HTML、上次基线至本地 HEAD 的 Git bundle。未将队员复核记为已完成 |

## 缺少仓库提交字段的镜像

11 个镜像目录没有独立 checkout 字段。f01、c01、cancel01、cancel02 沿用早期实验树，依据各自 files.sha256、实际 rwsem.c、配置、启动参数和 logs 下的构建脚本判定。不要事后给它们追加一个未经证明的 Git 版本。两种单因素与五种共享后端均留有独立 built.json，后端另有 source.json。可从 [接管快照](../../../docs/proj63/stage3/takeover.md) 追踪既有实物与接管后增量的界限。

原始归档的通用扫描仅标出进展中断、一次 UDF 墙钟回拨、claim-only 断言与首轮配置负例退出断言。另由专项判据拒收 UDF、V5、上游 RT 的输出交错以及问题构建。06-P 存在跨时钟时间顺序异常。没有删除原记录或降低门槛。控制面和历史时延保留上阶段归档与计时分段。

## 只读核对

先校验本目录，再从实物重放选定判据。脚本未传 --run，不会启动虚拟机。在原实验室运行。

```bash
set -euo pipefail
cd "$HOME/ka-stage3-1220"
e="$PWD/repo/evidence/proj63/2026-12-20-stage3"
a="$PWD/repo/tests/proj63/stage3-lab"
(cd "$e" && sha256sum --quiet -c SHA256SUMS)
(cd "$a" && sha256sum --quiet -c ../stage3-lab.sha256)
(cd plain02 && sha256sum --quiet -c files.sha256)
python3 -IB team1/full/pair02/src/drive.py --replay | cmp - "$e/udf-full.json"
python3 -IB team4/audit48.py "$PWD" --complete | cmp - "$e/matrix-48.json"
python3 -IB "$a/recover/replay.py" "$PWD" --group backend | cmp - "$e/backend.json"
python3 -IB "$a/recover/replay.py" "$PWD" --group combined | cmp - "$e/combined.json"
python3 -IB team6/legacy/check2.py legacy01 --primary "$e/combined.json" | cmp - "$e/replay72.json"
```

时间与失败按最小判据解释。索引记录 506 个启动身份、81 个镜像路径。503 个启动器状态为真，2 个为假，1 个没有结束回执。这些数字包含试验、对照、负例和重试，不能当作验收通过率。311 个有宿主单调时钟的区间未发现重叠。其余记录只按已有时钟字段复核。464 个串口有 ACPI genetlink 提示。最终 UDF 同靴的零告警范围不得延伸到它们。更多现场信息见 [接管记录](../../../docs/proj63/stage3/takeover.md)。
