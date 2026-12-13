import argparse
import hashlib
import json
import os
import pathlib
import re
import stat
import sys

RUN_ID = b"clean-c-lockcoop-lifecycle-1212-01"
CMDLINE = (b"console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic "
           b"p63lc.id=" + RUN_ID)
BUSY = b"b3c1009e1b5c927e537487c80639cdf404f69e3eb49371d9be5d841672be3ff9"
LOADER = b"558608d12266bf33020535478ae9e3924f8ae26086e15a0ac27337d69b2c0680"
HELPER = b"a2252bdcbaf8e6e2209aeb4031e578592fd7692067a94f3f82e698b8e769e1e8"
RAW_MAX = 1024 * 1024
STREAM_MAX = 131072
CLEAN_EXIT = b"EXIT: unregistered from user space"
TS = rb"\[[ \t]*[0-9]+\.[0-9]{6}\][ \t]+"
OPS = rb"[A-Za-z0-9_.-]{1,62}"
DEC = rb"[1-9][0-9]{0,18}"
HEX = rb"[0-9a-f]{64}"
KERNEL_FAULT = re.compile(
    rb"(?im)^" + TS + rb".*(?:\bBUG:|WARNING: CPU:|Oops:|Kernel panic|general protection fault|"
    rb"invalid wait context|circular locking dependency|possible recursive locking|"
    rb"held lock freed|lockdep.{0,40}(?:disabled|turned off)|hard LOCKUP|soft lockup|"
    rb"blocked for more than [0-9]+ seconds|rcu.{0,40}detected stalls|"
    rb"sched_ext:.{0,150}(?:stall|watchdog|error|unexpected|failed|aborted|exited))")
LOADER_FAULT = re.compile(
    rb"(?im)(?:^libbpf:.*(?:failed|error|verifier rejected)|"
    rb"^(?:ERROR|FATAL):|^EXIT:(?! unregistered from user space$)|"
    rb"failed to (?:load|attach|open skeleton|initialize)|"
    rb"cannot (?:load|attach)|verification (?:failed|rejected)|"
    rb"error while loading shared libraries|cannot open shared object file|"
    rb"exec format error|no such file or directory|(?:glibc|elfutils).*not found)")
OLD = re.compile(rb"(?m)^(?:" + TS + rb")?(?:P63RUN_|P63TR_|PC_START |PC_DONE )")

class Rejected(ValueError):
    pass

def must(ok, reason):
    if not ok:
        raise Rejected(reason)

def digest(b):
    return hashlib.sha256(b).hexdigest().encode()

def trimline(b):
    return b[:-1] if b.endswith(b"\n") else b

def one(regex, raw, defect):
    matches = list(re.finditer(regex, raw, re.M))
    must(len(matches) == 1, defect)
    return matches[0]

def streams(raw, name):
    rx = rb"^P63LC_STREAM_BEGIN stream=" + name + rb" bytes=(0|[1-9][0-9]{0,5}) sha256=(" + HEX + rb")\n"
    begin = one(rx, raw, "stream header cardinality " + name.decode())
    count = int(begin[1])
    must(count <= STREAM_MAX, "oversize stream")
    start, end = begin.end(), begin.end() + count
    data = raw[start:end]
    footer = b"\nP63LC_STREAM_END stream=" + name + b"\n"
    must(end < len(raw) and raw[end:end + len(footer)] == footer, "stream length/footer transport")
    must(digest(data) == begin[2], "stream SHA mismatch")
    return begin.start(), end + 1, data

