#!/bin/bash
# Capture an actual XTerm window on a private virtual display.
set -euo pipefail
output=$(realpath -m "$1")
shift
tmp=$(mktemp -d)
trap 'rm -f "$tmp/done" "$tmp/rc"; rmdir "$tmp"' EXIT
export output tmp
xvfb-run -a -s '-screen 0 1336x845x24 -nolisten tcp' bash -ec '
 xterm -geometry 108x33+0+0 -b 20 -fa "DejaVu Sans Mono" -fs 14 -bg "#071d2d" -fg "#dff2f1" -e bash -c '\''
  printf "\033[1;36m$ "; printf "%q " "$@"; printf "\033[0m\n"
  "$@"
  echo $? > "$tmp/rc"
  touch "$tmp/done"
  sleep 3
 '\'' capture "$@" &
 term=$!
 for ((i=0;i<300;i++)); do
  if test -f "$tmp/done"; then break; fi
  sleep 0.1
 done
 test -f "$tmp/done" && test "$(cat "$tmp/rc")" = 0
 sleep .25
 import -window root "$output"
 wait "$term"
' capture "$@"
