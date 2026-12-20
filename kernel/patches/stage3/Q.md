# Q 本地复现

从完整 Git 工作树根目录执行。只核验底座时运行 `python3 -IB kernel/patches/stage3/prepare.py --input review`。只准备 Q 源码时按文末两步操作。下方完整命令还会启动挂载测试，依赖原实验室的 stage3.udf，仓库未附该介质。Linux 6.18 原归档、编译依赖、QEMU、固件及 BusyBox 按 tests/proj63/stage3-lab/README.md 准备。正式无探针内核仅用 review 加 first4，禁再叠原系列或 P。下列命令只在空闲时使用新目录，不改历史记录。

```bash
set -euo pipefail
export T=$PWD/tests/proj63/stage3
export S=$(mktemp -d "$HOME/q-rebuild-XXXXXXXX")
mkdir -p "$HOME/.cache/kernadapt-proj63"
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -n 9 || exit 75
# 本机如有已验介质和启动器，可直接复制到隔离目录
ln -s "$PWD" "$S/repo"
mkdir -p "$S/results" "$S/team1"
cp "$HOME/ka-stage3-1220/results/stage3.udf" "$S/results/"
cp "$T/../stage3-lab/team1/udfguest.py" "$S/team1/"
bash kernel/patches/stage3/qplain.sh plain > "$S/build.log" 2>&1
(cd "$S/plain" && sha256sum -c files.sha256)
```

仅准备源码时先将原版归档放在 `~/proj63-runtime/cache/linux-6.18.tar.xz`，使用 `python3 -IB kernel/patches/stage3/prepare.py --input review --output 新目录`，随后在仓库根执行 bash kernel/patches/stage3/first4.sh 新目录/linux。独立复验者需提供与原镜像清单相符的 UDF 只读介质及运行器依赖。上述实际挂载测试在 Zhou 原有实验室执行，独立机未签核。调试路径按归档 joint01.sh 的 prepare、first4、刷新 functional.sha256 及联合构建顺序，不可拿旧 R 的校验摘要替代 Q。回退使用原 R 的 plain.sh 与对应内核。

原始记录中 qjoint/ 为联合、配置及取消，qplain01/ 为非探针，udfq01/ 为真实挂载，final-p/、final-q/ 分批对应 P、Q。完整实物留在 ~/ka-stage3-1220。摘要与原件分别保存。
