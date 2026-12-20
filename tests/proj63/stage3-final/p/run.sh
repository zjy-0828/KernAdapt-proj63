set -eu
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
if ps -eo comm= | grep -E '^(make|cc1|qemu-system)';then exit 75;fi
A='/mnt/c/Users/zhoujingyi/Documents/ChatGPT/计算机系统能力大赛/KernAdapt-第三阶段-终验-1220/A'
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
sha256sum -c pins
trap 'echo $? > "$run.rc"; status 空闲' EXIT
status 正式计时中
git -C ../final-repo rev-parse HEAD
lscpu
python3 -IBu pair.py
