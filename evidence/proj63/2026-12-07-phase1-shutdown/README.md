# Phase 1 正常退出生命周期核查

旧实现中，struct_ops 与观测探针在 final aggregate counters 和最后一次 ring_buffer__consume 时仍然运行。读完统计或消费后继续到达的记录没有进入归档。f1fd284 将这两个生产者的释放提前，随后才读取最终计数、下载最后一批事件并释放用户态环。

SCX_OPS_ATTACH 禁用 struct_ops 自动挂载，再经 bpf_map__attach_struct_ops 返回独立链接；skeleton 的程序链接由 bpf_object__detach_skeleton 释放并置空。该步骤保留程序和映射 FD，原有 map 与 program ID 核验仍可运行。末尾正常销毁 skeleton。证据中 STAGE1_EXIT 为 PID1 实际 wait 的进程状态；libbpf 的 skeleton detach API 无逐链接返回值。

x86_64 Linux 6.18 客体，两种内核宏位分别按 off/on/trace 冷启动一次。六份串口均有夹具后在线状态、用户态主动注销、进程退出 0、disabled 和最终关机。两个 trace 启动均报告 lost=0、map_failed=0。此批检验用户态生命周期，历史 panic 的具体内核根因待定；六靴通过不能证明同类内核问题已排除。代码未改探针或原调度算法。

raw.tar.gz 内含固定计划、所用 initrd 的文件清单，以及六份未编辑的串口、原始命令和每靴哈希。WSL 输入目录为 ~/proj63-vm-stage1/phase1-detach.9HhLSY。压力归因与本修复的联合候选由同目录 joint/scx_lockcoop 提供，联合矩阵单独归档。
