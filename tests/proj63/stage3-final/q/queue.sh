set -eu
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -xn 9
if ps -eo comm=|grep -E '^(qemu-system|make |cc1)';then exit 75;fi
echo '{"status":"构建中"}' > "$A/资源状态.json"
trap 'echo $? > build.rc' EXIT
bash build.sh qbuild
sha=$(sha256sum ../qbuild/P/bzImage|cut -d' ' -f1)
sed "s@first01/P@qbuild/P@g;s@final-p/boots@final-q/boots@g;s@3096bbbe9fdc81cb97f22fa5ae3c78862b078b17a78169d1344aa26cbe8e14eb@$sha@g" "$A/A2/paired.py" > paired.py
mkdir boots
sha256sum protocol.md pair.py paired.py build.sh ../qbuild/spec/P/arm.patch > pins
echo 0 > build.rc
trap - EXIT
export run=01
sed 's/^exec 9>>.*$/# inherited FD 9/' run.sh > inherited.sh
bash inherited.sh >01.log 2>&1
