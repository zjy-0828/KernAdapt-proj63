# 协同客体的构建输入与软件来源

[构建与实验环境](environment.md) · [三方来源总表](../../第三方来源与许可证.md) · [可复现实验](../../../tests/proj63/kernadapt-cooperation/README.md)

此页覆盖新协同实验实际归档的三种内核与两版 initramfs。QEMU、SeaBIOS、编译器等宿主工具只记录路径、版本或指纹，未随这批客体归档。历史实验和原作的其他分发材料另查[版本归属](../../../ATTRIBUTION-PROJ63.md)。

## 内核与加载器

- 从 [Linux 6.18 原包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)生成测试树，SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。[准备程序](../../../tests/proj63/kernadapt-cooperation/prepare.sh)依次使用 [P0 五片](../../../kernel/patches/p0-1215/)与 [F 系列](../../../kernel/patches/latency16/)，核对锁层文件。[内核构建](../../../tests/proj63/kernadapt-cooperation/kernel.sh)加入 [GPL-2.0-only 测试夹具](../../../tests/proj63/kernadapt-cooperation/)、原有回归与读钟探针。源包包含内核的 `COPYING`、`LICENSES` 和各组件声明。
- [三种配置](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/qualification/)分别对应诊断、测量与锁宏关闭。两版运行共用相同的三个 `bzImage` 与 BTF 头，保存在[首轮输入](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/inputs/)。首轮 LockCoop 源码固定在 `917a710da1d135f7fcc67e3e5917a01e77f54acf`，修订源码可对照 `d75a6db`，见[加载器及源码指纹](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/qualification/loader.sha256)。
- [加载器与 BPF](../../../src/lockcoop/src/sched_ext/)沿用原作 GPL-2.0 文件头。所链接的静态 libbpf 由同一 Linux 6.18 的 `tools/lib/bpf` 生成，相关源文件带 `LGPL-2.1 OR BSD-2-Clause`。具体编译、内嵌和打包步骤见 [loader.sh](../../../tests/proj63/kernadapt-cooperation/loader.sh) 和 [pack.sh](../../../tests/proj63/kernadapt-cooperation/pack.sh)。两版文件系统中只有 `/bin/scx_lockcoop` 的内容不同。[PID 1 源码](../../../tests/proj63/kernadapt-cooperation/init)与文件系统中的 `/init` 字节相同。

## 用户空间运行文件

对实际解包得到的五个文件按字节与构建机的 Ubuntu 22.04 amd64 文件比较，再查 `dpkg-query` 的二进制包、源包与版本，核对 dpkg 安装清单及各包的 `copyright` 文件。下表链接 Ubuntu 源码包描述文件。完整 SHA-256、原始与客体路径和对应源码下载地址见 [ubuntu.json](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/ubuntu.json)。

|客体文件|二进制包及版本|源码和声明范围|
|---|---|---|
|`/bin/busybox`|busybox-static `1:1.30.1-7ubuntu3.1`|[busybox](https://archive.ubuntu.com/ubuntu/pool/main/b/busybox/busybox_1.30.1-7ubuntu3.1.dsc)，包声明 GPL 第 2 版|
|`libc.so.6`、`ld-linux-x86-64.so.2`|libc6 `2.35-0ubuntu3.19`|[glibc](https://archive.ubuntu.com/ubuntu/pool/main/g/glibc/glibc_2.35-0ubuntu3.19.dsc)，主体为 LGPL，另有分文件声明|
|`libelf.so.1`|libelf1 `0.186-1ubuntu0.2`|[elfutils](https://archive.ubuntu.com/ubuntu/pool/main/e/elfutils/elfutils_0.186-1ubuntu0.2.dsc)，libelf 部分列有 LGPL-3.0-or-later 或 GPL-2.0-or-later|
|`libz.so.1`|zlib1g `1:1.2.11.dfsg-2ubuntu9.2`|[zlib](https://archive.ubuntu.com/ubuntu/pool/main/z/zlib/zlib_1.2.11.dfsg-2ubuntu9.2.dsc)，见 Zlib 及逐项声明|

[原始说明包](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/ubuntu-notices.tar.xz)含四份 `.dsc` 原文、四份发行版版权文件及 GNU GPL 与 LGPL 第 3 版全文。另见 [GPL 第 2 版](../../licenses/GPL-2.0.txt)与 [LGPL 第 2.1 版](../../licenses/LGPL-2.1.txt)。源包版本取自包数据库，部分版权页的导言保留较早的版本号。

## 复核方法

`offline.sh quick` 在不联网的条件下比对两个文件系统、包内容指纹与源包清单。[核验程序](../../../tests/proj63/kernadapt-cooperation/binding.py)只解析文件，不启动其中的程序。需要留存对应源码时，可在 Linux 上另行执行以下联网命令。每个文件均以新建方式写到临时目录，只取清单列出的 Ubuntu 归档文件。

~~~bash
sources=$(mktemp -d)
echo "$sources"
python3 -B - "$sources" <<'PY'
import hashlib, json, pathlib, sys, urllib.request
dest = pathlib.Path(sys.argv[1])
info = pathlib.Path("evidence/proj63/2026-12-18-kernadapt-cooperation/inputs/ubuntu.json")
for package in json.loads(info.read_bytes()).values():
    for entry in package["source_files"]:
        url = entry["url"]
        if not url.startswith("https://archive.ubuntu.com/ubuntu/pool/main/"):
            raise SystemExit("unexpected archive")
        name = url.rsplit("/", 1)[-1]
        with urllib.request.urlopen(url, timeout=180) as stream:
            data = stream.read()
        if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise SystemExit("checksum mismatch " + name)
        with (dest / name).open("xb") as out:
            out.write(data)
        print(name, len(data))
PY
~~~

本次留存时，四份描述文件共列出九个源包相关文件，逐件核对长度和 SHA-256。核对范围不含开发者公钥签名验证或全部依赖的可重复编译。仓库内保存描述文件与可复核入口，大体积原包单独保存。对外再分发前，仍需结合实际包内容和渠道复核对应源码、署名与许可。
