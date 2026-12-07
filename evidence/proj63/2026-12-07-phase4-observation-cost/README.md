# Phase 4 普通 mutex 观测开销

相同 Linux 6.18 PI 内核、initramfs、LockCoop ELF、SCX/futex/short 配置和私有无竞争锁。五组各五次冷启动，循环平衡排列。每次固定客体 CPU0，执行六批各 32768 对普通 mutex 加解锁，排除第一批预热。每次取其余五批的中位数，再汇总五次冷启动。QEMU x86_64 TCG，4 vCPU，1536 MiB；整个 QEMU 进程限定宿主 CPU 20–23。CPU 时间为夹具当前线程计时，不含整个宿主虚拟机的 CPU 消耗。

|运行配置|每对加解锁墙钟 ns|线程 CPU ns|
|---|---:|---:|
|基础观测，动作关闭|57.666|57.759|
|基础观测，动作开启|56.763|56.872|
|附加 mutex 适配，动作关闭|6415.113|6415.312|
|附加 mutex 适配，动作开启|6959.373|6959.731|
|适配和动作开启，同时启用逐事件输出|7262.280|7262.445|

25/25 原始串口通过严格回放。每组核对加载器参数、真实公开 mutex BTF 链接集合、SCX 启用和退出、六批的锁地址和操作次数。trace 组逐事件环形缓冲零丢失。无竞争目标没有等待事件；非 trace 组通过加载器状态核对导出关闭。五组始终保留 SCX，基础组仍有 futex 观测。

配对比较以同一轮中后一个配置减去前一个配置。加入整套 mutex 适配时，仅观测配置中位增加 6358.004 ns，开启动作时中位增加 6902.610 ns，各轮均同向。单独启用动作或逐事件输出的差值均有正有负，五轮不足以支持确定的边际效果。数据不能拆出单个 BPF 探针或 map 操作的成本，也不能估计重负载、有大量等待事件时的导出成本。适配挂载组合影响是下一步优化入口；保持 PI 正确性并在原生硬件复测。产品默认策略保持现状。

仓库根目录下可独立校验、回放或使用同一客体镜像复跑。需要本项目 QEMU lab 工具路径，宿主拥有逻辑 CPU 20–23。

```bash
D=$(mktemp -d)
E=evidence/proj63/2026-12-07-phase4-observation-cost
(cd "$E" && sha256sum -c SHA256SUMS)
tar xf "$E/raw.tar.gz" -C "$D"
python3 tests/proj63/four-mode/overhead.py replay "$D/matrix" > "$D/boots.csv"
cmp "$D/boots.csv" "$E/boots.csv"
python3 tests/proj63/four-mode/summarize-overhead.py "$D/boots.csv"
tar xf evidence/proj63/2026-12-07-phase3-four-mode/inputs.tar.gz -C "$D" kernels/build-pi/arch/x86/boot/bzImage
python3 tests/proj63/four-mode/overhead.py run "$D/retest" --kernel "$D/kernels/build-pi/arch/x86/boot/bzImage" --initrd "$D/root.cpio" --lab "$HOME/proj63-vm-stage1"
```

原始包内的各启动 JSON 保存运行命令、退出状态及串口摘要。manifest 保存内核、根镜像、QEMU 版本和旋转顺序。boots.csv 字段依次为轮次、配置、每对加解锁墙钟 ns、线程 CPU ns。summary.csv 前一表为逐配置汇总，后一表为配对差值及范围。
