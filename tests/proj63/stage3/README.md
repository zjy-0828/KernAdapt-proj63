# 双槽读者和 UDF 的测试入口

[功能与判据](../../../docs/proj63/stage3/acceptance.md) · [源码准备与回退](../../../kernel/patches/stage3/README.md) · [Q 构建](../../../kernel/patches/stage3/Q.md)

## 仅核对输入

在仓库根目录执行以下命令，对照 [32 个分片](../../../kernel/patches/stage3/series) 与[合并差分](review/review.patch)的[原始清单](review/review.json)。两种方式从同一份原版源码开始，不能叠加。省略 `--output` 时不解包，也不启动客体。

```bash
python3 -IB kernel/patches/stage3/prepare.py --input series
python3 -IB kernel/patches/stage3/prepare.py --input review
```

[读者状态模型](model/)用于检查读者登记，[挂载入口](udf/udfguest.py)负责 UDF 客体，[区间检查器](soak/intervals.py)复核稳定性测试时钟。原始测量目录名和哈希保留在收据中。

## 四夹具联合内核

重建所需输入包括 Linux 6.18 官方源包、QEMU、SeaBIOS 和 BusyBox。默认源包为 `$HOME/proj63-runtime/cache/linux-6.18.tar.xz`，SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。启动器从 `$HOME/proj63-runtime/qemu` 取 QEMU 和固件。对照 [联合回执](../../../evidence/proj63/2026-12-20-stage3/joint-check.json) 与原始身份文件分别核验。BusyBox 必须可静态运行，使用原始 list 和内核对象目录的 usr/gen_init_cpio 构建 initramfs。不同构建时间可能影响镜像摘要，要保留本次输入与实际产物。完整依赖和上一阶段工具链见仓内 [环境配置](../../../docs/环境配置与复现.md)。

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


`guest.py` 使用逻辑 CPU 0、2、4、6、8、10、12。启动前检查可用 CPU 掩码和 `/dev/kvm`。核对启动版本、有效配置、内核身份、双向撤销及清理、QMP、绑核和退出状态。独立重建的产物使用自己的清单，与留存的实测记录分开。
