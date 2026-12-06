"""Boot-level reduction of raw ordinary rwsem reader PI timing records."""
import csv
from bisect import bisect_left, bisect_right
import math
import re
import statistics as st
from collections import defaultdict

def check(ok,why):
    if not ok: raise ValueError(why)

def nearest(values,percent):
    if not values: return None
    return sorted(values)[math.ceil(len(values)*percent/100)-1]

def save_csv(path,rows):
    if not rows: return
    with path.open("w",newline="") as stream:
        w=csv.DictWriter(stream,fieldnames=rows[0]);w.writeheader();w.writerows(rows)

def wait_metrics(waits):
    return dict(p50_wait_ns=nearest(waits,50),p95_wait_ns=nearest(waits,95),
                p99_wait_ns=nearest(waits,99),max_wait_ns=max(waits) if waits else None)

def writer_window(requests,begin,end):
    """One serial writer. Censor at the common end without hiding later drain."""
    requested=[r for r in requests if begin<=r["request_ns"]<end]
    acquired=[r for r in requested if r["acquire_ns"] is not None and r["acquire_ns"]<end]
    completed=[r for r in requested if r["release_ns"] is not None and r["release_ns"]<end]
    waits=[r["acquire_ns"]-r["request_ns"] for r in requested if r["acquire_ns"] is not None]
    completions=[r["release_ns"] for r in completed]
    boundaries=[begin,*completions,end]
    gaps=[b-a for a,b in zip(boundaries,boundaries[1:])]
    mid=(begin+end)//2
    return dict(requests_by_cut=len(requested),acquisitions_by_cut=len(acquired),completions_by_cut=len(completed),
        waiting_at_cut=len(requested)-len(acquired),acquired_not_returned_at_cut=len(acquired)-len(completed),
        unfinished_at_cut=len(requested)-len(completed),completed_after_cut=sum(r["release_ns"] is not None and r["release_ns"]>=end for r in requested),
        not_acquired_by_drain=sum(r["acquire_ns"] is None for r in requested),completed_first_half=sum(t<mid for t in completions),
        completed_second_half=sum(t>=mid for t in completions),max_no_completion_gap_ns=max(gaps),
        no_completion_gaps_over_50ms=sum(t>50_000_000 for t in gaps),drain_cohort_waits_over_50ms=sum(t>50_000_000 for t in waits),
        waits_over_50ms_before_cut=sum(min(end,r["acquire_ns"] if r["acquire_ns"] is not None else end)-r["request_ns"]>50_000_000 for r in requested),
        max_age_pending_at_cut_ns=max((end-r["request_ns"] for r in requested if r["acquire_ns"] is None or r["acquire_ns"]>=end),default=0),
        **wait_metrics(waits))

def summarize(out,data,manifest):
    tables=defaultdict(list)
    for rec,payload in data:
        for key,rows in payload.items():
            tables[key].extend(dict(boot=rec["stem"],block=rec["block"],arm=rec["arm"],**r) for r in rows)
    for key,rows in tables.items():
        save_csv(out/(key+".csv"),rows)
    # Each row is one metric from one cold boot. Ratios are formed within the
    # order-balanced block, never between pooled requests.
    grouped=defaultdict(dict)
    for row in tables["metrics"]:
        key=(row["case"],row["scope"],row["metric"])
        grouped[key][row["block"],row["arm"]]=row["value"]
    pairs=[]; contrasts=[]; by_arm=[]
    for key,values in grouped.items():
        case,scope,metric=key
        for arm in ("native","off","on"):
            xs=[v for (b,a),v in values.items() if a==arm and v is not None]
            if xs:by_arm.append(dict(case=case,scope=scope,metric=metric,arm=arm,n=len(xs),median=st.median(xs),minimum=min(xs),q25=nearest(xs,25),q75=nearest(xs,75),maximum=max(xs)))
        for old,new in (("off","on"),("native","off"),("native","on")):
            xx=[];yy=[];changes=[];absolute=[]
            for b in range(1,manifest["blocks"]+1):
                x=values.get((b,old)); y=values.get((b,new)); pct=None
                if x is not None and y is not None:
                    xx.append(x);yy.append(y);absolute.append(y-x)
                    if x!=0:
                        pct=100*(y/x-1);changes.append(pct)
                pairs.append(dict(case=case,scope=scope,metric=metric,block=b,from_arm=old,to_arm=new,before=x,after=y,delta=(None if x is None or y is None else y-x),delta_pct=pct))
            contrasts.append(dict(case=case,scope=scope,metric=metric,from_arm=old,to_arm=new,paired_n=len(xx),ratio_n=len(changes),
                before_median=st.median(xx) if xx else None,after_median=st.median(yy) if yy else None,
                paired_abs_median=st.median(absolute) if absolute else None,
                paired_pct_median=st.median(changes) if changes else None,
                paired_pct_q25=nearest(changes,25),paired_pct_q75=nearest(changes,75),
                paired_pct_min=min(changes) if changes else None,paired_pct_max=max(changes) if changes else None,
                positive=sum(v>0 for v in absolute),negative=sum(v<0 for v in absolute),unchanged=sum(v==0 for v in absolute)))
    save_csv(out/"by-arm.csv",by_arm);save_csv(out/"paired-blocks.csv",pairs);save_csv(out/"contrasts.csv",contrasts)

