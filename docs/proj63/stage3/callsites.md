# #07 真实 rwlock 调用点审计与 #12 迁移边界

**首选 UDF 每个超级块内的 `udf_sb_info.s_cred_lock`。** 两个取锁点允许当前任务阻塞，持锁段内没有再次取锁、I/O 或任务交接。可以把同一实例的声明、初始化、读写获取和释放同时切换到显式线程态类型，先作为独立、默认关闭的候选。该判断限于本节所列 Linux 6.18 非 RT 调用链。

| 看板 | 本次结论 | 仍缺的证据 |
|---|---|---|
| #07 | 具名对象初筛和 UDF 源码追踪已完成。原 F 与本轮诊断树的 [199 个位置](callsites.tsv) 均核对一致 | 人工复核未签。未扩大到余下所有未知表达式 |
| #12 / T3 | **部分达成。** 有可迁移对象和独立候选差分。原有线程态接口及原生自旋对照沿用其自身证据 | 此次源码审计未编译、未启动客体。缺本候选关开各 20 次冷启动及相应竞争、恢复、告警记录 |

2026-12-20，由 Codex 辅助完成源码检索、路径分析、待选差分和表格核对。本页保留审计当日状态，未附具名人工复核记录。Linux 源码片段沿用各文件的 SPDX 声明。项目接口和原始证据来自 KernAdapt-proj63。往届 [PriChain 的独立类型](../PriChain对照与指标核验.md) 可供对照，调用上下文以本版源码为准。

## 版本和抽样范围