def audit(data):
    must(0 < len(data) <= RAW_MAX, "empty or oversized serial")
    raw = data.replace(b"\r\n", b"\n")
    must(b"\r" not in raw and b"\0" not in raw and raw.endswith(b"\n"), "serial framing")
    must(not OLD.search(raw), "out-of-scope legacy marker")
    must(not KERNEL_FAULT.search(raw), "kernel failure warning")
    cmd = one(rb"^" + TS + rb"Kernel command line: ([^\n]+)$", raw, "kernel argv cardinality")
    must(cmd[1] == CMDLINE, "actual kernel argv mismatch")
    one(rb"^" + TS + rb"Linux version 6\.18\.0(?:[ \t][^\n]*)?$", raw, "kernel version")
    stream1 = streams(raw, b"stdout")
    stream2 = streams(raw, b"stderr")
    must(stream1[0] < stream1[1] < stream2[0] < stream2[1], "stream ordering")
    payloads = (stream1[2], stream2[2])
    must(not any(LOADER_FAULT.search(b) for b in payloads), "loader error or abnormal exit")
    must(sum(b.splitlines().count(CLEAN_EXIT) for b in payloads) == 1, "clean unregister loader witness")
    markers = list(re.finditer(rb"(?m)^P63LC_[^\n]*$", raw))
    boot = rb"P63LC_BOOT id=" + RUN_ID + rb" release=6\.18\.0 cpus=0-5 busybox_sha256=" + BUSY
    boot += rb" loader_sha256=" + LOADER + rb" supervisor_sha256=" + HELPER
    owned = rb" pid=(" + DEC + rb") start_ticks=(" + DEC + rb") exe=/bin/scx_lockcoop"
    specs = [
        boot,
        rb"P63LC_GUEST_MOUNTS proc=/proc sysfs=/sys",
        rb"P63LC_STATE phase=before state=disabled ops=" + OPS + rb" seq=0 debug_locks=1",
        rb"P63LC_START_CHILD pid=(" + DEC + rb") count=1",
        rb"P63LC_STATE phase=attached1 state=enabled ops=lockcoop seq=1 debug_locks=1",
        rb"P63LC_OWNED phase=attached1" + owned,
        rb"P63LC_STATE phase=attached2 state=enabled ops=lockcoop seq=1 debug_locks=1",
        rb"P63LC_OWNED phase=attached2" + owned,
        rb"P63LC_SIGNAL pid=(" + DEC + rb") signal=SIGINT delivered=1",
        rb"P63LC_CHILD_EXIT pid=(" + DEC + rb") kind=exit code=0",
        rb"P63LC_STATE phase=after state=disabled ops=" + OPS + rb" seq=1 debug_locks=1",
        rb"P63LC_CLEANUP reaped=1",
        rb"P63LC_STREAM_BEGIN stream=stdout bytes=(0|[1-9][0-9]{0,5}) sha256=" + HEX,
        rb"P63LC_STREAM_END stream=stdout",
        rb"P63LC_STREAM_BEGIN stream=stderr bytes=(0|[1-9][0-9]{0,5}) sha256=" + HEX,
        rb"P63LC_STREAM_END stream=stderr",
        rb"P63LC_DONE id=" + RUN_ID + rb" supervisor_rc=0 unregister_witness=1",
        rb"P63LC_SHUTDOWN clean=1",
    ]
    must(len(markers) == len(specs), "marker cardinality or failure marker")
    exact = [re.fullmatch(rx, m[0]) for rx, m in zip(specs, markers)]
    must(all(exact), "marker order, status or identity")
    pid = exact[3][1]
    must(int(pid) > 1 and all(exact[i][1] == pid for i in (5,7,8,9)), "owned pid continuity")
    must(exact[5][2] == exact[7][2], "owned pid start time continuity")
    must([markers[i].start() for i in (12,13,14,15)] == [*stream1[:2],*stream2[:2]], "stream delimiter identity")
    enable = one(rb"^" + TS + rb'sched_ext: BPF scheduler "lockcoop" enabled$', raw, "kernel enable witness")
    disable = one(rb"^" + TS + rb'sched_ext: BPF scheduler "lockcoop" disabled \(unregistered from user space\)$', raw, "kernel detach witness")
    registrations = list(re.finditer(rb"(?m)^" + TS + rb'sched_ext: BPF scheduler "[^"\n]+" (?:enabled|disabled)[^\n]*$', raw))
    must([x.start() for x in registrations] == [enable.start(), disable.start()], "extra registration or fallback")
    must(cmd.start() < markers[0].start() < markers[2].start() < enable.start() <
         markers[7].start() < disable.start() < markers[16].start(), "kernel/guest witness relation")
    power = one(rb"^" + TS + rb"reboot: Power down$", raw, "missing or duplicate powerdown")
    must(markers[-1].start() < power.start() and trimline(raw).endswith(power[0]), "not a clean final powerdown")
    return {
        "status":"ordinary_lockcoop_lifecycle_serial_pass",
        "scope":"serial-only guest lifecycle; host exit/lease/provenance require separate verification",
        "host_exit_evaluated":False,"performance_claim":False,"observer_or_pi_claim":False,"whole_product_claim":False,
        "run_id":RUN_ID.decode(),"serial_bytes":len(data),"serial_sha256":digest(data).decode(),
        "crlf_pairs_normalized":data.count(b"\r\n"),"owned_pid":int(pid),"start_ticks":int(exact[5][2]),
        "marker_count":len(markers),"stdout_bytes":len(payloads[0]),"stderr_bytes":len(payloads[1]),
        "stdout_sha256":digest(payloads[0]).decode(),"stderr_sha256":digest(payloads[1]).decode(),
        "sched_ext_states":["disabled:0","enabled:1:lockcoop","enabled:1:lockcoop","disabled:1"],
        "clean_powerdown":True
    }

