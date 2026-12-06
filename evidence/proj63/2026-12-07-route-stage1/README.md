# 路线 C 阶段一：普通 mutex、内核 PI 与 LockCoop

LockCoop 主体已在同一 BPF 对象内接收普通 mutex 的真实等待与 PI 事件，并将经过验证的等待交给现有调度路径。18 个功能冷启动全部通过。6 个带迹启动在普通 EXT 持锁者身上记录了 **820 次同锁 tick 加片，每次 500,000 ns**。在内核 PI 开启、FIFO 等待者确已把持锁者提升到 RT 的 24 个带迹区间，目标持锁者的额外加片为 **0**。

| 配置 | 启动数 | 带迹的 FIFO 等待 | 直接 RT 捐赠及撤销 | 普通 EXT 正例中的同锁实际加片 |
|---|---:|---:|---:|---:|
| 主矩阵 native | 6 | 16 | 0 | 27 |
| 主矩阵三个 PI 开关均开 | 6 | 16 | 16 | 519 |
| 单变量 native | 3 | 8 | 0 | 13 |
| 单变量仅普通 mutex PI 开 | 3 | 8 | 8 | 261 |

每张镜像分别启动了运行时开关关闭、`--mutex-pi` 和 `--mutex-pi-trace` 三种模式。主矩阵每格两次，单变量每格一次。`single-variable/freeze.json` 的 `purpose` 沿用了旧模板，实际的 `repetitions=1`、六项计划与六份原始串口一致。独立的额外一次 CLI 验证用 `--mutex-pi` 省略同步 profile，成功启用 LockCoop、执行两个夹具并正常停机。该启动放在 `implicit-profile/`。所有启动均使用 Linux 6.18、x86_64 QEMU TCG、4 vCPU、1536 MiB；两套矩阵共用同一 ELF、夹具与 initramfs。

## 两类证据

严格单变量镜像 `06-mutex-only-trace` 的最后一轮，L=166，H=167，公共 mutex 地址为 `0xffffffff8201fda0`。H 对此后端的等待在 2460655827 ns 开始，2460661607 ns 的 `sched_pi_setprio` 给出真实 donor=167。夹具同时确认 L 从 EXT/120 转入 RT/19。L 在 2461842127 ns 进入同锁解锁；2461852907 ns 的事件记录 donor=NULL，L 随后恢复 EXT/120。H 在 2462014877 ns 结束等待，2462029267 ns 从公共调用返回时已是实际 owner。撤销与先前这条边的关联来自同一对象、目标 TID、出生时间和未清理的记录。NULL 本身没有提供 H 的身份。

单变量 native 正例中，L=172 持有 `0xffffffff81c366e0`。六个普通 EXT 等待者 166–171 均已在这把锁上发出 WAIT，仍未获得锁。tick 在 2443486569 ns 读取的 slice 从 18,173,979 变为 18,673,979 ns。全部 24 个带迹普通正例各自至少出现一次此类写回。H/L 归属来自同一锁上的未完成请求区间；持锁者、各 waiter 的公共申请/获取时间和 CPU 均由独立内核夹具记录。

源码对 running、enqueue、dispatch、tick 的既有额外授予位置加入检查。真实记录里，所有 820 次普通正例动作都发生在 tick。PI 捐赠期间 `skip_match=0`、`skip_class=0`；该区间没有可归因到 L 的额外授予候选。它证明在这批实际调度中没有叠加，尚无真实候选被这两个 RT 分支拦下的现场例子。另有 **4** 个陈旧 owner 候选被实际拒绝。三个原生带迹启动另拒绝了 104 个 optimistic-spin 标志输入及 1 个不同后端地址的嵌套输入。程序 ID 与 map ID 从加载后的内核读取，prio 消费程序和四个 SCX 回调均引用同一组等待与捐赠表。

两种后端暴露给策略的等待窗口不同。native 的 `MUTEX|SPIN` 事件会被过滤，到进入可睡眠等待才登记；rtmutex 后端可以更早发出 RT 等待事件。因此表中的加片次数适合验证动作存在、身份和时机，不能作为吞吐、能耗、延迟改善或选择默认配置的依据。普通正例的同核竞争者也未在每轮都获得实际 CPU 服务。

## 实现与范围