仓库起点 `881153f82d51a4c455d7b02554b9ceb677e290b1`。台账及下文的内核行号以 **未叠加第三阶段差分** 的 Linux 6.18 F 源码为准。按 [prepare.sh 第 14–26 行](../../../tests/proj63/kernadapt-cooperation/prepare.sh#L14-L26) 所列 [P0 五片](../../../kernel/patches/p0-1215/patches.sha256) 加 [F 的 24 片](../../../kernel/patches/latency16/series) 组装。原 F 复核树为 `$HOME/ka-coop-1218/deployment-1/build/linux`。本轮 `$HOME/ka-stage3-1220/lab/linux` 已叠加 #08 的 rwsem 诊断修改，台账所引 UDF 路径未变。两树只比对台账中的行和下述 UDF 引用集合，不据此认定整树或镜像相同。

[历史扫描](../../../evidence/proj63/2026-12-15-p0/diagnostics/rwlock/scan.json) 统计 57,555 个文件、3,919 个表达式，其中 IRQ/BH 1,986，初始化 255，上下文未知 766，解锁 895，待核查契约 17。原件仅在 `refs` 中给出七个名称的 51 处定位，包含声明、查询和两组 rwsem。没有 766 个未知表达式的逐项清单。本轮复核全部 51 处，并为 UDF 补充 148 处定位，未重扫整棵内核，也未从 766 中扣减对象数。

| 历史名称 | 引用数 | 初筛依据与决定 |
|---|---:|---|
| `s_cred_lock` | 6 | UDF 私有、读写都有、生命周期明确。按下文限定范围进入候选 |
| `adfs_map_lock` | 3 | `fs/adfs/map.c:48,238–240` 文件内静态锁，仅见读侧，缺少同锁写者 |
| `binfmt_lock` | 10 | `fs/exec.c:89–108,1664–1679` 注册及注销函数对模块导出，调用方睡眠契约未穷尽。执行 `load_binary` 前放锁，回调后重取。保留原生 |
| `driver_name_lock` | 7 | `kernel/dma/debug.c:206–215,733–735,760–799` 读写均有 IRQ 保存及恢复，排除 |
| `kernfs_rename_lock` | 8 | `fs/kernfs/dir.c:230,301–304,1795–1803` 含作用域 `guard(read_lock_irqsave)` 及关 IRQ 写锁，排除 |
| `page_offline_rwsem` / `umhelper_sem` | 5 / 12 | `mm/util.c:1102` 和 `kernel/umh.c:37` 均为 `DECLARE_RWSEM`，不计入 rwlock 迁移 |

## 同一实例的全部操作

下表省略 `fs/udf/` 前缀。类型位于 `udf_sb.h:129–136`，保护装入 inode 时所需的权限设置快照。按锁名复查 `fs/udf/*.[ch]` 仅有这六处，地址只交给下列锁操作。未发现别名外传、复制活动实例、跨任务解锁、try、killable、递归、嵌套获取该类型、IRQ/BH 变体或混用后端。

| F 位置 | 现有操作 | 选用项目类型时的对应操作 |
|---|---|---|
| `udf_sb.h:136` | `rwlock_t` | `struct proj63_thread_rwlock_reader` |
| `super.c:2180` | `rwlock_init` | `proj63_thread_rwlock_reader_init` |
| `inode.c:1491` | `read_lock` | `proj63_thread_reader_read_lock` |
| `inode.c:1517` | `read_unlock` | `proj63_thread_reader_read_unlock` |
| `super.c:663` | `write_lock` | `proj63_thread_reader_write_lock` |
| `super.c:670` | `write_unlock` | `proj63_thread_reader_write_unlock` |

### 读入口和错误返回

`udfdecl.h:142–153` 的 `udf_iget` 与 `udf_iget_special` 仅在隐藏标志上不同。普通和特殊入口各四处，最终经 `inode.c:1955–1981` 的 `__udf_iget`。块映射可在外层获取 inode 前再次查找镜像 inode，因此不能只看普通目录查找。

| 起点 | 调用链和需要区分的出口 |
|---|---|
| 目录查找 | `namei.c:1017–1018,107–130` 的 `udf_lookup`。名称过长或迭代失败提前返回，命中后先释放迭代器，127 行取 inode，最后处理别名。VFS `fs/namei.c:1816,1832–1834` 可持目录 `i_rwsem`，`Documentation/filesystems/locking.rst:95–101` 允许阻塞 |
| 导出及句柄 | `fs/exportfs/expfs.c:130,456,522` 分发 `get_parent`、`fh_to_dentry`、`fh_to_parent`。`namei.c:915–975,1010–1015` 中，父目录入口在 927 行取 inode，解码两支经 `udf_nfs_get_inode` 在 942 行取。句柄过短、类型不符及块号 0 在取锁前退出，代际不符在返回后 `iput` 并报 `-ESTALE`。编码不走取锁路径 |
| 挂载根目录 | `super.c:126–134,2151–2180,2302–2316` 新建超级块后取根 inode，失败走 `error_out` |
| 挂载特殊文件 | `super.c:2197/2201 → 2033 → 1919 → 1884/1888 → 1846` 读取锚点及主备卷描述，载入分区。`1321/1346 → 1162` 未分配空间表，`1351 → 990/997 → 958` 元数据及其镜像，`1351 → 1021` 位图，`1368 → 1232/1238 → 1215` 虚拟分配表。主卷返回 `-EAGAIN` 可改用备份。位图加载失败在只读挂载可警告继续 |
| 延迟镜像回退 | `super.c:1529` 注册元数据分区函数。`udfdecl.h:215 → partition.c:37,303–339` 在主映射失败且镜像尚未加载时，经 `partition.c:325 → super.c:958` 再取隐藏 inode。失败可返回无效物理块。这里使用底层分区编号，见 `super.c:1308–1329,984`。此回调可在挂载之后运行 |

**可睡眠依据。** 每次真正读取凭据前均已执行 `iget_locked`，见 `fs/inode.c:1425–1485`。1430 行有 `might_sleep()`，命中在途 inode 时可等待。新 inode 返回前 1457–1458 行已放掉 `i_lock` 和 `inode_hash_lock`。`I_NEW` 表示尚待填充，调用者没有带着这两把自旋锁返回。未置 `I_NEW` 的缓存命中跳过本次凭据装入，隐藏属性不合则退出。

`inode.c:1387–1488` 读盘、间接项回跳及错误均在读锁前。`TAG_IDENT_USE` 成功时直接返回。文件项 FE 和扩展文件项 EFE 均已通过 `udf_alloc_i_data` 执行 `GFP_KERNEL` 分配（1665–1672），到读锁之间没有新原子区。读段只做标志位检查、UID/GID 映射和权限计算。`udf_sb.h:170–173` 与 `inode.c:1674–1691` 仅操作内存。`include/linux/fs.h:1608–1616` 的映射用有界数组或二分查找（`kernel/user_namespace.c:281–340,422–425,490–493`），关闭用户命名空间时为内联转换。段内无错误跳转，1517 行释放后才检查链接、长度与类型。`-ESTALE`、损坏或 I/O 错误不会带锁进入 `iget_failed`。

### 写入口、回调与退出

四条上层路径均在独占 `s_umount` 下经 `fs/super.c:1075–1076` 分发至 `super.c:134,650–682` 的 `udf_reconfigure`。

- `fs/fsopen.c:251–269` 为 `fsconfig`，`fs/namespace.c:3265–3277` 为传统重挂载，`fs/namespace.c:1832–1852` 为根挂载转只读。传统路径的 `lock_mount_hash` 在重配置返回之后。
- `drivers/tty/sysrq.c:200–205` 可能从中断发起紧急重挂载。`fs/super.c:1130–1138` 仅以 `GFP_ATOMIC` 分配并安排工作队列。工作任务通过 `1122–1125` 的 `SUPER_ITER_EXCL` 遍历，在 918 行释放 `sb_lock`，再在 922–924 行持超级块睡眠锁调用 `1107–1119` 的回调。没有从紧急请求直接进入凭据锁的路径。
- 不允许写挂载时先返回 `-EACCES`。`super.c:661` 的 `sync_filesystem` 在锁外，`fs/sync.c:38–70` 检查 `s_umount`，只读可立即返回，其他路径可等待回写。写段仅更新标志、UID、GID、umask、文件和目录权限，670 行无条件释放。只读状态判断和逻辑卷完整性描述符（LVID）的开闭均在释放后，`out_unlock` 标签没有第二次释放。

### 上层锁、I/O 和回收

台账的 `块映射` 组列出 `fs/udf/*.c` 中调用 `udf_get_pblock`、`udf_get_lb_pblock`、`udf_read_ptagged` 的 28 行，包括 `namei.c:826` 错误日志参数。它们是映射入口，是否走到镜像回退取决于分区和映射结果。下面列出可能影响睡眠判断的上层锁。

| 路径 | 到取锁点时的状态 |
|---|---|
| 超级块、目录及导出 | `fs/super.c:779–788` 初建超级块加入链表后放 `sb_lock`。导出别名及断链标记处理在 `fs/exportfs/expfs.c:54–67,99–101` 内部配对释放 `i_lock`、`d_lock`。这些自旋锁未跨入取 inode 回调 |
| 扩展缓存与分配 | UDF 的 `i_extent_cache_lock` 仅在 `inode.c:85–87,97–108,118–133` 保护缓存操作。`2439 → 2446 → 2457` 先读缓存，再遍历，最后更新缓存。`2235` 间接块查询在缓存自旋区外。映射可能在 `i_data_sem`（428–455）或 `s_alloc_mutex`（如 `balloc.c:134–171`）内，这些是睡眠锁 |
| 页缓存、写缺页、直接 I/O | `inode.c:327–338,459–505` 与 `file.c:48–78` 调用通用映射。`fs/mpage.c:222,545`、`fs/buffer.c:1885,2145,2420,2695,2764` 在取块时未持缓冲区完成自旋锁。`fs/direct-io.c:1243 → 936 → 648` 在提交侧取块。`344–348,385–390` 的完成处理只在 `bio_lock` 内更新状态，不调用取块函数。`Documentation/filesystems/locking.rst:276–300` 明示的例外 `dirty_folio` 使用通用实现，UDF 未注册 `free_folio` |
| 写回与逐出 | `fs/fs-writeback.c:1990,2005,2015,1780–1784,1564` 先放 `wb->list_lock` 和 `i_lock` 再回写。`fs/inode.c:1928,1912–1914,807–810` 中 `iput` 可睡眠，进入 `evict_inode` 前已放 `i_lock`。`inode.c:141–145,1710–1713,1742–1749` 删除或回写可再次映射，查询在锁缓冲区之前。RCU 回调 `fs/inode.c:321–327 → super.c:173–176` 仅释放 inode 缓存 |
| 失败及正常卸载 | `super.c:2161–2191` 设置 `s_fs_info` 后在首次使用前仅初始化一次。`fs/super.c:1688–1707,1781` 对已存在的根不重新填充，新建时成功返回后发布 `SB_BORN`。失败见 `super.c:2321–2331`。正常卸载 `fs/super.c:1725–1729,619–642` 同步、逐出后调用 `super.c:2366–2381`。两支均先释放分区等引用（345–380），再释放私有结构。候选不启用辅助服务，槽和进展状态与超级块同寿命 |

**锁序约束。** 允许目录、挂载或映射路径先持相应睡眠锁，再取凭据锁。凭据锁为本调用链末端，两个段内都不再取其他锁、回调文件系统或等待 I/O。块映射即使在外层 `__udf_iget` 或 `udf_read_inode` 内再取隐藏 inode，也发生在外层读锁前。未发现 NMI、硬中断、BH、禁止抢占或 RCU 读侧直接进入该对象的合法路径。若后续增加此类入口、暴露锁地址或改变持锁段，须重新审计。此处未证明任意文件系统路径无死锁。

## 关宏语义与候选验收

本次审计仅新增本页及配套台账，未修改仓内代码。另在仓外保存未签署的 `$HOME/ka-stage3-1220/udf-cred-stage3.patch`，未将它放入既有 F 清单。候选触及 `fs/udf/{Kconfig,udf_sb.h,inode.c,super.c}`。还原原生路径可撤回整个差分，或关闭新开关后重新完整构建 UDF。禁止在活动实例上改变类型，不能跨配置混用对象文件。原生接口的抢占、IRQ 和 BH 代码见 `include/linux/rwlock_api_smp.h:149–215,241–281`，本差分不改该文件。

| UDF 候选开关 | `RWLOCK_PI` | `RWLOCK_READER_PI` | 本对象行为 |
|---|---|---|---|
| `CONFIG_PROJ63_UDF_CRED_RWLOCK=n`（默认） | 任意合法值 | 任意合法值 | 保留原字段与原生调用，不增加 `might_sleep` |
| `y` | `n` | 不可选 | 统一使用显式类型，获取入口保留 `might_sleep` 契约，内部走原生自旋，持锁仍禁抢占 |
| `y` | `y` | `n` | 使用 rwsem 睡眠后端和写者进展策略，读者匿名 |
| `y` | `y` | `y` | 睡眠后端、写者 PI 与两槽顺序读者 PI，匿名读者仍参与排他。持锁段不依赖禁抢占 |

`fs/Kconfig:141–148` 要求 `BLOCK`，新开关依赖 `UDF_FS && !PREEMPT_RT`。原有继承依赖见 `kernel/Kconfig.locks:263–284,294–313`，各分支见 `include/linux/proj63_thread_rwlock_reader.h:9–30,47–107`。历史 [F](../../../evidence/proj63/2026-12-16-latency/checks/selected-core.config#L711) 和 [Z](../../../evidence/proj63/2026-12-16-latency/checks/disabled.config#L711) 的 `CONFIG_BLOCK` 均关闭。[旧 UDF 记录](../../../evidence/proj63/2026-12-15-p0/diagnostics/rwlock/udf-check.log) 只到 V5 的 15 个 UDF 对象和 `rwsem.o`。[F 原生语义与独立夹具](../../../evidence/proj63/2026-12-16-latency/checks/README.md) 保留原版本归属。

### #12 尚待验证

本次预计 #07 尚需人工复核约 0.5–1 小时。#12 仍按看板的 3–6 小时预留集成、执行与判读工作，实际受镜像配置、用例可达性和实验排队影响。该估算不代表队员已投入工时。

1. **真实路径。** 在隔离客体另建 `BLOCK=y`、`UDF_FS=y`、测试块设备可用的两份诊断配置，保持 UDF 候选开关为 `y`，关开原 PI 选项各 20 次冷启动。逐次记录源码差分、配置、镜像、启动身份和串口。挂载、首次查找不同冷 inode、切换 `uid/gid/mode/dmode/umask` 后重新查找、失败重配、卸载和再挂载。并发时核实同一超级块中新读入 inode 的凭据属于完整的旧组或新组。不能用重复命中同一缓存 inode 证明读锁被调用。另测候选开关关闭时的原生兼容。
2. **范围与反例。** 只读写 `s_cred_lock` 原有保护范围。创建 inode、setattr、取初始选项、显示选项在 `ialloc.c:79–83`、`file.c:224–231`、`super.c:245–250,404–413` 有未取此锁的字段访问。候选不改变这些读取，不承诺所有权限访问得到整体快照。动态复验还需关注结构增大、锁序和抢占变化，保留失败、未触发与告警。
3. **继承判定。** 以同一地址、真实等待、持有者和等待者身份、基础及有效优先级、交接和恢复逐例判定读等写与写等双读。两个重配置写者先被同一 `s_umount` 写锁串行化，不能据并发重挂载推断凭据锁发生写等写。该显式类型只公开阻塞读写及释放，未提供 try 或可取消的获取。写等写须另列同类型夹具，try 成败和取消须另列有对应合同的接口。禁止绕过类型直接碰 UDF 后端。没有同版证据的格保留缺测，任何异常睡眠、锁序或恢复失败均阻止候选进入默认。

## 只读复核

从仓库根目录设置 `F` 指向原 F 源码。下列核对只读台账、历史 JSON、所列源码与 UDF 目录。它检查行号、折叠空白后的源码、引用集合和本版单行调用形态，不作跨行 C 语义分析。两份组装树均输出 `OK 199 anchors / 51 refs / 6 credential sites / 28 mapping calls`。

```bash
F=$HOME/ka-coop-1218/deployment-1/build/linux
set -eu
: "${F:?请指向尚未叠加第三阶段差分的 Linux 6.18 F 源码目录}"
perl -MJSON::PP - "$F" <<'AUDIT'
use strict;
use warnings;
my $root = shift;
my $scan = 'evidence/proj63/2026-12-15-p0/diagnostics/rwlock/scan.json';
open my $input, '<', $scan or die $!;
my $refs = decode_json(do { local $/; <$input> })->{refs};
my (%old, %lines, %seen, %map, %cred);
for my $name (keys %$refs) {
    $old{"$name $_"} = 1 for @{$refs->{$name}};
}
open my $table, '<', 'docs/proj63/stage3/callsites.tsv' or die $!;
<$table>;
while (<$table>) {
    chomp;
    my @fields = split /\t/, $_, -1;
    die "columns $." unless @fields == 9;
    my ($group, $name, $file, $n, $src) = @fields;
    my $p = "$file:$n";
    die "duplicate $p" if $seen{$p}++;
    unless (exists $lines{$file}) {
        open my $fh, '<', "$root/$file" or die "$file $!";
        $lines{$file} = [<$fh>];
    }
    my $line = $lines{$file}[$n-1] // die $p;
    $line =~ s/^\s+|\s+$//g;
    $line =~ s/\s+/ /g;
    die "drift $p" unless $line eq $src;
    if ($group eq 'scan.refs') {
        delete $old{"$name $p"} or die "extra $p";
        $cred{$p} = 1 if $name eq 's_cred_lock';
    }
    $map{$p} = 1 if $group eq '块映射';
}
die "missing refs" if keys %old;
die "count" unless keys(%seen)==199 && keys(%cred)==6 && keys(%map)==28;
chdir $root or die $!;
for my $file (glob 'fs/udf/*.[ch]') {
    open my $s, '<', $file or die $!;
    my $n = 0;
    while (<$s>) {
        my $p = $file . ':' . ++$n;
        if (/\bs_cred_lock\b/) { delete $cred{$p} or die "cred $p" }
        if ($file =~ /\.c$/ && /^\s+.*\budf_(get_(lb_)?pblock|read_ptagged)\(/) {
            delete $map{$p} or die "map $p";
        }
    }
}
die "missing" if keys(%cred) || keys(%map);
print "OK 199 anchors / 51 refs / 6 credential sites / 28 mapping calls\n";
AUDIT
```

在候选仍独立存放时，可从上述原 F 源码目录复核差分。前两项已通过，完整 `checkpatch` 报告 1 项 `Missing Signed-off-by`。单独查看代码格式为 0 errors、0 warnings、0 checks（88 行）。保留未签署状态。

```bash
P=$HOME/ka-stage3-1220/udf-cred-stage3.patch
(cd "$F" && git apply --check "$P")
(cd "$F" && patch -p1 --dry-run --forward --batch --fuzz=0 < "$P")
(cd "$F" && perl scripts/checkpatch.pl --no-tree --strict --no-signoff "$P")
# 下列完整检查预期因缺少人工签署而返回非零
(cd "$F" && perl scripts/checkpatch.pl --no-tree --strict "$P")
```