def load(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        must(stat.S_ISREG(s.st_mode) and 0 < s.st_size <= RAW_MAX, "serial type or size")
        b=f.read(RAW_MAX+1)
        a=os.fstat(f.fileno())
        must(a.st_size==s.st_size==len(b) and a.st_mtime_ns==s.st_mtime_ns, "serial changed during read")
        return b

def synthetic():
    lines=[
        b"[    0.000000] Linux version 6.18.0 synthetic",
        b"[    0.000000] Kernel command line: "+CMDLINE,
        b"P63LC_BOOT id="+RUN_ID+b" release=6.18.0 cpus=0-5 busybox_sha256="+BUSY+b" loader_sha256="+LOADER+b" supervisor_sha256="+HELPER,
        b"P63LC_GUEST_MOUNTS proc=/proc sysfs=/sys",
        b"P63LC_STATE phase=before state=disabled ops=unavailable seq=0 debug_locks=1",
        b"P63LC_START_CHILD pid=45 count=1",
        b'[    2.100000] sched_ext: BPF scheduler "lockcoop" enabled',
        b"P63LC_STATE phase=attached1 state=enabled ops=lockcoop seq=1 debug_locks=1",
        b"P63LC_OWNED phase=attached1 pid=45 start_ticks=200 exe=/bin/scx_lockcoop",
        b"P63LC_STATE phase=attached2 state=enabled ops=lockcoop seq=1 debug_locks=1",
        b"P63LC_OWNED phase=attached2 pid=45 start_ticks=200 exe=/bin/scx_lockcoop",
        b"P63LC_SIGNAL pid=45 signal=SIGINT delivered=1",
        b'[    2.900000] sched_ext: BPF scheduler "lockcoop" disabled (unregistered from user space)',
        b"P63LC_CHILD_EXIT pid=45 kind=exit code=0",
        b"P63LC_STATE phase=after state=disabled ops=unavailable seq=1 debug_locks=1",
        b"P63LC_CLEANUP reaped=1",
    ]
    def payload(n,v):
        return (b"P63LC_STREAM_BEGIN stream="+n+b" bytes="+str(len(v)).encode()+b" sha256="+digest(v)+
                b"\n"+v+b"\nP63LC_STREAM_END stream="+n+b"\n")
    def packet(a,b):
        return b"\n".join(lines)+b"\n"+payload(b"stdout",a)+payload(b"stderr",b)+b"\n".join([
            b"P63LC_DONE id="+RUN_ID+b" supervisor_rc=0 unregister_witness=1",
            b"P63LC_SHUTDOWN clean=1",b"[    3.100000] reboot: Power down",b""])
    normal=packet(b"scx_lockcoop scheduler attached.\n",CLEAN_EXIT+b"\n")
    for p in (normal,normal.replace(b"\n",b"\r\n"),packet(CLEAN_EXIT+b"\n",b"")):
        audit(p)
    reject={
        "wrong_guest":normal.replace(LOADER,b"f"*64),
        "wrong_argv":normal.replace(CMDLINE,CMDLINE+b" clocksource=hpet"),
        "pid_drift":normal.replace(b"attached2 pid=45",b"attached2 pid=46"),
        "birth_drift":normal.replace(b"attached2 pid=45 start_ticks=200",b"attached2 pid=45 start_ticks=201"),
        "lockdep_lost":normal.replace(b"lockcoop seq=1 debug_locks=1",b"lockcoop seq=1 debug_locks=0",1),
        "unexpected_seq":normal.replace(b"lockcoop seq=1",b"lockcoop seq=2",1),
        "ops_drift":normal.replace(b"ops=lockcoop",b"ops=not_lockcoop",1),
        "repeated_enable":normal.replace(lines[6],lines[6]+b"\n"+lines[6],1),
        "wrong_signal":normal.replace(b"signal=SIGINT",b"signal=SIGTERM"),
        "nonzero_exit":normal.replace(b"kind=exit code=0",b"kind=exit code=1"),
        "normal_exit_absent":packet(b"output\n",b""),
        "stream_tamper":normal.replace(b"scheduler attached",b"scheduler attached!"),
        "oversize":packet(b"a"*131073,CLEAN_EXIT+b"\n"),
        "missing_shutdown":normal.replace(b"reboot: Power down",b"reboot: Restarting system"),
        "kernel_warning":normal.replace(lines[12],lines[12]+b"\n[    2.910000] WARNING: CPU: 0",1),
        "abnormal_loader":packet(b"libbpf: failed to attach\n",CLEAN_EXIT+b"\n"),
        "fixture_forbidden":normal.replace(lines[4],lines[4]+b"\nP63TR_START legacy=1",1),
        "failure_marker":normal.replace(lines[15],lines[15]+b"\nP63LC_FAIL stage=terminal",1),
        "lone_cr":normal.replace(b"P63LC_BOOT",b"\rP63LC_BOOT",1),
        "missing_snapshot":normal.replace(lines[9]+b"\n",b"",1),
    }
    for name, p in reject.items():
        try:
            audit(p)
        except Rejected:
            continue
        raise AssertionError("accepted negative: "+name)
    return {"status":"synthetic_only_pass","positive_count":3,"negative_count":len(reject),"guest_executed":False}

def main():
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--synthetic",action="store_true")
    g.add_argument("--serial",type=pathlib.Path)
    a=ap.parse_args()
    try:
        out=synthetic() if a.synthetic else audit(load(a.serial))
    except (Rejected,OSError) as e:
        print(json.dumps({"status":"serial_rejected","reason":str(e)}))
        return 1
    print(json.dumps(out,sort_keys=True))
    return 0

if __name__=="__main__":
    sys.exit(main())