PROTOCOL = dict(serial_schema="P63AP v2", case_order=["solo read", "solo write", "latency", "equal", "mixed", "equal_paced", "mixed_paced"],
    solo=dict(warmup_batches=1,batches=16,operations=2048,work_steps=16,
              throughput="sum operations / sum elapsed batch seconds"),
    latency=dict(warmups=8,samples=1024,gate="two readers hold before common release",
                 roles=["R0 FIFO10 CPU1", "R1 FIFO15 CPU2", "H FIFO80 CPU3", "M FIFO45 CPU1"],
                 work_steps=dict(reader=8192,writer=64,medium=48000),
                 wait="writer request timestamp to down_write return, including scheduling",
                 percentile="nearest rank ceil(0.99*n), rank 1014 of 1024; no boot pooling"),
    fairness=dict(duration_ns=250000000,bins=8,gap_threshold_ns=50000000,
                  time_window="[start,cut); drain retained separately",paced_minimum_recovery_ns=200000,
                  read_attempts="excludes primed prewindow read; RA timestamps next down_read entry and return",
                  writer_overlap="sampled half-open request-to-acquire intervals overlapping other writers in same window; no kernel queue inference",
                  readers="FIFO30 CPU1/2",writers="FIFO50/50/50 or 60/50/40 CPU3/4/5",
                  work_steps=dict(reader=2048,writer=512),
                  gap="per-writer unlock-return gaps incl start and cut; includes work and time before request",
                  wait="waits of in-window request cohort through drain, including completions after cut"),
    design="sequential fresh QEMU TCG, six distinct WSL cores as a process affinity mask; fixed repeated six permutations",
    summary="boot-level metrics, within-block paired absolute and percentage change (zero denominator excluded), median, Q25, Q75, range and direction counts")
MOD=1<<32

def coefficients(n):
    a,b=1,0
    mul,inc=1664525,1013904223
    while n:
        if n&1: a,b=a*mul%MOD,(b*mul+inc)%MOD
        mul,inc=mul*mul%MOD,(mul+1)*inc%MOD
        n//=2
    return a,b

