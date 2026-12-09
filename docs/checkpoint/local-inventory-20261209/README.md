# WSL 开发副本与候选恢复索引

采集起点为北京时间 2026-12-09 21:34:23。覆盖 /home/zhoujingyi 下全部 34 个 KernAdapt* Git 副本及其注册工作树。采集时主副本为 proj63-local，HEAD 为 723fe4c。后续提交以其自身版本记录为准。

完整独立归档目录为 `/home/zhoujingyi/proj63-checkpoints/20261209T133423Z`。Git 文件是 `all-repositories.bundle`，903,948,100 字节，SHA-256 为 `09b463fed3edf4e99e4db602871b242d0a877180ecc99cb4ba0ca9d04cbb7de1`。全部 1,143 个引用（包括每个副本 HEAD）、157 个标签实例均已纳入。已从空裸仓库执行 fetch 及 git fsck --connectivity-only。三个 dirty 副本另外做了全新检出、还原 20 个未跟踪文件并逐字节比对 git status，均一致。dev 副本 7 个、主副本 11 个、worker-budget 2 个；详细文件名见 [dirty.tsv](dirty.tsv)。

[副本、分支、候选及证据](candidates.tsv) · [完整 HEAD 清单](repositories.tsv) · [各副本冻结标签及提交](tags.tsv) · [bundle 校验](BUNDLE.sha256)。候选清单按各自 HEAD 最近涉及 evidence/proj63 的提交定位资料；实验室子目录是以串口或日志原始字节匹配得到的入口。空值表示该方法未建立关联。实验室根目录为 `/home/zhoujingyi/proj63-vm-stage1`。

## 从独立归档恢复

以下在一个新目录恢复示例副本的历史与分支；src、refs 和本地工作区都来自独立归档。bundle 中每份副本的分支和标签位于 `refs/checkpoint/<副本名>/refs/heads/*` 和 `.../refs/tags/*`，其捕获的当前提交位于 `refs/checkpoint/<副本名>/HEAD`。

```bash
a=/home/zhoujingyi/proj63-checkpoints/20261209T133423Z
(cd "$a" && sha256sum -c BUNDLE.sha256)
name=KernAdapt-proj63-rq-pressure
dest=$(mktemp -d)
git -C "$dest" init -q
git -C "$dest" fetch "$a/all-repositories.bundle" "+refs/checkpoint/$name/refs/heads/*:refs/heads/*" "+refs/checkpoint/$name/refs/tags/*:refs/tags/*"
git -C "$dest" switch experiment/donor-rq-pressure
git -C "$dest" rev-parse HEAD
```

其他副本从 repositories.tsv 选择 name 和分支。重建 dirty 工作区时再从 `$a/worktrees/<副本名>/` 依次应用非空 index.patch（git apply --index）、非空 worktree.patch（git apply），再在检出目录解包 untracked.tar.gz。逐副本所有引用（含 remote-tracking 等）都记录在 `$a/metadata/refs.tsv`；逐字节恢复核验脚本为 `$a/tools/dirty_restore.py`。

## 影响当前判断的失败记录

|候选或对照|证据位置|保留的判定|
|---|---|---|
|双 CPU 已认证派发|rq-pressure 副本 d9405e0；evidence/proj63/2026-12-09-rq-pressure|同 ELF 中 spare 门控使授权由 512 降至 0，busy 均 512。独立三臂的 spare 仍有 1/384 次授权，busy 同 ELF CPU 比值 1.229，未过联合门槛。|
|近期执行进度|progress-history 副本 bba2010|48 个取消干预请求中，旧服务和两后台已有进展，仍能等待至少 82.1 ms；撤下仅依赖历史进度的跳过条件。|
|运行时间补偿与同伴轮次|grant-credit 3308b26；dsq-trace 167526e；peer-turn 8b9db0e|保留了 P99 或单项改善，以及受损后台吞吐和多对照失败；候选未晋级。|
|部分服务域与信号量复用|partial a877717；sem-lifetime ff44bb6|分别出现真实取消回归、同一寿命和 exec 复用问题。|
|原生后台公平性|bg-clockfree-1209 的 08e6aba；cpu2-switch 的 263e187|早期 K 的 P99 收益和原生间隔停顿均有原始记录；两对独立切换轨迹只用于机制解释。|
|原 K 与合成场景的整窗饥饿|starvation 1874558；turn-trace 951679b|两个固定后台中的任一方均可能整窗停滞；保留 CPU 时间与算术进展的区别。|

仓库外原件索引位于归档目录的 metadata/lab-uart-audit.tsv、lab-records.tsv 与 lab-families.tsv。此次已纳入 3,971 条外部串口路径，其中 196 条未在各仓库 HEAD 的 evidence/results 原始档找到相同字节，均已复制进独立 lab-records.tar.gz。外部编译缓存、内核源码树和未登记的系统安装不在这份证据备份口径中；扫描边界见 metadata/lab-skipped-trees.tsv。
