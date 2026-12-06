# Linux 6.18 目标机复测

本目录验证高优先级写者等待两个普通读者时的优先级变化。三个内核分别带有 `-p63read-native`、`-p63read-off`、`-p63read-on` 后缀，方便选择和核验。原生内核仅加入启动测试。宏关和宏开内核使用同一补丁集，写者 PI 均开启，仅改变读者 PI 开关及用于识别启动项的后缀。

## 准备测试机和镜像

需要可启动自编内核的专用测试机，至少 CPU 0 到 3 在线，使用本机的工作内核配置和工具链。支持生成 x86_64 的 bzImage 和小端 arm64 的 Image。此脚本使用 Linux 6.18 源码归档并核验 SHA-256。非 PREEMPT_RT 调试配置包含 lockdep 及启动夹具，异常断言会令该次测试启动失败。保留一个可正常启动的内核作为恢复入口。在 Ubuntu 构建时需 make、gcc、binutils、flex、bison、bc、libelf-dev、libssl-dev、Python 3 和 xz-utils。选用发行版配置时，还需相应的证书、BTF 工具及模块签名环境。

先进入项目根目录，在有目标机配置的同架构 Linux 环境构建。示例假定源码归档位于 `$HOME/linux-6.18.tar.xz`。若使用交叉工具链，另设 `CROSS_COMPILE` 并传 `--arch aarch64`。

```bash
TRIAL=$(mktemp -d "$HOME/proj63-target.XXXXXX")
BUILD="$TRIAL/build"
CAPTURE="$TRIAL/captured"
mkdir "$CAPTURE"
python3 tests/proj63/auto-reader-target/target.py build \
  --archive "$HOME/linux-6.18.tar.xz" \
  --base-config "/boot/config-$(uname -r)" --jobs 8 --out "$BUILD"
```

也可用 `--base-config /proc/config.gz`。新目录保存冻结的源码输入、构建日志、镜像、三个内核的 .config，以及含配置散列、镜像散列、GNU Build ID 的 manifest.tsv。采用目标机现有的内核安装和引导流程，分别为三个镜像安装对应模块、准备 initramfs 和独立引导项。构建和采集脚本都由调用者选择运行，安装、重启及 Secure Boot 签名由测试机管理者控制。

## 每次启动后采集

三个启动项都添加 `proj63.auto_readers=1 proj63.reader_edges=1`。前者运行双读者主夹具，后者另外测静态选定实例上的非 owner、写降读、普通读，以及默认实例普通读。第一次进 native、再进 off、最后进 on。把同一份仓库、manifest.tsv 和可跨重启保存的 CAPTURE 路径放到目标机，每次按实际启动组执行。脚本拒绝覆盖已有目录。

```bash
ARM=native  # 随当前启动切换成 off 或 on
sudo sh tests/proj63/auto-reader-target/capture.sh "$BUILD/manifest.tsv" "$ARM" "$CAPTURE/$ARM"
```

三组齐全后运行以下命令。每组保留原始内核环形日志、启动 UUID、内核 notes、配置和在线 CPU 清单。校验器核对实际启动的内核、两个对照配置的差异、独立启动身份、读写线程及锁的因果顺序。日志来自 dmesg，分享前请查阅其中的环境信息。同一组需要重复采样时使用新目录，记录目标机型号、固件、CPU 配置、时间及负载。此流程验证机制，未测量生产性能。

```bash
python3 tests/proj63/auto-reader-target/target.py verify \
  --manifest "$BUILD/manifest.tsv" --runs "$CAPTURE" --edges
```

## 在本地 QEMU 演练目标机采集

x86_64 可直接用[本次验证过的四核基础配置](../../../evidence/proj63/2026-12-06-auto-reader-recheck/target/base.config)作为上面构建命令的 base-config。也可以用[四核最小配置构建脚本](../auto-reader-vm/build.sh)重新生成基础配置。演练还需静态 BusyBox（/usr/bin/busybox）及项目的本地 QEMU 或系统 qemu-system-x86_64。命令用三个新构建的目标内核依次冷启动，在每个客体中实际运行 capture.sh，再将捕获文件传回 WSL 运行同一个 verify。保留命令、串口和未加工的各组文件。对普通发行版镜像应使用真实硬件的引导和根文件系统。

```bash
python3 tests/proj63/auto-reader-target/rehearse.py \
  --build "$BUILD" --qemu-lab "$HOME/proj63-vm-stage1" --out "$TRIAL/qemu-run"
```
