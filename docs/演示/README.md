# KernAdapt-PI 竞赛演示

**[正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0)**　·　**[演示视频（百度网盘 · 15:16）](https://pan.baidu.com/s/1snOy2eGerAhRmFxEjxtOtw?pwd=8z27)**　·　**[答辩 PPT（25 页）](KernAdapt-竞赛演示.pptx)**　·　[作品文档](../../proj63-Linux锁优先级传递.md)

**[鲲鹏 ARM64 补充片（10:44）](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64.mp4)**　·　[补充片章节](#鲲鹏-arm64-补充片)　·　[独立复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)　·　[中文字幕](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64.zh-CN.srt)

## 主片与答辩稿

主片的网盘链接已包含提取码。[GitHub 备用下载（MP4）](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-v1.0.0/KernAdapt-PI-demo.mp4)

主片前 3 分钟介绍系统，03:04 起在 VS Code 中演示。答辩稿含补充实验和复核材料，以下按视频主题列出对应页码。

| 视频时间 | 演示内容 | 答辩稿 |
| --- | --- | ---: |
| 00:00 | 优先级反转与 KernAdapt-PI 的核心设计 | 1–4 |
| 03:04 | 从待启动的内核镜像中读出五项配置 | 5、10 |
| 03:58 | 跨锁传递与撤销。04:57 启动联合短测，观察 19 → 59 → 89 | 6、14 |
| 05:37 | 两名登记读者依次继承，匿名读者仍计入读者总数 | 7–8 |
| 06:24 | UDF 文件系统中的显式线程态读写锁 | 9 |
| 07:10 | 用原始请求记录复算三类锁的六项等待 P99 | 15、21 |
| 07:49 | LockCoop 识别优先级恢复后仍存在的等待关系 | 16 |
| 08:53 | LockBoost 追加时间片，LockNest 为接锁线程选核 | 16–17 |
| 09:32 | 检查锁对象和 CPU 亲和性，拒绝无效调度动作 | 16–17 |
| 10:14 | 分别启用时间片调整与选核，比较交接时延 | 17 |
| 10:39 | 检查第二名读者的时间片与有效优先级 | 7、16–19 |
| 11:13 | 控制器选择、保留或回退策略。12:31 起对照两种基线 | 18–19 |
| 12:53 | 4 ms 写者预约、获锁机会与高优写者的等待代价 | 11–13 |
| 14:00 | 联合长测和 48 项配置验证 | 10、14 |
| 14:30 | Linux 社区投稿和项目总结 | 20、23–25 |

## 演示与复核

主片与答辩稿第 24 页记录了录制时的源码版本 `5e7b99a`。评审所用源码与复核包见[正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0)。演示环境为 Windows、WSL Ubuntu 22.04 和 QEMU/KVM，客体运行 x86-64 Linux 6.18。

- **联合短测**使用已编译的镜像，录制时启动一次，完成 100 轮并通过恢复检查。[153,063 轮长测](../proj63/stage3/final.md#功能与工程复核)来自另一次启动。
- **原生锁对照**关闭 `sched_ext`，逐场景比较 Linux 原生锁与 KernAdapt-PI。[六项结果](../原生锁时延原表.md)以配对降幅的中位数报告。
- **自适应调度**单独统计 FIFO 干扰下的写者等待 P99。相对默认 PI 降低 44.35%，相对固定增强增加 0.43%。[控制策略与统计范围](../proj63/kernadapt-cooperation/continuous.md)

从完整仓库根目录运行以下命令，可用 Python 3.10 及以上版本离线复算已保存的实验记录。

```bash
python3 -IB tests/proj63/latency16/review/from_git.py
python3 -IB scripts/review_release.py
```

第一条输出六项原生锁对照，正的降幅表示等待缩短。第二条输出相对基线的变化率，负值表示指标降低。[复核入口与证据范围](../复核入口与证据范围.md)

## 鲲鹏 ARM64 补充片

[下载视频（MP4，10:44）](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64.mp4)　·　[实验记录](../../evidence/proj63/arm64-kunpeng/README.md)　·　[现场汇总](../../evidence/proj63/arm64-kunpeng/recording/summary.csv)

补充片接续主片 03:58 的优先级撤销演示。主片用 x86-64 联合测试观察跨锁恢复，补充片把两把互斥锁放到 ARM64 客体中，比较两种撤销顺序下的同一处读数。两套测试的锁类型、优先级设置和镜像不同。

| 时间 | 观察内容 |
| --- | --- |
| 00:00 | X 只放开 A、仍持有 B 时，剩余等待者如何影响优先级 |
| 00:36 | 鲲鹏 ECS 的八个虚拟 CPU 与 ARM64 客体内核 |
| 01:09 | 构建脚本、镜像摘要与五项锁配置 |
| 02:25 | 三轮现场运行，每轮分两次启动客体 |
| 02:45 | 从启动参数核对 Linux 6.18、六个客体 CPU 和正常关机 |
| 03:20 | 互斥锁与读写信号量写锁的 120 → 59 → 24 → 59 → 120 |
| 04:10 | 线程态读写锁的两名登记读者及原生读写锁状态 |
| 05:07 | [等待链源码](../../evidence/proj63/arm64-kunpeng/sources/chain_check.c#L153-L164)中释放 A 与释放 B 之间的读数 |
| 06:24 | 19 退出，44 仍等待，`x_after_a=44` |
| 07:18 | 19、44 依次退出，`x_after_a=79`，两把锁均可复用 |
| 08:13 | 六次启动结果与[判定程序](../../evidence/proj63/arm64-kunpeng/formal/judge.py#L23-L29) |
| 09:00 | 仅改日志副本，保留 PASS，检查程序识别出 `FAIL handoff` |
| 09:34 | 回到未改动的现场记录，核对六次通过 |
| 09:55 | 本地读取另两批归档，复核正式实验与同镜像复跑 |

在仓库根目录运行 `python3 -IB evidence/proj63/arm64-kunpeng/verify.py --all`。只下载[鲲鹏复核包](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/download/proj63-arm64-20261223/KernAdapt-PI-ARM64-review.zip)时，进入解压后的 `arm64-kunpeng` 目录，运行 `python3 -IB verify.py --all`。两种方式都可重放三批记录及反例，无需连接云服务器。

## 录制说明

两部视频在实际 VS Code 窗口中录制，使用自动化定位文件、输入命令，后期添加指针、标记和字幕。主片旁白包含队员原声和本人授权的合成语音。补充片使用队员授权的声音样本合成旁白，云端实录使用 Remote SSH，片尾按 WSL 复核程序的标准输出排版。
