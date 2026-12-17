# 三类锁等待时延冻结版 F

从 1ffef4f 的 Linux 6.18 P0 五片起步。KernAdapt 项目原实现、Linux 原有文件的授权和来源继续适用。本目录为 AI 辅助的锁层增量试验。仅 [series](series) 中按行列出的 24 片进入本轮 F，顺序不可按目录通配符替代。未入选的试验保留作对照。本次验收范围为本机 x86-64 非 RT、SMP、可抢占内核的 KVM 客体验证。

[验收报告](../../../evidence/proj63/2026-12-16-latency/README.md) · [一键复现](../../../evidence/proj63/2026-12-16-latency/reproduce.md) · [开关与回归](../../../evidence/proj63/2026-12-16-latency/checks/README.md)

## 只构建锁层

从仓库根目录执行。脚本在 results/dec16 中准备 Linux 源码及独立输出目录。缺失 P 源码时只解压并应用原件，检查基准摘要、逐片零模糊应用、反向还原，再生成 C。CORE_ONLY 会剔除夹具并检查内核锁归档成员。不要给已加载的宿主内核安装这些产物。

```bash
t=tests/proj63/latency16
CORE_ONLY=1 "$t/build.sh" C
python3 -B "$t/candidate.py" --check-only
cat results/dec16/obj-C/p63-core-members.txt
sha256sum results/dec16/obj-C/{.config,arch/x86/boot/bzImage}
```

C 是候选源码和编译目录的名称。正式表中 F 为上述候选，L 为相同补丁并且夹具显式启动辅助线程，早期矩阵中 C 特指至 17 的旧组合。按 [选择清单](../../../tests/proj63/latency16/selection.json) 核对每个镜像的 candidate.json、源码摘要和链接对象。计时镜像包含测试对象，不能用它的镜像摘要代替纯锁构建的摘要。

## 边界和退回方法

- 常规 mutex 仅在已有真实捐赠后判断远端持有者，链式重排期间最多额外重试一次。所有权、撤销和交接继续由 rtmutex 处理。
- rwsem 复用实际写门和读者 guard。最后读者在退出的一小段保持禁抢占，计数唤醒与 guard 唤醒分开判断。额外进展对象的两把预约锁用于两名受压写者。2 ms 是改变准入顺序的条件，无法保证所有等待在这个时间内结束。
- 非 RT 原生 rwlock_t 仍保留自旋、禁抢占及 IRQ/BH 调用约束。项目使用单独的显式可睡眠类型。带服务的 L 需要每个启用实例一名 FIFO50 线程、在线 CPU、实时预算和外部保证的静止启停，仅适用于有界、不嵌套、不睡眠且原任务释放的读段。并行阶段第二条捐赠来自该额外任务。F 不启用服务。
- 读者登记表和进展对象的布局改变，须重编使用这些头文件的调用方。不要与旧对象二进制混用。重建 P 即可回到原 P0 锁层，无需改写已有分支历史。复用之前的 C 目录时构建器会拒绝超出上一次摘要的手工改动。

各片假设、被淘汰路线与诊断条件见 [实验设计](../../../tests/proj63/latency16/candidates.md)。原始数据与不利结果见 [对照记录](../../../evidence/proj63/2026-12-16-latency/)。
