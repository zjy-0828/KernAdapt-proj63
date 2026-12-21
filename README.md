# KernAdapt-PI

新疆大学 **-xju- 队** · 2026 年操作系统设计赛西北区域赛 · Proj63「Linux 锁优先级传递」

KernAdapt-PI 将 Linux 锁优先级传递与调度协同结合起来，让阻塞高优先级线程的持锁者有机会更快释放锁。

**[作品文档](proj63-Linux锁优先级传递.md)**　/　**[演示 PPT](docs/演示/KernAdapt-竞赛演示.pptx)**　/　**演示视频（百度网盘待补）**

## 总体架构

当高优先级线程等待一把锁，而持锁者又在等待另一把锁时，Linux 6.18 内核通过 rtmutex 沿等待链传递优先级。线程取消等待或释放锁后，内核撤销相应捐赠，按剩余依赖重算有效优先级。

![宿主控制器按批次选择策略。客体 Linux 锁层负责优先级传递和撤销，LockCoop 核验同锁关系后加片或选核。](img/architecture/proj63.svg)

我们为 mutex、rwsem 和显式线程态 rwlock 接入继承机制，原生自旋路径保持不变。指定实例最多向两名登记读者逐个传递优先级，匿名读者仍计入读者总数并阻止写者提前进入。

高优先级请求退出后，普通线程仍可能在等待。LockCoop 通过 eBPF 核对同一把锁的持有者和等待者。LockBoost 在预算内为普通持锁者增加时间片，LockNest 为接锁者选择允许的 CPU。若收益不足或后台代价过高，控制器在下一次启动时恢复默认策略。

## 等待时延

![按图中顺序，三项 mutex、两项 rwsem 和一项线程态 rwlock 的 P99 分别下降 70.68%、49.54%、50.43%、71.49%、43.72%、41.87%。](evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

我们在 x86-64 QEMU/KVM 客体中测量高优先级线程从请求到获锁的等待 P99（横轴 ms，数值列 µs）。以 Linux 6.18 原生锁为基线，先计算每对冷启动的降幅，再取中位数。每个场景的 12 对均有改善。以 mutex 优先级反转为例，等待 P99 从 14.677 ms 降至 4.288 ms，配对降幅为 70.68%。最后一项启用了辅助服务，实际派发零次。详见[逐项数值与性能代价](docs/原生锁时延原表.md)。

在独立的 FIFO 干扰实验中，自适应调度相对默认 PI 将写者等待 P99 降低 44.35%。两批实验均未复测写者预约 Q。

## 离线复算

在仓库根目录用 Python 3.10 或更新版本读取已保存的时间戳和串口记录，无须启动虚拟机。

```bash
python3 -B tests/proj63/latency16/review/from_git.py
```

[资料索引](docs/README.md)汇集构建步骤、测试与回退证据、来源与许可、团队分工及 AI 使用说明。

## 社区贡献

团队向 Linux 社区提交了独立的 futex 自测试补丁 [selftests/futex: Check contended FUTEX_TRYLOCK_PI](https://patchwork.kernel.org/project/linux-kselftest/patch/20261219220119.1439-1-19557001756@163.com/)，投稿已[公开归档](docs/社区投稿.md)。
