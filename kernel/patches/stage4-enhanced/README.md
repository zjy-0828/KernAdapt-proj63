# GROUP 公平准入与 SPIN 有界越队

这是可选的首轮增强实现。默认构建、Q 及 RC1 原验收均保持原样。参赛基线为 `43814ba3b741014e6d23e40f0dbd22fe189d5a17`。首轮在 `d9b1606` 上研发，本目录用两份增量还原快照 `a5e093e37c0ab5737ed6ec8ec40ef289a4bbbb8b`，无需检出研发分支。

| 顺序 | 输入 | 结果 |
| --- | --- | --- |
| 1 | 原版 Linux 6.18 + [review.patch](../../../tests/proj63/stage3/review/review.patch) | 第三阶段汇总源码 |
| 2 | [first4.sh](../stage3/first4.sh) | Q 基线 |
| 3 | [RC1 清单](../stage4-scoped/series.sha256) 的 0001–0005 | 原版 RC1 |
| 4 | [增强清单](series.sha256) 的 0006、0007 | 首轮增强源码 |

- `0006` 复用 Q 的读授权与写预约。无竞争读者直接登记，竞争读者通过准入后登记独立令牌。写者排空期间对各读者传播优先级，取消后按剩余请求重算。四份读授权与 2 毫秒有效期约束授权本身。
- `0007` 记录当前队首被成功越过的次数。连续 16 次后，持续排队的队首享有第 17 次成功授予。失败重试不计入。该规则不能推出绝对等待时限。仅用于非 PREEMPT_RT 可抢占任务上下文，持锁时禁止睡眠和嵌套，不覆盖 IRQ、BH、NMI 或通用 `rwlock_t` 替换。

## 从原始源码检查与回退

在仓库根目录运行。需要 Linux、Bash、GNU coreutils、findutils、tar、xz 和 patch。`LINUX_TAR` 指向本地原版 `linux-6.18.tar.xz`，SHA256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。下例使用默认缓存路径。

```bash
set -euo pipefail
work=$(mktemp -d)
export LINUX_TAR="$HOME/proj63-runtime/cache/linux-6.18.tar.xz"
bash kernel/patches/stage4-enhanced/check.sh "$work/check"
```

脚本只接受仓库外的新目录。逐级核验、以零模糊匹配应用补丁，并对照 [candidate.sha256](candidate.sha256)。清单由原始 Linux 6.18、Q 和首轮快照的完整五件套独立生成，覆盖 44 个源码文件。随后逆序撤回 0007、0006，核对 RC1 全部普通文件路径和内容，再撤回 0005–0001、first4、review，核对原始源码。结束时保留解包树和前后摘要，不执行编译。若自行操作，停用构建后在相同源码树用 `patch -p1 --fuzz=0 -R` 按上述逆序逐份回退。带测试夹具的树建议直接弃用，重新从原版生成。

[构建和测试入口](../../../tests/proj63/stage4-enhanced/README.md) 在外部目录组装七件套。[独立 Linux 修正](../stage4-upstream/README.md) 只在显式指定时检查。原版 RC1 验收结论不外推到增强实现。
