"""Summarize task-scoped diagnostic evidence; this material is excluded from performance comparisons."""
from pathlib import Path
from collections import Counter
import csv,json,hashlib,re,sys

data,out=map(Path,sys.argv[1:])
out.mkdir(exist_ok=False)
boots=[]
groups=Counter()
for path in sorted(data.glob('*/serial.txt')):
    arm=path.parent.name.split('-')[-1]
    meta=json.loads((path.parent/"boot.json").read_text())
    kernels={"plain":"705034521b6a2a2fb696918c1e02b3e3b55596aa55438e42935398e580948d32",
             "pi":"07f9a0fdbd2a53a941fe010839e76487558c76bafa5a8b385ea8f68c241a4d5e"}
    assert meta["valid"] and meta["arm"]==arm and meta["tag"]==path.parent.name
    assert meta["image_sha256"]==kernels["plain" if arm in ("plain","coop") else "pi"]
    assert meta["initrd_sha256"]=="b69cfd9dd6153498a0cc8cd44035c15b85cf3be305dc8c0f97e05f31c197e31d"
    assert hashlib.sha256(path.read_bytes()).hexdigest()==meta["serial_sha256"]
    s=path.read_text().replace("\r","")
    s=re.sub(r"\[\s*\d+\.\d{6}\] clocksource:[^\n]*\n","",s)
    ids={}
    for phase,role,tgid,tid,born,exe in re.findall(r'^P63APP phase=(\w+) group=(\w+) tgid=(\d+) tid=(\d+) born=(\d+) exe=(\S+)',s,re.M):
        assert (role,exe) in (("server","/usr/sbin/mariadbd"),("client","/usr/bin/sysbench"))
        ids.setdefault(phase,{})[int(tid)]=(role,tgid,born)
    stable={i:v[0] for i,v in ids['before'].items() if ids['after'].get(i)==v}
    assert set(stable.values())=={'server','client'}
    start,end=[int(t) for t in re.findall(r'P63APP_CLOCK phase=(?:begin|end) ns=(\d+)',s)]
    assert end-start>=2_000_000_000
    captured=overrun=""
    if arm!="trace":
        assert s.count("P63FTRACE_PREARMED")==1 and "MUTEX_PI_STATUS" not in s
        fr=s.split("P63FTRACE_BEGIN\n")[1].split("P63FTRACE_END")[0]
        headline=re.search(r'entries-in-buffer/entries-written:\s*(\d+)/(\d+)',fr)
        assert headline and int(headline[1])==int(headline[2])
        logstats=s.split("P63FTRACE_END")[-1].split("P63DB_RAW_BEGIN")[0]
        overruns=[int(x) for x in re.findall(r'^overrun:\s*(\d+)',logstats,re.M)]
        assert len(overruns)==4 and sum(overruns)==0
        for column in ("commit overrun","dropped events"):
            entries=[int(x) for x in re.findall(r"^"+column+r":\s*(\d+)",logstats,re.M)]
            assert len(entries)==4 and not any(entries),column
        for line in fr.splitlines():
            if 'contention_' not in line:continue
            m=re.search(r'-(\d+)\s+\[\d+\].*?\s(\d+\.\d+):\s+contention_(begin|end):\s+(\S+)\s+\((.*?)\)',line)
            if not m:raise ValueError(line)
            tid,ts,kind,key,detail=m.groups();tid=int(tid)
            seconds,fraction=ts.split(".")
            ns=int(seconds)*1_000_000_000+int(fraction.ljust(9,"0"))
            if tid not in stable or not start<=ns<=end:continue
            groups[(arm,stable[tid],kind,detail)]+=1
        captured=int(headline[1])
        overrun=sum(overruns)
    else:
        assert s.count("MUTEX_PI_STATUS lost=0 map_failed=0")==1 and "P63FTRACE_BEGIN" not in s
    events=Counter()
    for line in s.splitlines():
        if not line.startswith("MUTEX_PI ns="):continue
        fields=dict(re.findall(r"(\w+)=(-?[0-9a-f]+)",line))
        ns=int(fields['ns'])
        if not start<=ns<=end:continue
        kind=int(fields['kind']);owners=stable.get(int(fields['owner']),"other")
        waiters=stable.get(int(fields['waiter']),"other")
        events[(kind,owners,waiters)]+=1
    for (kind,owner,waiter),n in events.items():
        groups[(arm,owner+"/"+waiter,"adapter","kind="+str(kind))]+=n
    boots.append(dict(arm=arm,instrument=("adapter" if arm=="trace" else "tracefs"),stable_server=sum(v=='server' for v in stable.values()),
            stable_client=sum(v=='client' for v in stable.values()),window_ns=end-start,
            captured=captured,overrun=overrun,
            server_begins=sum(n for (a,r,k,_),n in groups.items() if (a,r,k)==(arm,"server","begin")),
            client_begins=sum(n for (a,r,k,_),n in groups.items() if (a,r,k)==(arm,"client","begin")),
            same_task_wait=sum(n for (k,o,w),n in events.items() if k==1 and w!="other"),
            wait_target_server=sum(n for (k,o,w),n in events.items() if k==1 and o=="server"),
            target_slice=sum(n for (k,o,w),n in events.items() if k==8 and o!="other"),
            target_donation=sum(n for (k,o,w),n in events.items() if k==2 and o!="other"),
            serial_sha256=meta["serial_sha256"]))
    if arm=="trace":
        for key in ("server_begins","client_begins"):boots[-1][key]=""
    else:
        for key in ("same_task_wait","wait_target_server","target_slice","target_donation"):boots[-1][key]=""
assert len(boots)==5 and {r["arm"] for r in boots}=={"plain","coop","pi","both","trace"}
with (out/"boots.csv").open("x") as f:
    w=csv.DictWriter(f,boots[0].keys(),lineterminator="\n");w.writeheader();w.writerows(boots)
with (out/"events.csv").open("x") as f:
    w=csv.writer(f,lineterminator="\n");w.writerow(("arm","stable_role","event","kernel_detail","count"))
    for k,n in sorted(groups.items()):w.writerow((*k,n))
