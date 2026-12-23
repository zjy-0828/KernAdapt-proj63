# P0 五片内核：队友复现实验

仅在隔离的 Linux x86-64 测试机使用普通账号。**不是提交包或可安装内核**。不要在宿主上直接运行两份 init 程序。这里没有 Linux 压缩包、私仓原文前两片、二进制镜像、历史串口或账户信息。

## 1. 备齐输入

- 用已有权限，从竞赛私仓 KernAdapt-proj63 取得含提交 `2b35893a962987959c99762af96886c0fe455393` 的完整本地 Git 克隆。不要用网页导出的 ZIP 或浮动分支。脚本只读本地 Git，不切分支。没有权限或对象不全就停，请仓库管理员确认。
- 自行从 [kernel.org](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz) 取原版 Linux 6.18；按[官方校验表](https://cdn.kernel.org/pub/linux/kernel/v6.x/sha256sums.asc)核对 SHA-256：`9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。不要用 GitHub 的同名源码包。
- Bash、Git、**Python ≥3.11**（用 hashlib.file_digest；Ubuntu 22.04 自带 3.10 不够）、GNU tar/patch/coreutils、xz、gzip。构建建议匹配 Debian 13 x86-64：GCC 14.2.0-19、binutils 2.44、make 4.4.1、bison 3.8.2、flex 2.6.4、m4、bc、pahole 1.30、libelf/OpenSSL 开发头、静态 glibc。客体测试用系统安装的 Debian qemu-system-x86/common/data 1:10.0.13+ds-0+deb13u1、seabios 1.16.3-2。**相同主版本不保证通过**：配置、gen_init_cpio、QEMU、BIOS、每个 initrd 都有严格校验，环境不同请报告差异，不要改摘要。
- 假定本目录和 `KernAdapt-proj63/`、`linux-6.18.tar.xz` 并列，工作路径不带空格，完整构建建议留 ≥6 GiB。先向交接人独立核对 SHA256SUMS 文件本身的摘要。以下在本目录逐段执行，失败即停。

## 2. 校验与冷构建

```bash
set -euo pipefail
sha256sum --check --strict SHA256SUMS
repo=../KernAdapt-proj63
tarball=../linux-6.18.tar.xz
python3 -IB rebuild.py check "$repo" "$tarball"
# 以下另建完整源码树及空 obj/，约需数 GiB，不覆盖已有目录
python3 -IB rebuild.py build "$repo" "$tarball" ../p0-new
cat ../p0-new/artifacts.json
sha256sum ../p0-new/obj/arch/x86/boot/bzImage
```

`check` 仅抽 17 个原文件，在临时目录依次贴片，校验 28 个输出；不算编译。五片顺序及原字节摘要见 `patches.sha256`（输入索引，不是本目录清单）。前两片由脚本分别运行 `git -C "$repo" show 2b35893a962987959c99762af96886c0fe455393:patches/proj63/ordinary-mutex-pi.patch` 和同路径的 `ordinary-mutex-typed-slowpath.patch`，只在内存中处理。后三片属于本轮候选：

1. linux-6.18-v5-clean.patch：同提交 kernel/locking/rwlock/linux-6.18-v5.patch 去掉 3 个 .orig 备份区段，保留 15 项。
2. 0004：旧夹具默认关闭、修正控制流排版。本测试配置显式开启。
3. 0005：补回 tests/proj63/{rwsem,rwlock}-vm/fixture.c 两个同提交源文件，不改锁算法。

不叠加早期 SERIES、普通 rwsem 或 Mixed11。GNU patch 禁用 fuzz；第 3 片偏移一行可由终态校验确认。`build` 以随附最终 both.config 为种子，不是历史配置派生流程；olddefconfig 后及链接后均需字节一致。核对本轮镜像 SHA 与 artifacts.json，输出摘要是本机新值，不要求镜像与云端同哈希。编译输出见本地 build.log。

## 3. 仅明确需要运行客体时

```bash
read -r -p '输入刚复核的本机 bzImage SHA-256：' image
python3 -IB guest.py live ../p0-new ../p0-guests "$image"
# 之后可做离线复读，不开新客体；保留本机构建树和本机输出
python3 -IB guest.py replay ../p0-new ../p0-guests "$image"
```

按 2/4/6 核各一靴，QEMU TCG、512 MiB、无盘无网无共享，超时 60/60/90 秒，各另留 5 秒强停。逐靴核对退出状态、命令行、CPU、健康、逐事件和关机；任一失败不再继续，不为通过而补样。输出可能含机器信息和运行标识，只在本机保留；交接时仅传配置与镜像摘要、各项结果和经脱敏的首错。

**已有证据限同云端**：另一次洁净构建后的 2 核 rwsem 6/6（两级撤销恢复），4 核显式线程锁 3/3（原生路径仅检查无争用契约），6 核双读者 C 2/2（第三匿名读者不获捐、仍挡写；触发前后 CPU0、锁调试开启、SCX 关闭）。未证明透明原生 rwlock_t PI、运行型读者取消或性能提升。16 KiB 第二轮健康门未过，不计时、不与本 C 用例混用。本批不包含第二台宿主机的冷构建与启动。

本目录是**新的精简复验入口**，事件审计取自原工具，补验两处内核命令行；2/4 核须全局只有一个成功结束标记，全部夹具事件必须在 CPU 激活后、结束标记前。已在原包稀疏树验证五片及终态，用现存三份原始输出逐项核验新解析器并拒绝 28 个内存变例（含 2/4 核各 4 个结束标记及顺序反例）；未在本包现场提取私仓对象、全编或开机。SHA 清单只核对输入身份。原始启动与运行记录另行保存。
