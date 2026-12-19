# #05 仅供源码评审的可逆差分

基于 Linux 6.18 和 KernAdapt-proj63 提交 `3bb97c39578cfba1c37c04f6898d26776f151a53`。Codex 辅助制作和复核。**本目录没有构建或运行记录。** `joint03` 与其他第三阶段实测均归原系列。不得把这份排版稿的 SHA 写入既有镜像履历。

## 如何选用

- [review.patch](review.patch) 是从原版 Linux 6.18 到第三阶段候选的单份总差分，SHA-256 为 `94ad3a6630ccfeacbfa6f1a2b3cfb0b999ce5a4555b6915948c01fe15901fcd0`。只对未改动的原版树一次性应用。它已含 P0 五片、F 的 24 片、claim、signal 和默认关闭的 UDF 适配。不可再叠原 32 片或旧 rwsem 系列。
- [layout-only.diff](layout-only.diff) 只描述 32 片终态中五个历史夹具的空白改动，供核对重排使用。它不是另一项功能补丁。单份总差分已含这部分。
- 两者均不含用于本次构建的 `ka3_*.c`、测试 Makefile 追加行、UDF 探针或诊断版读者钩子。已在历史补丁里的夹具继续保留。当前构建仍按 [原顺序](../source.json) 进行。
- [review.json](review.json) 保存原版 21 项摘要、评审稿全部 32 项终态摘要、五份夹具的词法和预处理行摘要，以及 Git 与 GNU patch 的正反向结论。

原版源包的 SHA-256 为 `9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b`。原包抽样和 32 片回验已由 [review_source.py](../review_source.py) 完成。本目录的 [normalize.py](normalize.py) 只读同一份已核对候选，逆贴 32 片恢复 21 份原件并逐项核对。它在临时目录内重新生成两端源码，验证排版差异、正反向应用、清单和检查结果。不会触碰共享构建树。

## 验证结果

| 检查范围 | 错误 | 警告 | CHECK |
|---|---:|---:|---:|
| 原 32 片分别检查，合计 | 401 | 309 | 100 |
| [32 片合并后，尚未重排](before.txt) | 380 | 274 | 97 |
| [仅重排五个夹具](after.txt) | **0** | 169 | 66 |
| [重排后加签名检查](unsigned.txt) | 1 | 169 | 66 |

前三行用 Linux 6.18 `scripts/checkpatch.pl --no-tree --strict --no-signoff --show-types --patch -`，最后一行保留签名检查。后续补丁会改写前面的行，合并差分也重新形成上下文，所以前三行的分母不同。检查器因剩余警告仍会返回非零。仅缺 `Signed-off-by` 是最后一行的错误，不代参赛者或作者签署。

合并后的 380 个错误集中在 `kernel/locking` 里的五个历史夹具。逐项重排后的对照如下。

| 历史源码 | 重排前错误 | 相同非空白词法单元 |
|---|---:|---:|
| proj63_typed_function.c | 369 | 2,020 |
| proj63_rwlock_direct_perf.c | 2 | 3,134 |
| proj63_rwlock_typed_perf.c | 2 | 3,139 |
| proj63_rwsem_fifo.c | 2 | 1,069 |
| proj63_rwsem_fixture.c | 5 | 2,175 |

Clang 的原始词法输出逐个比较种类和内容，包含注释、格式串与所有宏分支。只跳过明确识别为空白的词法单元。预处理指令及续行逐字节比较，另 27 个文件完全不变。词法一致不足以证明二进制相同。行号、宏字符串化、调试信息和镜像身份可能随排版改变。若采用这个版本，需要另建独立镜像并回归。

[逐项明细](diagnostics.tsv) 将全部 169 条警告和 66 条 CHECK 逐条关联到补丁行、源码行与处理意见。77 条 BUG 类来自六个历史诊断文件。直接把断言改为继续执行会影响失败判定。57 条内存屏障提示中两条是 rwsem 可选辅助线程对 ready 的发布与获取，其余属于夹具同步。缺少逐点注释仍需审查，不能据词法验证推断弱内存正确性。9 条原始地址输出限隔离客体，公开材料须脱敏。两条疑似错误缩进对应双槽宏包围的 else 分支，宏关闭后保留独立 if。另有宏参数、声明、长行、内核选项帮助及维护归属等问题。上述警告均保留，未通过忽略具体规则消除。

## 离线复验

在原试验目录执行，需要同一 Git 对象、候选源码、GNU diff、GNU patch、Clang 原始词法器、Perl 和 Python 3.10 及以上。以现存 [source.json](../source.json) 为输入，命令无需解压整棵内核。

```bash
cd ~/ka-stage3-1220
set -eo pipefail
nice -n 18 python3 -IB team6/format/normalize.py . | cmp - team6/format/review.json
```

验证器还在临时副本中执行 Git 正反向 `apply --no-index --check --whitespace=error-all`，并实际用 GNU patch 零模糊、零偏移地应用和逆转。撤销排版差异后还原 32 片终态，撤销总差分后还原 21 份原件。未构建、未启动客体、未制作署名、未推送。
