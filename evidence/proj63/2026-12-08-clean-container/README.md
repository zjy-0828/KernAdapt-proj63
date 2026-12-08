# 用户态构建和 rwsem 记录重放

从 checkout-revision 对应提交用 git archive 提取 Makefile、scripts、src、tests 与 route-stage3 的完整证据，再加入当前 Dockerfile 和 .dockerignore。无缓存 Buildah 1.23.1 / VFS、单 UID 的非特权用户命名空间，构建数据保存在独立实验目录，无需系统守护进程。本机无法完成 Docker Hub 镜像配置 blob 的 CDN TLS 握手，因此使用 ARG BASE_IMAGE 指定本地空白重建的 Jammy 工具链。Dockerfile 默认 python:3.11-bookworm 未在该网络上验证。

私有基础镜像采用从空 dpkg 状态与空 apt archives 缓存解析的 gcc、libc6-dev、make、python3、coreutils、bash、gzip、tar、grep、sed、findutils、diffutils 和依赖（89 包）。base-packages.txt 给出每包 URL、长度、SHA512。四个 InRelease 用 ubuntu-archive-keyring 验签，八个 main/universe 的 amd64 Packages 文件逐项校验签名元数据中的 SHA256 与长度。逐包匹配索引指定的散列与长度后，通过 dpkg-deb -x 解到新根目录，设置 /bin/sh、/usr/bin/cc、/tmp、基本 passwd/group，再通过 Buildah from scratch、add rootfs.tar 和 commit 形成基础镜像。基础与最终 OCI 标识见 image.json。在构建阶段没有挂载项目工作树或继承宿主 Python 环境。

对源码快照执行的命令为：

```sh
buildah bud --pull-never --no-cache --isolation chroot --network none \
  --build-arg BASE_IMAGE=localhost/kernadapt-ubuntu-toolchain:full \
  -t localhost/kernadapt-replay:1208 .
buildah from --pull=false --name kernadapt-check localhost/kernadapt-replay:1208
buildah run --isolation chroot --network none kernadapt-check -- \
  sh -ec 'cd /opt/kernadapt; sha256sum build/bin/owner_progress_bench build/bin/flowbench; python3 --version; cc --version | head -1; make --version | head -1; make replay-proj63-rwsem'
```

本机使用私有安装的 Buildah，显式指定其 signature-policy 与 storage 目录。第一轮 replay 遇到 tar 还原生产者 uid=1000 时超过命名空间映射的问题；容器内固定 TAR_OPTIONS=--no-same-owner 后，从空构建缓存整轮重跑。最终步骤成功解析 281 个 Python 源，编译 owner_progress_bench、flowbench，通过在线控制程序的 --help 冒烟，重放 9 个功能启动和 18 个时延启动；新建运行容器后的第二次重放也通过。重放比较已有串口、镜像及派生文件，不启动目标内核。完整 Linux、BPF、真实 sched_ext 挂载、目标架构和应用负载另行构建验证。