COEFF={n:coefficients(n) for n in (16,64,512,2048,8192,48000)}
def checksum(seed,n,count=1):
    a,b=COEFF[n]
    return ((seed*count+count*(count-1)//2)*a+count*b)%MOD

def bins(records,keyset,label):
    check(len(records)==len(keyset) and set(records)==keyset,label)
    return records

def decode(s,m,rec):
    arm=rec["arm"]
    launch=m["run_id"]+"-"+rec["stem"]
    interval=s[s.index("P63AP_BOOT "):s.index("P63AP_END id=")]
    check(all(c=="hpet" for c in re.findall(r"clocksource: Switched to clocksource (\S+)",interval)),"clocksource changed during measurement")
    lines=[t.strip() for t in s.splitlines()]
    # printk timestamps precede measured rows on some kernels.
    lines=[re.sub(r"^\[\s*[0-9.]+\]\s*","",t) for t in lines]
    lines=[t for t in lines if t.startswith(("P63AP","P63_POWEROFF"))]
    boot=f"P63AP_BOOT id={launch} release={m['images'][arm]['release']} online=0-5 clock=hpet rt=-1 period=1000000"
    check(lines[:2]==[boot,"P63AP CONFIG "+{"native":"0 0","off":"1 0","on":"1 1"}[arm]],"initial watchdog, affinity, clock, RT bandwidth or arm")
    check(lines[-3:]==["P63AP_DONE",f"P63AP_END id={launch} clock=hpet","P63_POWEROFF"],"final clock or end identity")
    records=defaultdict(dict)
    schema={"S":(2,6),"L":(1,10),"LR":(2,8),"F":(1,4),"FW":(3,8),"FN":(2,3),"FR":(3,8),"RA":(2,9)}
    for line in lines[2:-3]:
        tag,*fields=line.split()
        check(tag=="P63AP" and fields and fields[0] in schema,"unknown record "+line[:80])
        kind,*vals=fields
        keys,width=schema[kind]
        check(len(vals)==width,"record width "+line[:100])
        vals=[v if j==0 and kind in ("S","F","FW","FN","FR","RA") else int(v) for j,v in enumerate(vals)]
        key=tuple(vals[:keys])
        check(key not in records[kind],"duplicate "+str((kind,key)))
        records[kind][key]=vals[keys:]
    solo=bins(records["S"],{(k,i) for k in ("read","write") for i in range(16)},"solo identity")
    samples=bins(records["L"],{(i,) for i in range(1024)},"latency sample identity")
    readers=bins(records["LR"],{(i,r) for i in range(1024) for r in range(2)},"latency reader identity")
    cases=("equal","mixed","equal_paced","mixed_paced")
    F=bins(records["F"],{(c,) for c in cases},"fairness windows")
    FN=bins(records["FN"],{(c,w) for c in cases for w in range(3)},"writer counts")
    FR=bins(records["FR"],{(c,r,b) for c in cases for r in range(2) for b in range(8)},"reader bins")
    RA=bins(records["RA"],{(c,r) for c in cases for r in range(2)},"reader request identity")
    values=defaultdict(list)
    def metrics(case,scope,items):
        values["metrics"].extend(dict(case=case,scope=scope,metric=k,value=v) for k,v in items.items())
    prev=0
    for k in ("read","write"):
        total=0
        for i in range(16):
            start,end,ops,cs=solo[k,i]
            check(prev<=start<end and ops==2048 and cs==checksum(0,16,ops),"solo clock / work "+str((k,i)))
            prev=end;total+=end-start
            values["solo_raw"].append(dict(case=k,index=i,start_ns=start,end_ns=end,operations=ops,checksum=cs))
        metrics("solo",k,dict(operations_per_second=32768e9/total,ns_per_operation=total/32768))
    waits=[];live_counts=[0,0,0];boosts=[0,0];mid_overlap=0
    for i in range(1024):
        gate,req,got,rel,live,h,mb,me,ms=samples[i,]
        check(prev<=gate<=req<=got<=rel and gate<=mb<me and live in (0,1,2),"latency clock "+str(i))
        check(h==checksum(i,64) and ms==checksum(i,48000),"H/M work "+str(i))
        last_pre=0;last_return=0
        pre_active=0;previous_held=prev
        for r in range(2):
            held,work,pre,post,prio,rs=readers[i,r]
            check(previous_held<=held<=gate<=work<pre<=post and pre<=got,"reader ordering "+str((i,r)))
            previous_held=held;pre_active+=pre>req
            base=(89,84)[r]
            check(prio in ((base,19) if arm=="on" else (base,)) and rs==checksum(i*2+r,8192),"reader priority/work "+str((i,r,prio)))
            boosts[r]+=int(prio<base)
            last_pre=max(last_pre,pre);last_return=max(last_return,post)
            values["latency_readers"].append(dict(index=i,reader=r,held_ns=held,work_ns=work,pre_unlock_ns=pre,unlock_return_ns=post,effective_prio=prio,checksum=rs))
        check(live>=pre_active,"impossible active-reader count at request "+str(i))
        gap=max(0,min(got,me)-max(req,mb));mid_overlap+=gap>0
        values["latency_raw"].append(dict(index=i,gate_ns=gate,request_ns=req,acquire_ns=got,unlock_return_ns=rel,live_before_request=live,writer_checksum=h,mid_start_ns=mb,mid_end_ns=me,mid_checksum=ms,mid_wait_overlap_ns=gap,last_reader_pre_unlock_ns=last_pre,wait_ns=got-req))
        waits.append(got-req);live_counts[live]+=1;prev=max(rel,last_return,me)
    metrics("latency","writer",dict(**wait_metrics(waits),live_0=live_counts[0],live_1=live_counts[1],live_2=live_counts[2],mid_overlapping=mid_overlap,r0_preunlock_boost=boosts[0],r1_preunlock_boost=boosts[1]))
    all_fw=records["FW"]
    check(all(0<=n<=32768 for n, in FN.values()),"writer sample cap")
    expected={(case,w,i) for (case,w),(n,) in FN.items() for i in range(n)}
    bins(all_fw,expected,"every writer attempt, including drain")
    for case in cases:
        start,cut,drain=F[case,]
        check(prev<=start and cut-start==250000000 and cut<=drain,"fairness clock "+case)
        prev=drain
        values["fair_windows"].append(dict(case=case,start_ns=start,cut_ns=cut,drain_ns=drain))
        threads=[]
        for w in range(3):
            n,=FN[case,w];check(n>=0,"negative attempts")
            records_w=[];last=start
            for i in range(n):
                req,got,rel,live,cs=all_fw[case,w,i]
                check(req<cut and last<=req<=got<=rel<=drain and live in (0,1,2),"fair writer clock or concurrency "+str((case,w,i)))
                if i and case.endswith("_paced"):
                    check(req-last>=200000,"minimum paced writer recovery")
                check(cs==checksum(i+w,512),"fair writer work")
                last=rel
                rr=dict(case=case,writer=w,index=i,request_ns=req,acquire_ns=got,release_ns=rel,live_before_request=live,checksum=cs)
                records_w.append(rr);values["fair_writer_samples"].append(rr)
            threads.append(records_w)
        total=0
        for w,rows in enumerate(threads):
            items=writer_window(rows,start,cut)
            others=sorted(x["acquire_ns"] for j,thread in enumerate(threads) if j!=w for x in thread)
            passes=[bisect_left(others,min(cut,r["acquire_ns"]))-bisect_right(others,r["request_ns"]) for r in rows if r["request_ns"]<min(cut,r["acquire_ns"])]
            starts=sorted(x["request_ns"] for j,thread in enumerate(threads) if j!=w for x in thread if x["request_ns"]<x["acquire_ns"])
            ends=sorted(x["acquire_ns"] for j,thread in enumerate(threads) if j!=w for x in thread if x["request_ns"]<x["acquire_ns"])
            overlaps=[bisect_left(starts,min(cut,r["acquire_ns"]))-bisect_right(ends,r["request_ns"]) for r in rows if r["request_ns"]<min(cut,r["acquire_ns"])]
            items["requests_overlapping_peer_wait"]=sum(v>0 for v in overlaps)
            items["max_overlapping_peer_waits_per_request"]=max(overlaps,default=0)
            items["max_peer_acquires_during_sampled_wait"]=max(passes,default=0)
            items["requests_with_peer_acquire_while_waiting"]=sum(v>0 for v in passes)
            items["requests_observing_live_readers"]=sum(r["live_before_request"]>0 for r in rows)
            items["requests_observing_two_readers"]=sum(r["live_before_request"]==2 for r in rows)
            items["drain_attempts_total"]=len(rows)
            items["attempts_after_cut"]=sum(r["request_ns"]>=cut for r in rows)
            metrics(case,"W"+str(w),items)
            values["fair_writers"].append(dict(case=case,writer=w,**items))
            total+=items["completions_by_cut"]
        metrics(case,"all_writers",dict(window_completions=total,operations_per_second=4*total))
        for r in range(2):
            done=overlaps=0;counts=[]
            for b in range(8):
                n,overlap,first,last,cs=FR[case,r,b]
                lo=start+b*(cut-start)//8;hi=start+(b+1)*(cut-start)//8
                check(n>=0 and 0<=overlap<=n and ((n==0 and first==last==0) or (n>0 and lo<=first<=last<hi)),"reader bins "+str((case,r,b,first,last,lo,hi)))
                check(cs==checksum(done+r,2048,n),"fair reader work "+str((case,r,b)))
                done+=n;overlaps+=overlap;counts.append(n)
                values["fair_readers"].append(dict(case=case,reader=r,bin=b,count=n,overlap=overlap,first_ns=first,last_ns=last,checksum=cs))
            prime,attempts,before,after,first,last,late=RA[case,r]
            check(start<=prime<=drain and attempts==before+after and before>=0 and after in (0,1),"reader attempts / grants "+str((case,r)))
            check((attempts==0 and first==last==0) or (attempts>0 and prime<=first<=last<cut),"reader request times")
            check((after==0 and late==0) or (after==1 and cut<=late<=drain),"reader late grant time")
            check(done==before+int(prime<cut),"reader work vs actual grants")
            if prime<cut:
                b=(prime-start)//((cut-start)//8)
                check(FR[case,r,b][2]==prime,"first reader sample must include pre-held reader")
            ra=dict(prime_ns=prime,requests=attempts,acquisitions_by_cut=before,waiting_at_cut=after,acquisitions_after_cut=after,first_request_ns=first,last_request_ns=last,late_acquire_ns=late,late_wait_ns=late-last if after else 0,pending_age_at_cut_ns=cut-last if after else 0)
            values["fair_reader_requests"].append(dict(case=case,reader=r,**ra))
            metrics(case,"R"+str(r),dict(requests=attempts,acquisitions_by_cut=before,waiting_at_cut=after,pending_age_at_cut_ns=ra["pending_age_at_cut_ns"],window_observed=done,overlap_observed=overlaps,empty_bins=counts.count(0),first_half_observed=sum(counts[:4]),second_half_observed=sum(counts[4:])))
    return values
