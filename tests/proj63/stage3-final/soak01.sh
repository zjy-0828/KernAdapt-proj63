set -euo pipefail
cd "$F";export PYTHONDONTWRITEBYTECODE=1
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
if ps -eo comm= |grep -E '^(qemu-system|make$|cc1)';then exit 75;fi
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
trap 'echo $? > "$J/soak01.rc"; status 空闲' EXIT
status 构建中
date -Is;git rev-parse HEAD
test "$(cat "$J/joint01.rc")" = 0
(cd "$J/joint";sha256sum --quiet -c files.sha256)
status 稳定性测试中
python3 "$S/team5/host.py" > "$J/before.json"
(sleep 15; python3 "$S/team5/host.py" "$J/soak" > "$J/live.json") &
pid=$!
python3 "$T/guest.py" "$J/joint/bzImage" "$S/busy.cpio" "$J/soak" 6 'p63.guard=1 p63.chaincheck=1 p63.check=1 ka_joint=1801' 'P63GUARD PASS' 'P63CHAIN PASS' 'P63CHECK PASS' 'KA_JOINT END' --timeout 2350
wait "$pid"
python3 "$S/team5/host.py" > "$J/after.json"
python3 -IB "$S/team5/intervals.py" "$J/soak" --live "$J/live.json" > "$J/intervals.json"
date -Is
