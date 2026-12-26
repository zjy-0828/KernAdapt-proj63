# 首轮增强测试与复核

从参赛基线 `43814ba` 的 [RC1 工具](../stage4-scoped/) 组装首轮快照 `a5e093e`。原工具与原配置保留。这里存放 12 个新增文件及 [7 个既有脚本的差异](fixtures.patch)。外部组装得到 59 个测试文件，其中 57 个与首轮逐字节一致。`prepare.sh` 和 `latency-run.py` 通过外部树中的 `origin` 符号链接读取原仓库 Git 状态，准备脚本同时排除原仓库内的运行路径。

## 离线复核

在仓库根目录运行。需要 Linux、Bash、Git、GNU coreutils、patch 及 Python 3.10 或更高版本。使用支持符号链接的本地文件系统。目录必须新建在仓库之外。

```bash
set -euo pipefail
work=$(mktemp -d)
bash tests/proj63/stage4-enhanced/assemble.sh "$work/tree"
t="$work/tree/tests/proj63/stage4-scoped"
(
  cd "$t"
  python3 -B -m unittest discover -v
  python3 -B latency-test.py
  for mode in off group scale bridge storm reservation spin mixed cost handoff pressure exit-control short_cost spin_progress bypass; do
    python3 -B guest.py "$mode" > "$work/$mode.c"
  done
  python3 -B latency.py > "$work/latency.c"
)
```

组装时自动核对 [脚本输入 SHA256](inputs.sha256)、[组装结果 SHA256](fixtures.sha256) 和两段补丁清单。临时目录沿用 `stage4-scoped` 相对路径，实际使用 [0001–0007 增强序列](../../../kernel/patches/stage4-enhanced/README.md)。上述命令只运行离线测试并生成 C 代码，不启动虚拟机。复核结束后可弃用外部目录，原仓库无需回退。

## 按需构建

从这里开始的命令会实际准备内核、构建或启动虚拟机，不属于离线复核。请在独占测试窗口按需运行。沿用上面的 `work` 和 `t`，保持当前目录为原仓库根目录，避免使用含空格的构建路径。`prepare.sh` 读取 Git 提交和工作树状态，须使用包含本次整合内容的 Git 检出，并保持 `"$work/tree/origin"` 指向的原仓库可用。若只有源码压缩包，可执行上述离线复核。运行 `latency-run.py` 还需要提交号与回执相同、工作树干净。

需准备原版 Linux 6.18 源码包、x86-64 内核构建环境、GNU make、GCC、binutils、flex、bison、libelf、OpenSSL、bc、util-linux 等。构建和日志各用新的外部路径。独立选项为 `CONFIG_PROJ63_GROUP_PI` 和 `CONFIG_PROJ63_SPIN_PI`。`reference` 对应 Q 源码，`q` 对应带增强补丁但两项均关闭的源码。

```bash
export LINUX_TAR="$HOME/proj63-runtime/cache/linux-6.18.tar.xz"
export FROZEN_SHA=$(git rev-parse HEAD)
bash "$t/prepare.sh" "$work/joint" both debug mixed
bash "$t/build.sh" "$work/joint"
```

只需要无夹具的增强构建时，在新目录使用 `both release none`。`prepare.sh` 解包、应用补丁并生成配置，`build.sh` 核验输入和配置后生成 `bzImage`。不加载两项独立 Linux 修正。后续冷启动另需 KVM、指定 QEMU 目录和静态 BusyBox，详见[原工具环境约定](../../../docs/proj63/stage4-scoped.md)。

## 按需冷启动与压力筛查

保留外部组装得到的 `t`，不要重新指向原 RC1 目录。`boot.sh` 必须指定宿主 CPU 掩码。下例假设宿主允许使用 CPU 0–13，实际运行前按可用集合调整。`CPUS` 单独控制客体虚拟 CPU 数。联合测试模式 2 至少需要 10 个在线虚拟 CPU，不能沿用脚本默认的 6 个。每种模式单独冷启动，保留独立日志。

```bash
export CPU_MASK=0-13
for mode in 1 7 8 9 14 15 16 2 12 13; do
  CPUS=10 bash "$t/boot.sh" "$work/joint" "$work/joint-$mode" "$mode"
done
```

`bypass`、`spin_progress` 和 `short_cost` 都严格要求 6 个在线虚拟 CPU，不传模式号。下例以队首交接为例。启动脚本会调用对应解析器并保存 `verify.json`。

```bash
bash "$t/prepare.sh" "$work/bound" spin debug bypass
bash "$t/build.sh" "$work/bound"
CPUS=6 bash "$t/boot.sh" "$work/bound" "$work/bound-log"
```

压力筛查使用独立的 `window-run.sh`。它复用上面联合模式 1 的初始内存盘，同时启动四个客体并固定使用宿主逻辑 CPU 0–23，不读上面的 `CPU_MASK`。只有宿主允许且这些 CPU 空闲时才执行。

```bash
bash "$t/prepare.sh" "$work/pressure" group release pressure
bash "$t/build.sh" "$work/pressure"
bash "$t/window-run.sh" "$work/pressure" "$work/joint-1/ram.cpio" "$work/windows"
```

## 日志复核

| 要核对的行为 | 准备参数 | 复核入口 |
| --- | --- | --- |
| 两种写者取消顺序、撤销与最后一名读者退出 | `both debug mixed` | 复用 `coverage.c`、`race.c`、`reader_exit.c` 和 `graph.c`。联合场景模式为 1、7、8、9、14、15、16、2、12、13。 |
| 逐读者和写者服务 | `group release pressure` | `window-run.sh` 生成窗口日志，`python3 -B "$t/progress.py" "$windows" --details` 复算。完整筛查需要宿主逻辑 CPU 0–23。 |
| 队首第 17 次授予 | `spin debug bypass` 或 `spin release bypass` | `python3 -B "$t/bypass.py" "$serial"` 核对 128 轮完整交接序列。 |
| SPIN 进展及短临界区 | `spin release spin_progress` 或 `group release short_cost` | 分别向 `spin_progress.py`、`short_cost.py` 传入单次原始串口日志。 |

`windows` 指完整窗口日志目录，`serial` 指目标启动的 `serial.log`。`progress.py` 对单个参与者零服务返回 1，对缺失或不完整证据返回 2。共享宿主的压力结果仅用于筛查。离线解析器通过不能代替实际内核构建或运行验收。
