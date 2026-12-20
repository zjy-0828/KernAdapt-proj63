set -euo pipefail
cd "$F";export PYTHONDONTWRITEBYTECODE=1
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
if ps -eo comm= |grep -E '^(qemu-system|make$|cc1)';then exit 75;fi
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
trap 'echo $? > "$J/joint01.rc"; status 空闲' EXIT
status 构建中
date -Is;git rev-parse HEAD
KA_RUN=$J/prep bash "$T/stage.sh" prepare
bash kernel/patches/stage3/first4.sh "$KA_LAB/linux"
(cd "$KA_LAB/linux";sha256sum kernel/locking/{rtmutex,rwsem}.c fs/udf/{Kconfig,udf_sb.h,inode.c,super.c} > "$KA_LAB/functional.sha256")
KA_RUN="$J/joint" bash "$T/stage.sh" 11111 11 guard chain_check regress joint
python3 "$T/guest.py" "$J/joint/bzImage" "$S/busy.cpio" "$J/short" 6 'p63.guard=1 p63.chaincheck=1 p63.check=1 ka_joint=0' 'P63GUARD PASS' 'P63CHAIN PASS' 'P63CHECK PASS' 'KA_JOINT END'
date -Is
