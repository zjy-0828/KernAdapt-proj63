# 第三阶段 · 本地复验入口

本目录保存隔离的试验助手与六组独立复核材料。新同学请先读 [现场快照](../../../docs/proj63/stage3/takeover.md) 和 [原始回执索引](../../../evidence/proj63/2026-12-20-stage3/SHA256SUMS)。这里保存的是调用脚本和既有结果的判据。上次试验的工作目录、串口和二进制原件仍保留在 Zhou 的 WSL 内。不要在有人使用的试验目录执行重建。

## 先核对原件

WSL 路径为 `~/ka-stage3-1220`，下称 S，仓库位于 S/repo，运行器位于 S/team1 至 S/team6。下面的命令只读取已有数据，适合核实当前状态。依赖 Python 3.10、GNU coreutils、binutils 和 Git。

```bash
set -eo pipefail
S=$HOME/ka-stage3-1220
cd "$S"
(cd repo/evidence/proj63/2026-12-20-stage3 && sha256sum -c SHA256SUMS)
python3 -IB team1/replay42.py | cmp - team1/replay42.json
python3 -IB team2/readers_check.py "$S" "$S/repo"
python3 -IB team3/cancel_check.py "$S" --progress
python3 -IB team4/audit.py "$S"
KA_PRESS_PREFIX=press03 bash team5/pressure.sh check
python3 -IB team6/review_joint.py "$S"
python3 -IB team6/review_peers.py "$S"
cat logs/r02/status logs/back01/status
```

## 准备独立复验

本机由用户保留的输入包括 Linux 6.18 官方源包、QEMU、SeaBIOS 和 BusyBox。默认源包为 `$HOME/proj63-runtime/cache/linux-6.18.tar.xz`，SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。启动器从 `$HOME/proj63-runtime/qemu` 取 QEMU 和固件。对照 [联合回执](../../../evidence/proj63/2026-12-20-stage3/team6-joint.json) 与原始身份文件分别核验。BusyBox 必须可静态运行，使用原始 list 和内核对象目录的 usr/gen_init_cpio 构建 initramfs。不同构建时间可能影响镜像摘要，要保留本次输入与实际产物。完整依赖和上一阶段工具链见仓内 [环境配置](../../../docs/环境配置与复现.md)。

从锁定版本建立独立 Ubuntu 22.04 环境，仓库根为当前目录。仅在无人占用且确需重建时运行下列命令。所有输出指向新建目录，不写入旧目录。不依赖上阶段的 Linux 工作树。四夹具内核是功能验证核。

```bash
set -euo pipefail
S=$(mktemp -d "$HOME/ka3-independent-XXXXXXXX")
export KA_LAB=$S/candidate T=$PWD/tests/proj63/stage3
mkdir -p "$HOME/.cache/kernadapt-proj63"
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -n 9 || exit 75
KA_RUN=$S/prepare bash "$T/stage.sh" prepare > "$S/prepare.log" 2>&1
KA_RUN=$S/joint bash "$T/stage.sh" 11111 11 guard chain_check regress joint > "$S/joint.log" 2>&1
(cd "$S/joint" && sha256sum -c files.sha256)
cat > "$S/list" <<EOF
dir /bin 755 0 0
dir /dev 755 0 0
nod /dev/console 600 0 0 c 5 1
file /bin/busybox /usr/bin/busybox 755 0 0
slink /bin/sh busybox 777 0 0
file /init $T/init 755 0 0
EOF
"$S/joint/obj/usr/gen_init_cpio" "$S/list" > "$S/busy.cpio"
python3 -B "$T/guest.py" "$S/joint/bzImage" "$S/busy.cpio" "$S/short" 6 \
  'p63.guard=1 p63.chaincheck=1 p63.check=1 ka_joint=0' \
  'P63GUARD PASS' 'P63CHAIN PASS' 'P63CHECK PASS' 'KA_JOINT END'
```

guest.py 固定使用逻辑 CPU 0、2、4、6、8、10、12。检查可用掩码和 /dev/kvm，不满足时停止。核对串口中的启动版本、有效配置、内核身份、双向撤销及清理、QMP 状态、绑核和真实退出。team6 的严格脚本仅对原批次的实物摘要有效。独立重建要另建清单，不能替换原 SHA 取巧通过。

## 后续批次的依赖

- [评审单片](team6/format/README.md) 仅供审阅，不能与 P0、F、三阶段增量叠加。测量走原系列，兼容和 RT 对照走 [独立序列](team3/backend/README.md)。
- [UDF](team1/replay42.md) 介质只读，正式功能差分默认关闭。附加模式的 ops.h 只在 ops-build.sh 生成的补充差分中进入内核；它没有改变 UDF 的原生产路径。
- [配置](team4/scope.md) 和 [压力](team5/README.md) 的实验助手按原始 S 目录结构寻址。要在独立环境使用，先建等价的目录结构并将每组助手放在 S/teamN，确保 S/repo 指向对应的独立检出。历史导出包、原始探针、CPU 拓扑及实际介质仍须按各组说明核验。
- 连续测试以专用客体一次启动的单调时间和每轮断言判定。运行 1,801 秒时，启动器超时需大于该值。独立采集宿主线程调度、频率视图及前后时钟。一次宿主复算或历史容器重建均不能填作两套独立环境验收。

所有资料是本地研制记录，包含 AI 辅助开发。宿主路径、地址、日志与素材需在发布前审查。

## 最终验收使用的入口

[本地验收](../../../docs/proj63/stage3/acceptance.md) 与 [分组回放命令](../../../evidence/proj63/2026-12-20-stage3/README.md) 给出全部补测及未通过项。组内早期交接和工具清单按当时的版本封存。遇到下列批次请按实际命令核对。

- UDF 使用 team1/full/build2.sh 配合 compose2.py 和 pair02。初版 build.sh 只用于解释 pair01 配置检查。复验使用新目录名，已有批次只允许 --replay。独立复读见 [双日志核验](team1/full/audit/README.md)。
- 新矩阵使用 team4/audit48.py，包含 28 组首批和另外 20 组。两个版本的分母不可累加。使用 recover/replay.py 的 --group combined 或 --group backend 离线读取两组串口，最终联合批另以 team6/legacy/check2.py 独立复核。
- 无探针评审稿的构建以 kernel/patches/stage3/plain.sh 为准。该稿与 32 片是两种互斥输入。五个格式重排的历史测试文件未编入 plain02。联合启动和长测均属原系列。
- 首次预约见 [验证计划](first/README.md)、[补丁](first/policy.patch) 和 [独立复读](team5/cold/verify.py)。独立脚本生成表格，原机有对应输出。不得向存档覆盖写入新数据。
