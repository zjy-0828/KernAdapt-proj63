set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
while ! test -f "$J/soak01.rc";do sleep 15;done
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 300 9
if ps -eo comm= |grep -E '^(qemu-system|make$|cc1)';then exit 75;fi
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
trap 'echo $? > "$J/reg.rc"; status 空闲' EXIT
status 构建中
git rev-parse HEAD
phase(){
 n=$1;shift;date -Is; echo "begin $n"
 rc=0
 bash "$@" > "$J/$n.log" 2>&1 || rc=$?
 echo "$rc" > "$J/$n.rc"
 echo "end $n $rc";tail -4 "$J/$n.log"
}
phase cancel01 "$T/qcancel.sh" cancel01
phase plain01 kernel/patches/stage3/qplain.sh qplain01
phase udf01 "$A/A1/udfq/run.sh" all udfq01
phase matrix01 "$S/qmatrix-tools/q48.sh" q01
date -Is
