#!/usr/bin/env bash
set -euo pipefail
l=$(realpath "${1:?fresh seed lab containing debs/}")
r="$l/root/usr"
mkdir -p "$l/root"
for pkg in "$l"/debs/*.deb; do dpkg-deb -x "$pkg" "$l/root"; done
mkdir "$l/seed"
export LD_LIBRARY_PATH="$r/lib/x86_64-linux-gnu"
export LUA_PATH="$r/share/sysbench/?.lua;;"
"$r/bin/mariadb-install-db" --no-defaults --basedir="$r" --datadir="$l/seed" --auth-root-authentication-method=normal --skip-test-db --innodb-buffer-pool-size=48M --innodb-log-file-size=8M > "$l/init-seed.txt" 2>&1
"$r/sbin/mariadbd" --no-defaults --skip-networking --basedir="$r" --datadir="$l/seed" --socket="$l/prepare.sock" --pid-file="$l/prepare.pid" --log-error="$l/prepare-server.txt" --innodb-buffer-pool-size=48M --innodb-log-file-size=8M --innodb-use-native-aio=0 &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
for n in $(seq 1 100); do test -S "$l/prepare.sock" && break; sleep .1; done
db=("$r/bin/mariadb" --no-defaults --socket="$l/prepare.sock" -uroot -N)
"${db[@]}" -e 'CREATE DATABASE sbtest'
"$r/bin/sysbench" "$r/share/sysbench/oltp_read_write.lua" --mysql-socket="$l/prepare.sock" --mysql-user=root --mysql-db=sbtest --tables=4 --table-size=2000 --threads=1 --rand-seed=63063 prepare > "$l/seed-prepare.txt" 2>&1
"${db[@]}" sbtest -e 'SELECT (SELECT count(*) FROM sbtest1),(SELECT count(*) FROM sbtest2),(SELECT count(*) FROM sbtest3),(SELECT count(*) FROM sbtest4)' > "$l/seed-rows.txt"
