# 原始证据与离线重放

这是独立批的原始冷启动记录，另含按同一独立算法对正式批做的复算。raw/00-environment.tar.gz 保存冻结协议、.config、工具链与驱动源码。每个 raw/block-NN.tar.gz 保存一个区组内 native、off、on 三次未修改的完整串口和对应运行命令、起止时间、退出码、SHA-256。按区组分包便于查某个极端等待。没有用衍生 CSV 替代原始测量。

在仓库根目录解包到新目录，重放会在该目录重新生成逐条 CSV。三个臂都用本次归档绑定的模型、内核开关和配置标识。主机统计与独立复算入口均为 Python 标准库程序。

```bash
E=evidence/proj63/2026-12-06-auto-reader-perf-recheck
(cd "$E" && sha256sum -c SHA256SUMS)
OUT=$(mktemp -d)
for pack in "$E"/raw/*.tar.gz; do tar -xzf "$pack" -C "$OUT"; done
python3 tests/proj63/auto-reader-perf-vm/measure.py --replay \
  --out "$OUT" --purpose independent --blocks 12
python3 tests/proj63/independent-review/reader_perf_serial.py "$OUT" \
  --out "$OUT/second-analysis" --blocks 12
```

analysis/independent/per-boot.csv 是逐启动吞吐与 p99；paired.csv 逐指标给区组内变化的中位数、四分位、正负方向计数。per-writer.csv 按角色和冷启动保留服务数、截止未决、最长等待、他人取得次数和同期读者活跃度。service.csv 给出汇总。analysis/formal/ 使用同一独立脚本从正式串口生成，便于核对两批的方向。校验和及试验窗口以各自协议为准，先导数据单列。
