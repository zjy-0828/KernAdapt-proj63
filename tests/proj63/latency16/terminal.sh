#!/bin/bash
# Run a real terminal on a private display. Capture the visible rows through
# the cursor and one extra row. Never edit the command's output.
set -euo pipefail
if [[ "$1" == --child ]]; then
    shift
    printf '\033[1;36m$'
    printf ' %q' "$@"
    printf '\033[0m\n'
    "$@"
    # Ask XTerm for the cursor location and the text area's pixel dimensions.
    read -rs -t 2 -d R -p $'\033[6n' cursor
    read -rs -t 2 -d t -p $'\033[14t' pixels
    [[ "$cursor" =~ ^$'\033'\[([0-9]+)\;1$ ]]
    row=${BASH_REMATCH[1]}
    [[ "$pixels" =~ ^$'\033'\[4\;([0-9]+)\;([0-9]+)$ ]]
    h=${BASH_REMATCH[1]} w=${BASH_REMATCH[2]}
    read -r rows cols < <(stty size)
    # Reject any output that may have scrolled the command off the top.
    (( row > 1 && row + 1 <= rows && h > 0 && w > 0 ))
    printf '\033[?25h'
    printf '%s %s %s\n' "$WINDOWID" "$((w + 24))" "$(((row+1)*h/rows + 12))" >"$tmp/region"
    touch "$tmp/ready"
    for ((i=0;i<100;i++)); do
        if [[ -f "$tmp/saved" ]]; then exit 0; fi
        sleep .1
    done
    exit 1
fi
if [[ "$1" == --capture ]]; then
    shift
    xterm -geometry "$cols"x52+0+0 -b 12 +bc -fa 'DejaVu Sans Mono' -fs 14 \
        -bg '#071d2d' -fg '#dff2f1' -xrm 'XTerm*allowWindowOps: true' \
        -e bash "$0" --child "$@" &
    term=$!
    for ((i=0;i<1200;i++)); do
        if test -f "$tmp/ready"; then break; fi
        kill -0 "$term" 2>/dev/null || { echo "XTerm command failed" >&2; exit 1; }
        sleep .1
    done
    read -r win width height <"$tmp/region"
    sleep .2
    import -window "$win" -crop "$width"x"$height"+0+0 +repage "$output"
    touch "$tmp/saved"
    wait "$term"
    exit 0
fi
output=$(realpath -m "$1")
shift
cols=${TERM_COLS:-100}
[[ "$cols" =~ ^[0-9]+$ ]] && (( cols >= 72 && cols <= 200 )) || exit 2
tmp=$(mktemp -d)
trap 'rm -f "$tmp/ready" "$tmp/region" "$tmp/saved"; rmdir "$tmp"' EXIT
export output tmp cols
xvfb-run -a -s "-screen 0 $((cols*14+64))x1600x24 -nolisten tcp" bash "$0" --capture "$@"
