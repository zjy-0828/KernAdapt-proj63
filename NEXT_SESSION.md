# 额度恢复后的第一步

**续接状态（2026-12-09）**：额度检查点已备份，长期研发仍在进行。新一轮 Astra 首先读取 GOAL_MODE.md、OPTIMIZATION_BACKLOG.md 和本文件，直接执行下方的离线复算命令。正式主线 main 的已验证 GitHub 备份为 6bb55aabfea7b6f378476e1c98a1b6cccdbaa1ee；最近研究分支 proj63-sqlite-background-affinity，研究提交 b43fa0a83b8ec0fe766861988924c461d542f424。核对时 WSL 未见运行中的 QEMU 或 boot.py 实验进程，SQLite 后台 CPU2/3 的四个配对、八次启动均已有结果。下一步用现成串口复算，不必重新冷启动或重新规划。

正式开发仓库 https://github.com/zjy-0828/KernAdapt-proj63 ，分支 main。本地 WSL Ubuntu-22.04 的 /home/zhoujingyi/KernAdapt-proj63-k。备份前研究提交 b43fa0a83b8ec0fe766861988924c461d542f424。用下列命令读取当前检查点完整 SHA（含本文的提交不能在自身写入自身 SHA）。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-k
git status -sb
git rev-parse HEAD
git ls-remote https://github.com/zjy-0828/KernAdapt-proj63.git refs/heads/main
cat GOAL_MODE.md OPTIMIZATION_BACKLOG.md
tail -35 PROJECT_PROGRESS.md
```

若 WSL 没有 GitHub 凭据，在已登录 Windows 运行 `gh api repos/zjy-0828/KernAdapt-proj63/git/ref/heads/main --jq .object.sha`。本机 origin 可能指向另一本地副本。研究基线 K 的复放入口是 tests/proj63/pi-completion/replay-k.sh。既有阶段标签、候选分支与原数据留在 WSL。阶段 1–4 的冻结与后续协同性能联合验收分开记录。原生非 RT rwlock_t 的 IRQ/BH 完整 PI 仍不能宣称通过。

**下一项直接执行的任务**：先对已完成的八靴 SQLite 后台亲和性实验做离线判读。保留相同 ELF 的原生/组合配对及负例。以下命令只读已有串口，核实查询、捐赠、恢复、亲和性和逐靴时间；接着从 FIXTURE_ROW 的 bg0/bg1 相邻差值统计零进展，以 FIXTURE_MODE 正例墙钟计算较慢后台速率，再与共置组比较。未达到原冻结判据时继续记录，不晋级。

```bash
cd /home/zhoujingyi/KernAdapt-proj63-k
L=/home/zhoujingyi/proj63-vm-stage1
D="$L/rq-sqlite-bg-affinity-1210"
pgrep -af '[q]emu-system|[b]oot.py' || true
for b in "$D"/block-*; do
  python3 tests/proj63/pi-completion/sqlite-result-audit.py "$b" || break
  grep -hE 'PLACEMENT|GUEST_CLOCK|FIXTURE_MODE mode=1|DONOR_BUSY' "$b"/*.serial
done
cat docs/checkpoint/latest-inputs.json
```

异机先解压 evidence/proj63/2026-12-10-rq-affinity/initial-screen.tar.gz 到新目录作为 D。plan.json 保存内核、fixture、调度 ELF、客体镜像和 CPU 亲和配置 SHA-256。SQLite SELECT 和增量 BLOB、CPU0 竞争、票据身份及交接实验的原始归档在 evidence/proj63 下按日期排列。独立子智能体对同伴轮换、RQ 压力和调度类隔离的实验通过 docs/checkpoint/candidates 下的增量 Git bundle 或压缩包保留。可用 git bundle list-heads 查看候选头，在本仓库克隆内用 git bundle verify 校验，按需取回独立分支。详见 docs/checkpoint/partial-status.md。不要将所有实验分支合入主线。物理 Linux 测试独立登记。本次备份阶段不启动新的大实验。

全本地仓库与失败候选索引、完整离线 Git bundle 的 SHA-256 和恢复步骤见 [独立备份清单](docs/checkpoint/local-inventory-20261209/README.md)。GitHub 备份的首次主线提交为 c2532456ba7ad2f069610855abd1dc237f414c69，其后的检查点提交以 git rev-parse HEAD 为准。
