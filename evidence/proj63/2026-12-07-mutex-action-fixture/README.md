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
