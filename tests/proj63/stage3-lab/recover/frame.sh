#!/bin/bash
# SPDX-License-Identifier: MIT
set -eu
: "$S"
d=$S/legacy01/framed
mkdir "$d"
cd "$d"
for spec in old:off v5:A; do
  arm=${spec#*:}
  mode=${spec%:*}
  sed '/^echo .*P63/s|$| > /dev/kmsg|' "../$arm/$mode-init" > "$mode-init"
  test "$(grep -c ' > /dev/kmsg' "$mode-init")" = 3
  sed "s|$S/legacy01/$arm/$mode-init|$d/$mode-init|" "../$arm/$mode-list" > "$mode-list"
  echo 'nod /dev/kmsg 600 0 0 c 1 11' >> "$mode-list"
  "../$arm/obj/usr/gen_init_cpio" -t 0 "$mode-list" > "$mode.cpio"
done
printf '#!/bin/sh\n/bin/busybox sleep 1\necho KA_GUEST_DONE\nexec /bin/busybox sleep 15\n' > rt-init
sed "s|^file /init .*|file /init $d/rt-init 755 0 0|" "$S/list" > rt-list
"$S/team3/backend/b01/rt/obj/usr/gen_init_cpio" -t 0 rt-list > rt.cpio
sha256sum *.cpio *-init *-list > inputs.sha256
cat inputs.sha256
