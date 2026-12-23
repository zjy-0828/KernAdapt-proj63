# 写者预约 P、Q 的复核方法

[功能与采用条件](../../../docs/proj63/stage3/final.md) · [构建与回退](../../../kernel/patches/stage3/Q.md) · [逐窗数据](../../../docs/data/q-windows.csv)

两次实验分别比较原生 N、写者 PI 与动态进展 W、双槽读者 R 和预约方案。每批有 8 个四臂区组、4 个双臂扩展区组，共 40 次冷启动。两批各用本批的 R 作对照。第二批原始表和目录中的 `P` 指 4 ms 的 Q。

| 方案 | 采用判据与实际结果 | 依据 |
| --- | --- | --- |
| P，2 ms | 高优先级写者 W0 在窗口 4 的等待 P99 相对 R 上升 23.91%，超过预设 20% 上限。该方案未采用。 | [第一批对照](../../../evidence/proj63/2026-12-20-final/P.md) |
| Q，4 ms | 同期 R 的低优先级写者 W2 有 39/128 个零服务窗口，Q 为 0/128。窗口 4 的 W0 等待 P99 下降 8.44%。Q 有 107 个窗口在截止时仍有未决请求，最终全部排空。 | [第二批对照](../../../evidence/proj63/2026-12-20-final/Q.md) |

Q 的功能、取消恢复、配置及稳定性记录见[工程复核](../../../docs/proj63/stage3/final.md#功能与工程复核)。4 ms 是预约老化的触发期限。数据仅用于本机工程筛选。每一项时间指标的基线及计时资格见[实验范围](../../../docs/复核入口与证据范围.md)。

## 原件身份

预登记在每一批首次启动前固定。下列摘要对应团队留存的原始包和包内 `protocol.md`。本页说明采用结果，历史预登记仅说明当时的判据。

| 批次 | 原始 ZIP 的 SHA-256 | 预登记的 SHA-256 |
| --- | --- | --- |
| P | `0c06653cfcd0d242fdc1895eca182665fb183e35be06ba5385be48e2d55434a7` | `404a5a197108889021e0dc20e797af4323472ea69427c20af78a3cd85e76e488` |
| Q | `66b12e437888335a6b7b33b8a9536f31974e96fcf31602f30bd363aaaa497b5a` | `c3e988e5237cbfdcd9a8d479dd3a93104c3e91cc5817edbdcfaf179b07f56aa1` |

## 离线复算

从仓库根目录执行 `python3 -IB scripts/review_release.py`，直接核对仓内结果。持有第二批原始包时，可验证 356 项清单并对照 256 行窗口数据。

```bash
set -euo pipefail
python3 -IB tests/proj63/stage3-final/verify_q.py Q同期原始记录.zip
python3 -IB scripts/export_q_windows.py Q同期原始记录.zip | cmp - docs/data/q-windows.csv
```

完整 Git 检出还可独立核对每份原始预登记，输入为历史记录，无需重测。

```bash
set -euo pipefail
rev=0d98f9736243c937f87b2ad4d23aa33645ffd910
for arm in p q; do
  git show "$rev:tests/proj63/stage3-final/$arm/protocol.md" | sha256sum
done
```
