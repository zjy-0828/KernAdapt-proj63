# 编译器变更与不合格批次

WSL 的 [dpkg 记录](dpkg.txt) 显示 12 月 17 日 06:11:47（UTC+8）升级了 GCC 11。原始文件在 /var/log/dpkg.log。主版本仍为 11.4.0，Ubuntu 包尾号由 22.04.4 变为 22.04.5。

第一轮 ordinary-order 的四区组、16 个客体有两类 [实际编译器标识](rejected.json)。原生 N 和已选 F 用旧包，两个新的读者排序候选 G、H 用新包。启动均完成，镜像一致性复查报 inconsistent toolchain，整批不参与选型、性能估计或正式汇总。保留 results/dec16/stage-a-rest.record、ordinary-order、ordinary-order-stats，逐个客体和计划见 [原件散列](rejected.sha256)。从 results/dec16 目录执行 sha256sum -c 检查。可以在仓库根执行下列命令复现拒绝。

```bash
python3 -B tests/proj63/latency16/verify_images.py results/dec16/ordinary-order
```

保留旧批次的冻结镜像。使用相同的源代码、配置和新编译器重新构建 N、P、F、L 和带额外干扰的 N、P、F。已用新包构建的 G、H 继续使用。共同配置、命令行、源文件、布局和二进制通过核验，见 [编译记录](controls.json)。新先导统一先核验再启动，正式批次沿用原来的前置检查。只做同批内的配对。不同批次的数据不会拼成一个效应量。
