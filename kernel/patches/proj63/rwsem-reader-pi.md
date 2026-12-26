# 普通 rwsem 的自动读者优先级继承

非 RT Linux 6.18 中，启用 PROJ63_RWSEM_READER_PI 并在初始化时选定一个普通 rw_semaphore 后，原有的阻塞 down_read/up_read 调用点无需增加读者登记代码。一个阻塞写者沿真实 rtmutex 等待边向当前槽的持有者传递调度优先级。它按槽顺序逐个等待，同时只向一名读者捐赠。取消、当前读者释放和切换至下一读者由原 rtmutex 解链及调度器撤销或转移捐赠。

## 哪些实例可选

默认 init_rwsem、DECLARE_RWSEM 及其他原生初始化器将侧表指针置空。普通 rwsem 的所有应用场景可以继续用这些默认构造。补丁只把 Linux 自身 kernel/sys.c 中 uts_sem 的文件级声明改成选定构造，所有已有 uname、hostname、domainname 读写调用保持原样。经核查，6.18 的 UTS 读者分布在 kernel/sys.c、kernel/utsname.c、kernel/utsname_sysctl.c、fs/coredump.c、Alpha OSF 兼容代码和 SPARC 32/64 系统调用中。其成功与错误分支均由同一任务按普通读配对释放，没有 tryread、非持有者移交、降级或同实例重入。客体中的 uname 和暂改后恢复 hostname 证明了原调用仍可使用；双读者捐赠本身在可控的普通 rw_semaphore 实例上验证。

选取新实例前，必须审清所有普通阻塞读在同一任务的任务上下文中配对，且不在同一实例重入或混用无法分辨的释放。对于必须转移的匿名读取，应使用规定的非持有者释放。不能把另一个任务移交的匿名读权交给已持同实例跟踪读的任务，再用普通 up_read 来表示这两个身份之一。合法的跨实例嵌套仍保留各实例各自的状态。

- Btrfs 的 encoded io_uring 路径可由调用任务获取普通 inode shared 读，再经 lockdep 移交由工作线程普通释放。仅凭 up_read 的 sem 参数及 current 无法鉴别究竟由哪名读者转移。这类实例保持未选。相关源码见 Linux 6.18 fs/btrfs/ioctl.c、fs/btrfs/inode.c。
- BPF 获取 mmap_read_trylock 后可以在 IRQ work 中经 mmap_read_unlock_non_owner 释放；NFS 和 bcache 也有成对的 non-owner 持有。公开 down_read_trylock 与 non-owner 取得的读权均为匿名，读写排他仍由原 rwbase 计数保障。无 LOCKDEP 的配置也区分 non-owner 入口。
- 单个任务同时持有同实例的匿名及已跟踪读权时，普通 up_read 不附带获得方式，可能提前撤去 guard。接口不承诺这种混用期间持续 PI。Linux rwsem 本就不提供通用同实例递归保证。初始化选择应排除此类用法。

## 初始化与生命周期

文件级通过 `DECLARE_RWSEM_READER_PI(name)` 声明，侧表同寿命。动态实例使用独立的预分配 bank。

```c
struct object {
	struct rw_semaphore sem;
	struct proj63_rwsem_reader_bank readers;
};

/* Before publishing the object to any other task. */
init_rwsem_reader_pi(&obj->sem, &obj->readers);

/* Existing users keep their ordinary acquisition and release paths. */
down_read(&obj->sem);
up_read(&obj->sem);
```

一个 bank 同时只能绑定一个实例。发布后不得替换 bank 或重新初始化。销毁或复用前须停止新调用并等所有获取、等待及释放函数返回。瞬时观察 rwsem_is_locked()==false 不足以证明没有正在进入的调用。关宏时两种构造都退化到原普通 rwsem 初始化。所有引用 rw_semaphore 布局的内核及模块均应使用一致的配置及头文件重编。

## 如何获得和撤销捐赠

1. 成功的阻塞普通读、interruptible/killable 读、对应的 nested 入口、以及 downgrade_write 形成的连续读权，都在取得原读权后非阻塞地尝试选择槽。公开 down_read 的 LOCK_STAT 内部快路径仍汇合到同一登记点。公开 down_read_trylock 保持匿名。每个已选实例只有两槽，槽满、非任务上下文或读门已经关闭时继续返回原有读权；没有等待容量或 ENOSPC。
2. 读者持有自己的内部 rtmutex guard 后，在原 rwbase.wait_lock 下检查读门并公布 task。写者先取得原写者 rtmutex 并清除读者偏置，再在相同 wait_lock 下快照已公布的槽位。它释放 wait_lock 后按固定顺序等待 guard，每次最多阻塞在一条 rtmutex PI 边上。已取原读权但在关门后才执行公布的读者可匿名完成。快照固定的是槽编号；若读者恰好在交接时退出，一名已获同实例读计数且正在尝试公布的读者也可能短暂持有被选 guard。没有跨实例引用或硬写 task->prio。
3. 每个等候的 guard 都是非递归真实 rtmutex。当前登记持有者在最后一层普通释放时清槽并解 guard，从而允许写者向下一读者转移。原 rwbase 读计数随后递减，所有匿名读仍受同一写排他检查。最后一名读者的读计数递减与较早的撤捐之间可能发生调度。此方法不提供释放尾部或写者完成时间的上界。
4. killable 写者在 guard 等待期间被取消时由 rtmutex 移除等待边、撤销捐赠并保留其他合法 PI 来源。随后它在原 wait_lock 下恢复偏置并释放原写者 rtmutex。若已完成槽扫描而在等匿名读，沿用原 rwbase 的取消路径。读锁、非阻塞写试取和降级的可见语义继续由原 backend 负责。

## 安装和复核

在经过校验的 Linux 6.18 源码树中，先套用仓库已有的 ordinary-rwsem-pi.patch，再套用本目录的 rwsem-reader-pi.patch。后者 SHA-256 为 `738db1986387034cf4c35fb0a6984c3c6ada225804a1f57fd551bbd5d9b120c6`。不需要启用普通 mutex PI。使用 Kconfig 启用非 RT 的 PROJ63_RWSEM_PI 和 PROJ63_RWSEM_READER_PI。Kconfig 帮助中关于调用者不登记的意思是无需在调用点显式登记；已选择实例会在内核成功获取路径中自动登记。

```bash
repo=/absolute/path/to/KernAdapt-proj63-development
source=/absolute/path/to/linux-6.18
patch --batch --fuzz=0 -d "$source" -p1 < "$repo/patches/proj63/ordinary-rwsem-pi.patch"
patch --batch --fuzz=0 -d "$source" -p1 < "$repo/patches/proj63/rwsem-reader-pi.patch"
```

已有 R3 writer-gate 组合亦可在其补丁之后套用本补丁。其私有后端仍由默认 init_rwsem 初始化，侧表为空。这里没有修改用户态、原生 rwlock 或上一轮的优化补丁。[实测的组合原始串口与内存尺寸](../../../evidence/proj63/2026-12-06-auto-reader-compat/README.md)提供额外兼容证据。