- 公开 `mutex_lock()` 入口确定对象。真实 contention 的地址、标志与 owner 匹配后，等候进入 LockCoop 原有 `add_waiter` 流程；关闭运行时选项保留原探针选择。BPF 的有限 LRU 表按任务 TID 存放并核对出生时间。三个实编 vmlinux 的 `pahole` 结果保存在 `layout-*.txt`。
- RT 事件登记的 donor 必须与 live `pi_blocked_on->task` 一致，其 `->lock` 须是该 mutex 的真实后端，且 owner 仍匹配。检查实际候选时还读取实时 `pi_top_task`、有效优先级和当前锁所有者，以免把旧记录或别的锁当作直接捐赠。普通的真实写回、旧 owner 拒绝、已获 RT 拒绝分别记录。启用时也对原 futex 紧急分发槽复核其申请键；这个原有槽本批未验证普通 mutex 的正动作。
- 功能验收覆盖阻塞首次观察到的 owner 及本轮直接边。原 owner 释放后撤销其依赖；未枚举整个等待树，不能据此重建多等待者全部后继 owner 关系、等有效优先级的静默 donor 更替或多锁链。返回/解锁均按当前锁处理。给定夹具的状态回收、错对象/标志过滤和读到的任务身份可核查；复杂取消、生产规模、跨架构、RT 全内核与运行中热替换不在这次测试内。
- `--mutex-pi` 开启事件消费和候选守卫；`--mutex-pi-trace` 增加带地址的诊断输出。跟踪关闭的启用模式仍登记并计数了捐赠和撤销。单独给新开关时选用 futex 同步 profile；显式请求 `full` 仍会要求传统 rwsem 慢路径，先前已记录 PI 镜像缺少这些符号。此次没有改动内核锁补丁或公开 mutex API。

## 从仓库根复验

```sh
e=evidence/proj63/2026-12-07-route-stage1
t=tests/proj63/route-stage1
(cd "$e" && sha256sum -c SHA256SUMS)
w=$(mktemp -d)
python3 "$t/audit.py" "$e/matrix" "$w/matrix"
python3 "$t/audit.py" "$e/single-variable" "$w/single"
python3 "$t/check-negative.py" "$e/matrix"
diff -r "$e/analysis" "$w/matrix"
diff -r "$e/single-analysis" "$w/single"
```

`fifo.csv` 保留每条真实边，`slices.csv` 保留每个增量和当时未获取的同锁等待者，`ordinary.csv` 包含独立控制器采到的实际睡眠人数。单个 waiter 的 `first_sleep=0` 表示控制器未在该区间采到它睡眠；其请求/获取与真实 WAIT 单列。`artifacts.json` 固定三张镜像、工具、嵌入 BPF 对象与 initramfs；`single-config.diff` 显示唯一变化的普通 mutex 宏。严格 parser 会拒绝截断行、错误供体、错误后端/作用域、遗漏正动作、重复计划和重复串口。可复算旧的只读 shadow、第一次未解析兼容 kfunc 的编译失败、以及先导 stdout/stderr 混行；正式 PID1 将两股输出分别收集。

```sh
q=/home/zhoujingyi/proj63-vm-stage1
tar -xzf "$e/images.tar.gz" -C "$w"
tar -xzf "$e/tool-and-initramfs.tar.gz" -C "$w"
python3 "$t/boot.py" --qemu-tools tests/proj63/mutex-vm --qemu-lab "$q" \
  --kernel "$w/mutex-only/arch/x86/boot/bzImage" --initrd "$w/initramfs.cpio" \
  --mode trace --out "$w/reboot"
```

重编工具可执行 `bash "$t/build-tool.sh" "$PWD" "$HOME/wsl-sched-ext-6.18.58.1/source/tools/sched_ext" "$w/rebuilt"`。所需 WSL 树保留原构建的 vmlinux.h、bpftool、libbpf.a 和头文件。实编用 GCC 11.4、Clang 14 及原 WSL 工具树，`wsl-abi.diff` 列出三个 Linux 6.18 kfunc 的名称适配。重建夹具与镜像的准备步骤在同仓库 `tests/proj63/route-mutex-action/`。独立结果集中于这次普通 mutex 功能验收；生产性能仍需用相应目标机和实际负载测量。
