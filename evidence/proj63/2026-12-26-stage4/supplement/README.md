# 专项性能补充实验复算

在本目录执行 `python3 -B summary.py`。脚本用标准库校验 [SHA256SUMS](SHA256SUMS)，从 [11 份输入](inputs.json.xz) 在内存重建[综合性能对照](results/综合性能对照.csv)、[公平性对照](results/公平性对照.csv)及[摘要](results/summary.json)，逐字节比对。独立校验可运行 `sha256sum -c SHA256SUMS`。如需逐窗和逐启动输入，可用 `python3 -B summary.py --export <新目录>`，将占位符换成仓库外尚不存在的目录名。

`inputs.json.xz` 解压后是 UTF-8 JSON 对象，键是总表所列的 results 相对路径，值为对应文件的完整 UTF-8 文本。10 份 JSON 和 `group/windows.csv` 的原始摘要见 `summary.json` 的 `source_files_sha256`。数据取自专项实验精简包，包 SHA256 为 `a27b8b9fef4f958296c2c34a59778e6bc45306e4f0befcdb92d347abd6f54c1f`。

- `off/static.json` 保存回退行为、配置、对象、链接节与结构体大小的比对记录。核验这些记录无需内核对象，不能据此推断整镜像相同或实测零开销。
- `off/primary.json`、`writer.json`、`four.json` 按长测、写者短测、四读者保留 8、16、8 次启动。26 次在线通过。前两组共 4 次宿主守护失败，四读者 2 次在线解析失败仍列入 invalid，离线结果只作诊断。
- 压力窗口依版本、批次、区组和场景配对。每窗三名写者最小获锁次数相对同批 Q 的变化中位数为 −13.55%，固定 W2 为 −13.59%。两者的统计对象不同。
- 长测 Q 与 Q-OFF 分别检查同一构建内的时钟标记和重复差 `100 × (最大值 / 最小值 − 1)`。P50、P99 均不超过 5% 的共同通过项为 1/7，吞吐为 4/5。历史两批与本次正反序分开列示。**HOLD** 保持不变，复算不重做原始启动或正式验收。
