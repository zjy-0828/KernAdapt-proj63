# 同锁工作负载的独立功能先导

两份最终镜像在同一 WSL x86-64 / QEMU TCG 中先后冷启动。四 vCPU 共用宿主 CPU 12、14、16、18，客体使用 HPET，调度器为原 LockCoop 全量替换、futex 观测、short 提升。每镜像四轮，每轮一名普通 EXT 持有者和六名普通 EXT 等待者。全部 48 次公开请求在 L0 持锁期间发出，L0 工作结束后返回。全部角色优先级保持 120，各靴的 24 次获取与释放均完成。

| 镜像 | 各轮中，CPU0 在 owner on_cpu 的扫描里观察到的最多睡眠等待者数 | 四轮 CPU1 持有者累计运行时间（ms） |
|---|---|---|
| 原生普通 mutex | 6、6、6、6 | 64.22、64.47、64.58、64.16 |
| PI 普通 mutex | 5、6、5、6 | 64.06、66.01、64.20、64.31 |

两份 .config 与原四臂对应镜像逐字节相等。普通 mutex 的原 PI 后端、调度器二进制、旧 FIFO 夹具与原策略阈值均来自已有实验室。最终新增夹具 SHA-256 为 `5e4b88f799649b89c939d0b7b5fe0551ec0d0f7723f7b9cd5d36e50d721b6bfd`，源代码和构建脚本在 [route-mutex-action](../../../tests/proj63/route-mutex-action/)。每份 boot.json 记录内核、initramfs 和串口散列，final-native、final-pi 分别对应上表。客体在夹具开始和结束时均确认 lockcoop 已加载，完成后正常卸载并关机。

首次编译缺少运行时间函数声明，源与错误见 first-build-fixture.c、first-build-error.txt。修正后首个原生客体通过，PI 客体真完成四轮，却在第0轮第3名等待者读到早于其请求28.31µs的首次睡眠时刻。原因是旧代码在扫描六名等待者之前只读一次时钟。smoke-native、smoke-pi 保存原串口与当时的判定，early-fixture.c 和 early.sha256 保存当时源码及内核身份。最终两靴改在每人发布请求后取样，确认仍处于持有者工作窗口，仍用相同的先导参数和同一审核条件。最终附加的普通同行 C0 在相应的四轮均有实际工作进展。

本组验证实际 EXT 调度、并发请求和睡眠暴露。此处使用的旧 futex profile 没有采集该内核对象上的逐条 slice 决策；动作的正例或跳过原因由另组同锁传感器及决策取点给出。工作目录保留两份旧镜像和修正后的镜像。原始数据可离线重读。

```sh
p=tests/proj63/route-mutex-action/audit.py
d=evidence/proj63/2026-12-07-mutex-action-fixture
python3 "$p" --pi 0 "$d/final-native/serial.txt"
python3 "$p" --pi 1 "$d/final-pi/serial.txt"
(cd "$d" && sha256sum -c SHA256SUMS)
```

## 在同一锁上实际执行的调度动作

positive05-native 与 positive05-pi 为初次带决策取点的原生/PI 正例。每靴只运行一次，实测比例用于定位路径。判定器同时核对 boot 指纹、客体角色、同一普通 mutex 地址、后端地址、owner TID 和 waiter TID。任一计入的 slice 增加均发生在 L 持有锁并工作期间，且至少一笔已被接受的该锁等待处于公开请求到获取之内，并仍在底层 wait_begin→wait_end 区间。全体 L、W 均为真实 EXT、有效优先级120。

| 决策取点 | 原生 mutex | PI 后端 |
|---|---:|---:|
| 合格同锁 wait_begin→wait_end | 24/24 | 24/24 |
| 四轮 slice 实际增加次数 | 3、3、2、3 | 64、64、64、65 |
| 其中已有至少四个同锁等待者 | 10/11 | 255/257 |
| 每次增加及动作位置 | 500,000 ns，tick | 500,000 ns，tick |
| 最早公开请求到首个合格等待事件 | 60.99–62.49 ms | 0.02–0.28 ms |

原生后端每轮有六个乐观自旋事件被适配层排除。两后端可触发同锁决策的窗口长度差异很大。原 short 配置允许首次有限授予，活跃等待者少于默认高争用阈值4也可能合法触发。两份串口的 dropped 和 map 失败均为零；可按最后关闭消息准确恢复一条被 stderr 插断的事件行。PI 原始断点恰在一次有效 tick 增量，重放后的总计为257。审计会拒绝缺字段和无同锁活动等待者的增量。[原生归因](positive05-native/attribution.csv) · [PI 归因](positive05-pi/attribution.csv)

同一客体先运行的八轮普通 mutex + FIFO80 等待者提供相反的调度类情形。PI 配置实际记录八次捐赠与八次撤销，捐赠期间持有者归 RT 类。两次先导全局 `skip_match` 和 `skip_class` 均为零，无法据此证明显式去重分支执行过。普通等待者组实际同核同行进展也不一致。奇数轮原生对手分别完成 0、901 批，PI 对手分别完成 0、0 批。本组只承载机制证据，加片次数不足以给出公平性或吞吐收益判断。

最初两个镜像继承上一轮配置，宏开镜像同时启用两个 rwsem 选项。随后从原生镜像的完整 .config 只翻转 `CONFIG_PROJ63_MUTEX_PI`，已在独立输出树实编，差异与指纹见 [单宏构建](mutex-only/config.diff)。该构建使用同一冻结 fixture 与源树，统一正式矩阵及映像由[阶段一归档](../2026-12-07-route-stage1/)维护。

## 正式批的独立复算

随后用同一判定器重读六份正式 trace 原始串口，24 轮、144 笔普通等待均有匹配的公共锁、后端、持有者、等待者和 begin/end 时间边界。两次多开关 PI 镜像的目标 L 分别接受259、260次加片，两次对应原生镜像分别为12、15次。严格只改 mutex PI 的单变量批，原生有13次、单宏 PI 有261次。对应两臂在至少四个合格等待者已活动时分别有10次和259次。六份串口记录的目标 L 每次均在 tick 回调真正增加500µs，本普通 EXT 组无显式跳过事件。每次启动的原始指纹及逐轮结果保存在 [formal-attribution.csv](formal-attribution.csv)。[正式串口与完整矩阵](../2026-12-07-route-stage1/)
