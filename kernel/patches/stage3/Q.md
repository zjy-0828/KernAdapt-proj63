# 写者预约 Q 的构建和回退

Q 使用 Linux 6.18、[R 的合并差分](../../../tests/proj63/stage3/review/review.patch)和 [first4.patch](first4.patch)。原 32 个分片和首次预约 P 不与这条路线叠加。配置和证据见[功能与工程复核](../../../docs/proj63/stage3/final.md#功能与工程复核)。

## 核对并准备源码

在完整 Git 工作树根目录执行。第一条命令只查输入。准备源码需要 `~/proj63-runtime/cache/linux-6.18.tar.xz`，原包摘要及两条路线的区别见[R 的构建说明](README.md)。

```bash
set -euo pipefail
python3 -IB kernel/patches/stage3/prepare.py --input review
work=$(mktemp -d)
python3 -IB kernel/patches/stage3/prepare.py --input review --output "$work/q"
bash kernel/patches/stage3/first4.sh "$work/q/linux"
```

## 可选的无探针挂载诊断

原环境为 WSL2 和 KVM，实际结果来自一台宿主。重建还需要[编译与启动依赖](../../../tests/proj63/stage3/README.md)和原始 UDF 只读介质。仓库不附该介质。将 `UDF_IMAGE` 指向摘要为 `537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c` 的文件。下列流程会重新准备源码，编译并启动客体。

```bash
set -euo pipefail
test -f "$UDF_IMAGE"
export T=$PWD/tests/proj63/stage3
export S=$(mktemp -d "$HOME/q-rebuild-XXXXXXXX")
mkdir -p "$HOME/.cache/kernadapt-proj63"
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -n 9 || exit 75
ln -s "$PWD" "$S/repo"
mkdir -p "$S/results"
cp "$UDF_IMAGE" "$S/results/stage3.udf"
bash kernel/patches/stage3/qplain.sh plain > "$S/build.log" 2>&1
(cd "$S/plain" && sha256sum -c files.sha256)
```

## 回退

调试镜像的联合构建见 [joint01.sh](../../../tests/proj63/stage3-final/joint01.sh)。Q 使用更新后的 `functional.sha256`。回退时通过 [plain.sh](plain.sh) 和 R 的配置重新构建，或重启原 R 内核与配套模块，不能混用两个版本的对象。
