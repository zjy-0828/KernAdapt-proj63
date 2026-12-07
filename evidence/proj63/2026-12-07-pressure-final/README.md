# 普通 mutex tick 等待压力观测修复

本轮复用已有内核镜像、夹具及衰减阈值。首批工具只含压力修复；后两批使用同一最终 ELF（SHA256 0d23098b9ab3ce47fcad4e3b47b649b7a377ca798a575f55a4b2d797c2e8b05c），含 f1fd284 的退出改动。全部在 WSL x86-64 四核 QEMU 客体执行。

公开 WAIT 在实际等待表插入成功后、add_waiter 发布派生压力之前发出。kind 14 记录即将发布的普通 mutex 压力，身份由 owner、公开锁、唯一的注册时间和等待者确定。kind 15 在 tick 加片路径记录其衰减门实际使用的注册时间、计数及取时。原 kind 8 继续独立记录实际动作。观察只对启用追踪的样本输出。tick 原有授权条件与预算沿用，以局部副本将衰减门使用的值输出。跨 CPU 的整个映射仍非原子快照。受控试验只在同锁、同 owner 有唯一来源、来源匹配实际独立等待者、该等待尚未结束且代际未过期时通过。离线来源审计覆盖固定普通 EXT 正控中的短加片；其他 profile 沿用原判据。

| 冷启动批次 | 原门槛结果 | 来源验收 |
|---|---|---|
| matrix · 压力先导 | 12/12 | 534 次实际同锁加片，离线判读通过 |
| joint · 含退出修复 | 11/12 | 08-native-trace 的旧 EXT trial 2，等待者 237 的请求早于 work_end 21460740 ns，但合格等待记录晚 1840 ns；保留失败 |
| source-audited · 完整冻结参数 --retry --pressure | 12/12 | 32 条原 FIFO 正控；537 个同锁 tick 加片逐条关联通过；33 个负控被拒 |

该结果支持当前夹具下的功能正确性。既有正控要求六个等待者都在规定工作结束之前进入实际等待，固定工作负载仍可能出现未满足该前置条件的启动。历史不利结果照实保留。

## 重放

在仓库根目录，解压 raw.tar.gz 到新的临时目录后：

```sh
e=evidence/proj63/2026-12-07-pressure-final
w=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar xf "$e/raw.tar.gz" -C "$w"
python3 tests/proj63/route-stage1/audit.py "$w/source-audited" "$w/replayed"
python3 tests/proj63/route-stage1/check-negative.py "$w/source-audited" | diff - "$e/negative.txt"
```

独立冷启动可使用 tests/proj63/route-mutex-interruptible/run.py --retry --pressure，将上一轮 mutex-retry/kernels.tar.gz 的 kernels、此目录 rootfs.tar.gz 的 joint.cpio、该 cpio 中 bin/scx_lockcoop 及原 QEMU lab 路径传给脚本。逐靴命令与 SHA 在 boot.json。未启用 --pressure 的既有数据仍以原审计模式回放。受控夹具的 200ms 衰减阈值对应固定配置，其他参数应单独校准。
