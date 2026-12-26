# Linux 6.18 双读者优先级继承

本目录的 linux-6.18-v5.patch 是针对原始 Linux 6.18 源码包的一份完整差分。构建时只应用一次。它包括 V5 的前置 rwsem 改动、写者路径、读者登记与进展控制、Kconfig、Makefile、夹具及历史源码树中遗留的三个 .orig 文本，编译器不读取这些 .orig 文件。postimage.json 记录本次从原包应用差分后，与历史 V5 逐文件比对的摘要。source-lock.json 是历史来源清单，其中 paths 指向原研发布局。tests/rwlock/provenance 保存审计器所钉住的历史输入，仅用于核验。

旧类型 proj63_thread_rwlock 保留原有初始化与操作接口。新类型 proj63_thread_rwlock_reader 供显式迁移的线程上下文使用。A 配置使用原生 rwlock_t。B、C 的后端都是 rw_semaphore，包含相同的读者进展控制。B 初始化 progress-only 路径，C 另启两个登记槽，写者依次向所选读者捐赠。槽满的第三读者仍持有后端的读锁，约束写者进入。

所有对同一对象的操作都须使用对应接口。迁移后的临界区须有界且可在原生对照下运行。该实现限定非 PREEMPT_RT，禁止在 IRQ/BH 上下文调用睡眠锁接口。验证点覆盖旧接口无争用读写、原生软 IRQ rwlock_t 和硬 IRQ raw_spinlock_t。原生硬 IRQ rwlock_t 和性能需要独立用例。旧接口争用的独立触发方式见下文。

## 复现

从仓库根目录运行以下命令。Ubuntu 22.04 的基准工具链使用 GCC 11.4、GNU make、binutils、flex、bison、pahole，以及 ELF 和 OpenSSL 开发头文件。验收使用 Python 3、QEMU x86_64、静态 BusyBox、六个虚拟 CPU 与 1536 MiB 内存。构建入口要求新输出目录，核对原包 SHA256、完整配置和 postimage。

~~~bash
JOBS=16 bash tests/rwlock/build.sh /cache/linux-6.18.tar.xz /tmp/reader-build
bash tests/rwlock/initrd.sh /tmp/reader-build/build-A/usr/gen_init_cpio /usr/bin/busybox /tmp/reader-initrd.cpio
python3 tests/rwlock/build_manifest.py /tmp/reader-build /tmp/reader-initrd.cpio > /tmp/reader-manifest.json
for round in 1 2; do
  for arm in A B C; do
    python3 tests/rwlock/run.py "$arm" "/tmp/reader-build/build-$arm" /tmp/reader-initrd.cpio "/tmp/reader-log/round-$round-$arm" || exit 1
  done
done
python3 tests/rwlock/replay.py /tmp/reader-log --manifest /tmp/reader-manifest.json
python3 tests/rwlock/replay.py evidence/log/rwlock
~~~

若使用解包版 QEMU，可设置 QEMU_ROOT 指向解包后的 usr 目录。HOST_CPUS 可指定宿主 taskset CPU 列表。各次启动产生独立 UUID、串口记录、内外两层验证和镜像摘要。先核对主仓库 evidence/log/SHA256SUMS，再执行离线回放。

### 已有接口的争用回归

重用上述三份内核和同一个静态 BusyBox，另打包只触发旧接口夹具的 initramfs。typed-action 检查旧类型的写者和等待者，rwsem-fifo 检查普通 rwsem 写者；每个触发器在专用客体中执行。新类型读者夹具中的旧接口检查仅覆盖无争用获取和释放。
~~~bash
bash tests/rwlock/initrd.sh /tmp/reader-build/build-A/usr/gen_init_cpio /usr/bin/busybox /tmp/legacy-initrd.cpio legacy
for fixture in typed-action rwsem-fifo; do
  for arm in A B C; do
    python3 tests/rwlock/run.py "$arm" "/tmp/reader-build/build-$arm" /tmp/legacy-initrd.cpio "/tmp/reader-log/legacy-$fixture-$arm" --legacy "$fixture" || exit 1
  done
done
~~~
仓库证据使用 kernel/locking/rwlock/validated-build.json 的固化摘要。回放争用回归可执行 python3 tests/rwlock/replay_legacy.py evidence/log/rwlock。对于自行构建的镜像，在启动前用 build_manifest.py 加上 --legacy-initrd /tmp/legacy-initrd.cpio 生成新清单，两种回放脚本均提供 --manifest 参数。请将该清单保存在受信任位置，须由实际镜像生成。
