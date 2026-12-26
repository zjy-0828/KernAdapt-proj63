> 版本说明　下文保留 12 月 12 日的首版复现步骤。12 月 13 日已用固定编译器从原包重建 Mixed 11，宿主与容器各启动一次。请优先使用[当前复现手册](../环境配置与复现.md)和[新增证据](../../evidence/log/mixed/docker-11/)。历史上下文及首版 Docker 命令仅供对照。

# Mixed 11：复核记录与独立复建

Mixed 11 表示普通 mutex 和 rwsem 的 PI 宏同时开启。2026-12-12 实测使用 Linux 6.18、x86-64、QEMU 6.2.0 TCG、2 vCPU 和 384 MiB 内存。一个新编译内核、一个新打包的 initramfs、一次冷启动；不是三个内核或三次启动。原始记录经独立复核，应用性能没有在该轮测量。

## 1. 离线回放（无需虚拟机）

在仓库根目录运行 `make replay-proj63-mixed11`，需 Bash、Python 3、GNU Make 和 coreutils。入口先核清单中的七件原始文件和两件复核记录，再由既有 [measurement.py](../../tests/proj63/mixed-vm/measurement.py) 从配置、运行参数、单次元数据和串口重建三张 CSV；逐字节对照归档。随后 [test_measurement.py](../../tests/proj63/mixed-vm/test_measurement.py) 修改临时副本，验证分析器能拒绝八种 arm 11 损坏。独立复核结果：3 张 CSV 全部相同，8/8 负例被拒绝。这不是八次实际内核失败。临时目录由命令打印；原始文件不改。

| 用例 | 检查内容 | 本轮 |
|---|---|---|
| `mutex_rwsem` | 跨两类锁的等待、优先级传递与交接 | 通过 |
| `rwsem_mutex` | 反方向嵌套的传递与交接 | 通过 |
| `cancel` | 高优先级等待者取消后的捐赠撤销与剩余链恢复 | 通过 |

[全部原始文件与校验和](../../evidence/proj63/2026-12-12-mixed11/) · [最终三行结果](../../evidence/proj63/2026-12-12-mixed11/summary.csv)。`01-11.json` 记录启动命令和退出状态；`run.json` 中的 `/lab/…` 是测量环境内的路径，不是评审机上的默认安装目录。若只想核验下载内容：进入证据目录运行 `sha256sum -c SHA256SUMS`。

## 2. 从原始材料生成 arm 11（首版 Docker 配置）

**已验证的是原 Linux 环境中的干净构建、产物校验和随后的一次冷启动。** 参赛版在根目录运行 `make docker-build`，使用[固定工具链配方](../../envr/docker/Dockerfile)。[早期 rwsem 配方](../../envr/docker/rwsem-replay.Dockerfile)只用于对应历史回放。以下为专用 [Dockerfile](../../envr/docker/mixed11/Dockerfile) 和 [单组构建脚本](../../envr/docker/mixed11/entry.sh)；编写本说明时没有可用 Docker 引擎，未声称容器已构建、启动或复现。镜像构建时需要 Ubuntu 包源；实际源码准备和编译命令禁用网络。不要用旧的四组批构建脚本代替本入口。

准备 Linux x86-64 Docker/BuildKit、Bash、可写的本地 Linux 文件系统，以及**自己有权取得**的两个外部原件。将 `LINUX`、`BUSYBOX` 设为以下文件的绝对路径；须为普通文件而非目录。仓库及镜像不附带这些原件，不会代为下载。以下示例在 Bash 中运行。

| 外部原件 | 字节数 | SHA-256 |
|---|---:|---|
| Linux 6.18 源码归档 `linux-6.18.tar.xz` | 154309096 | `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b` |
| x86-64 静态 BusyBox | 2193272 | `b3c1009e1b5c927e537487c80639cdf404f69e3eb49371d9be5d841672be3ff9` |

```bash
# 从仓库根目录启动；LINUX、BUSYBOX 是已设置的绝对路径。
: "${LINUX:?set LINUX to the downloaded archive}" "${BUSYBOX:?set BUSYBOX to the matching static binary}"
test -f "$LINUX" && test -f "$BUSYBOX"
docker build --platform linux/amd64 -t kernadapt-mixed11:local -f envr/docker/mixed11/Dockerfile .
docker run --rm --network none kernadapt-mixed11:local check-tools

work=$(mktemp -d "$PWD/mixed11-work.XXXXXXXX")
mkdir "$work/source" "$work/job"
run=(docker run --rm --network none --platform linux/amd64 --read-only --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,mode=1777)
"${run[@]}" --mount "type=bind,src=$LINUX,dst=/inputs/linux-6.18.tar.xz,readonly" \
  --mount "type=bind,src=$work/source,dst=/mixed-source" kernadapt-mixed11:local prepare
"${run[@]}" --mount "type=bind,src=$work/source,dst=/mixed-source,readonly" \
  --mount "type=bind,src=$BUSYBOX,dst=/b3in/busybox,readonly" \
  --mount "type=bind,src=$work/job,dst=/job" kernadapt-mixed11:local build
```

`prepare` 先验证归档，再依次应用仓库的 [mutex 补丁](../../kernel/patches/proj63/ordinary-mutex-pi.patch)、[rwsem 补丁](../../kernel/patches/proj63/ordinary-rwsem-pi.patch)，追加受控配置与 Makefile 条目，装入[夹具源码](../../tests/proj63/mixed-vm/fixture.c)。`build` 要求只读源码和全新输出目录，使用 `KCONFIG_ALLCONFIG=… allnoconfig`，再单独执行 `-j6 bzImage`。调用名保留 `CC=/usr/bin/gcc` 并检查其 GCC 11 终端字节；单有同版本横幅不够。需可执行外部 `mktemp`（RELR 检查）、`sha1sum`、`ls` 和 `/usr/bin/echo`（不仅是 shell 内建）。保留[已测构建脚本](../../tests/proj63/mixed-vm/build.sh)作为来源，不直接执行其四组循环。

| 生成物（本地实测参照） | 字节数 | SHA-256 |
|---|---:|---|
| `.config` | 44919 | `8344c9fd44514a328aff8c9718afd465abf85aebdd71b1a435166670163734ec` |
| `arch/x86/boot/bzImage` | 2548736 | `4121aa0cc1eb9b750536b0055bbc6408bad2960c4db3b71087d56a4f2323d96f` |
| `usr/gen_init_cpio` | 30608 | `c0de73caaa9662c696f338614cdcd1387022bc528019fe39bc8446604583ad6f` |
| `initramfs.cpio` | 2194944 | `7f396454bb7a6ec25efd0be02ad425b51e7f127d64f82c0298af51e790a665c6` |

只有生成新 `bzImage` 和新 `initramfs.cpio`，并通过逐项校验，才算重现这组产物；只链接出 `vmlinux` 不够。源码、输出和临时空间互不复用。Ubuntu 基础标签和 apt 仓库不是不可变快照；已有本地实测指纹可阻止误报，但不能替代版本锁定。若包或产物指纹不符，记录实际包版本和 SHA，不删除证据，也不要跳过校验后称为成功。镜像如有实际验证，应另外记录镜像 digest、包清单、原件、完整构建结果及目标平台。

## 3. 边界

本次验证不含正式赛区的目标架构确认、当前版本原生锁性能对照或同一配置在线 LockCoop。原生非 RT 硬中断自旋锁不能由显式线程态读写锁测试代替。根 README 的 256 KiB P99 数字来自独立历史 V4-U 暖文件读取对照，不是上述镜像运行的结果。正式平台、设计文档与源文件来源标注、提交与本届视频分别验收。
