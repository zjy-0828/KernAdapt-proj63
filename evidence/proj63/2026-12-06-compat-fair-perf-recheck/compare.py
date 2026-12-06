import csv,json,sys
from pathlib import Path
r,ev=map(Path,sys.argv[1:3])
formal=Path("evidence/proj63/2026-12-06-perf/measurement")
ind=r/"performance"
def rows(p): return list(csv.DictReader(p.open()))
def kk(t): return (t["kind"],t["mode"],t["metric"])
def measure(t):
    return (t["kind"],t["load"],{"rounds_per_s":"ops_s","max_ns":"maximum_ns"}.get(t["metric"],t["metric"]))
a,b=[{kk(t):t for t in rows(p)} for p in (r/"formal-perf-independent.csv",r/"performance-independent.csv")]
assert set(a)==set(b) and len(a)==40
for raw,expected in ((formal,a),(ind,b)):
    for row in rows(raw/"summary.csv"):
        if row["metric"]=="wall_ns": continue
        k=measure(row)
        for e,x in (("off","off_median"),("on","on_median"),("median_pair_pct","paired_pct_median"),("positive","on_greater")):
            assert abs(float(expected[k][e])-float(row[x]))<1e-7,(raw,k,e)
ma,mb=[json.loads((p/"run.json").read_text()) for p in (formal,ind)]
for key in ("images","blocks","accel","smp","host_cpus","append","runner_sha256","fixture_sha256"):
    assert ma[key]==mb[key],key
def timing(raw):
    starts=[]; ends=[]
    from datetime import datetime
    for p in sorted(raw.glob("[0-9][0-9]-*.json")):
        m=json.loads(p.read_text());start=datetime.fromisoformat(m["started_utc"]).timestamp()
        starts.append(start); ends.append(start+m["host_elapsed_s"])
    assert len(starts)==50
    assert len({p.read_bytes() for p in raw.glob("*.serial.txt")})==50
    return min(starts),max(ends)
at,bt=timing(formal),timing(ind)
assert at[1]<=bt[0]
with (ev/"paired-performance.csv").open("x",newline="") as out:
    writer=csv.writer(out)
    writer.writerow(["kind","load","metric","formal_off","formal_on","formal_paired_pct","formal_pairs_positive","independent_off","independent_on","independent_paired_pct","independent_pairs_positive"])
    for k in a:
        writer.writerow([*k,*[t[n] for t in (a[k],b[k]) for n in ("off","on","median_pair_pct","positive")]])
print("Two nonoverlapping 50-boot runs. Distinct serial of every boot within each run. Identical images, CPU settings, binaries, workload, runner and fixture hashes. Recomputed all 40 planned rows per batch. Nonoverlap gap, seconds:",round(bt[0]-at[1],3))
