# Sourced only by the instrumented guest. The timed guest has no tracefs recording.
inventory() {
 phase=$1
 for pair in "server:$dbpid" "client:$client"; do
  group=${pair%:*}
  pid=${pair#*:}
  exe=$(readlink "/proc/$pid/exe") || fail identity
  for task in /proc/"$pid"/task/*; do
   tid=${task##*/}
   read comm <"$task/comm" || continue
   born=$(awk '{sub(/^.*\) /,"");print $20}' "$task/stat") || continue
   test -n "$born" || continue
   echo "P63APP phase=$phase group=$group tgid=$pid tid=$tid born=$born exe=$exe comm=$comm"
   if test "$phase" = before; then echo "$tid" >> /tmp/tids; fi
  done
 done
}
f=/sys/kernel/tracing
# Use the binary PID, so /proc/$client/task contains the real Lua workers.
sysbench /workload.lua --mysql-socket=/run/mysql.sock --mysql-user=root --mysql-db=sbtest --tables=4 --table-size=2000 --threads=8 --time=6 --report-interval=1 --percentile=99 --rand-seed=63063 --histogram=on run >/tmp/sysbench 2>&1 &
client=$!
sleep 1
: >/tmp/tids
inventory before
echo 0 > "$f/tracing_on" || fail tracer
echo mono > "$f/trace_clock" || fail clock
echo 1024 > "$f/buffer_size_kb" || fail trace_buffer
: > "$f/trace"
tids=$(tr '\n' ' ' </tmp/tids)
# Linux lock tracepoints are filtered by the thread issuing the event.
echo "$tids" > "$f/set_event_pid" || fail event_pid
echo 1 > "$f/events/lock/contention_begin/enable" || fail begin_event
echo 1 > "$f/events/lock/contention_end/enable" || fail end_event
echo 1 > "$f/tracing_on" || fail trace_on
echo "P63APP_CLOCK phase=begin ns=$(/bin/diag-clock)"
sleep 2
echo "P63APP_CLOCK phase=end ns=$(/bin/diag-clock)"
echo 0 > "$f/tracing_on" || fail trace_off
echo 0 > "$f/events/lock/contention_begin/enable"
echo 0 > "$f/events/lock/contention_end/enable"
inventory after
wait "$client" || fail measured
echo P63FTRACE_BEGIN
cat "$f/trace"
echo P63FTRACE_END
for cpu in "$f"/per_cpu/cpu*/stats; do
 echo "P63FCPU path=$cpu"
 cat "$cpu"
done
