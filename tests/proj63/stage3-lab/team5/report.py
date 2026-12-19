#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render a validated 24-boot matrix as descriptive Markdown. No launches."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median


def need(cond, why):
    if not cond:
        raise ValueError(why)


def tab(*items):
    print("| " + " | ".join(map(str, items)) + " |")


def header(*names):
    print()
    tab(*names)
    tab(*(["---"] * len(names)))


def q(v, p):
    return sorted(v)[(len(v)*p+99)//100-1]


def describe(v):
    return (f"{median(v):+.2f}%", f"{q(v,25):+.2f}% 至 {q(v,75):+.2f}%",
            f"{min(v):+.2f}% 至 {max(v):+.2f}%", f"{sum(x<0 for x in v)}/{len(v)}")


def audit_h(r):
    p = Path(r["path"])/"serial.log"
    data = p.read_bytes()
    need(hashlib.sha256(data).hexdigest()==r["serial_sha256"], str(p))
    raw = {k:[] for k in r["fixed"]}
    for line in data.decode().splitlines():
        if "KA_PRESSURE H " not in line:
            continue
        idx,seq,gate,req,got,*_ = line.split("KA_PRESSURE H ",1)[1].split()
        need(int(seq)==len(raw[idx]) and int(got)>=int(req), "bad H")
        raw[idx].append(int(got)-int(req))
    for k, samples in raw.items():
        need(len(samples)==1024 and q(samples,99)==r["fixed"][k]["p99_ns"], "P99 did not replicate")
    return sum(map(len,raw.values()))


def render(matrix):
    d = json.loads(matrix.read_text())
    runs = d["runs"]
    need(d["externally_bound"] and len(runs)==24, "only complete bound matrices")
    order = "NWRWRNRNWNRWRWNWNR"
    need("".join(r["arm"] for r in runs)==order+"R"*6 and
         [r["mode"] for r in runs]==[3]*18+[2]*6, "predeclared order")
    blocks = [{r["arm"]:r for r in runs[i:i+3]} for i in range(0,18,3)]
    n = sum(map(audit_h,runs))
    need(n==116736, "incomplete raw H")
    clocks = sorted({",".join(r["clock"]) or "缺测" for r in runs})
    print("# 普通 rwsem 的进展与代价")
    print(f"\nWSL2 KVM 六 vCPU。原窗六个区组按三臂六种排列各跑一次。R 追加六靴只纳入扩展描述。"
          f"共复算 {n:,} 个 H 请求。每靴每组 1,024 次，P99 取排序第 1,014 项。"
          f"时钟切换记录为 {'、'.join(clocks)}。有不稳定标记的启动 {sum(r['unstable'] for r in runs)}/24，"
          f"RT 节流日志 {sum(r['rt_throttle_messages'] for r in runs)} 条。"
          f"客体 RT runtime/period 为 {runs[0]['rt_runtime_us']}/{runs[0]['rt_period_us']} µs。"
          "计时仅作描述。N 为同一候选全关，W 为写者 PI 与动态进展，R 再开两个读者槽。")
    print("\n## 同区组变化")
    print("\n每区组取前臂除以后臂再减 1。四分位按六个比值取最近秩。下降列按数值方向统计。"
          "吞吐下降代表退化，延时下降代表缩短。")
    header("指标","比较","中位","Q1 至 Q3","最小至最大","下降")
    metrics = [("单读吞吐",lambda r:r["solo"]["read_ops_s"]),
               ("单写吞吐",lambda r:r["solo"]["write_ops_s"])]
    for c in "01234":
        metrics += [(f"H{c} 等待 P99",lambda r,c=c:r["fixed"][c]["p99_ns"]),
                    (f"H{c} 至最后端点 P99",lambda r,c=c:r["fixed"][c]["gate_to_last_measured_endpoint_p99_ns"])]
    for c in ("1","4"):
        metrics += [(f"窗{c} 高优写者服务数",lambda r,c=c:r["windows"][c]["roles"]["W0"]["service"]),
                    (f"窗{c} 高优写者 P99",lambda r,c=c:r["windows"][c]["roles"]["W0"]["issued_p99_ns"])]
    for metric, value in metrics:
        for a,b in (("R","W"),("R","N"),("W","N")):
            if any(value(block[b])==0 for block in blocks):
                tab(metric,a+"/"+b,"分母含零","—","—","—")
                continue
            v=[100*(value(t[a])/value(t[b])-1) for t in blocks]
            tab(metric,a+"/"+b,*describe(v))
    print("\n## 窗口与排空")
    print("\n每行给出每靴 W2 服务数的最小值和中位数。W2 截止未决指最后一次请求到窗口截止还未获锁。"
          "可见与完整两列为最长等待，后者含排空。续等从截止至未决请求获锁，重取为排空后同一任务再次发起。"
          "高优 W0 一列取逐靴角色 P99 的中位数。所有时间列单位为 ms。压测角色仅有摘要，无法独立重排全部角色请求。")
    header("窗","臂","W2 最小","W2 中位","零服务","未决","可见","完整","超 60 ms","续等最久","重取最久","W0 P99","读者零窗")
    def ms(x):
        return "—" if x is None else f"{x/1e6:.6f}"
    for c in range(12):
        for a in "NWR":
            r=d["summaries"][a]["windows"][str(c)]
            tab(c,a,r["W2_services_min"],r["W2_services_median"],f"{r['W2_zero']}/{r['boots']}",
                r["W2_pending"],ms(r["W2_peak_visible_ns"]),ms(r["W2_peak_full_ns"]),r["W2_above_60ms"],
                ms(r["W2_max_recovery_ns"]),ms(r["W2_max_retry_ns"]),ms(r["W0_p99_median_ns"]),
                f"{r['reader_zero']}/{r['reader_windows']}")
    print("\n## 目标核对")
    for c in ("1","4"):
        r=d["summaries"]["R"]["windows"][c]
        ok="达到" if r["W2_zero_target_met"] else "未达到"
        print(f"\n- R 窗 {c} 零服务 {r['W2_zero']}/{r['boots']}，{ok}零窗目标。"
              f"完整等待超过 60 ms 的窗口有 {r['W2_above_60ms']}/{r['boots']}。")
    for base in "WN":
        x=d["paired"]["R_vs_"+base]["case_0"]
        ok="达到" if x["reduction_at_least_30pct"] else "未达到"
        print(f"\n- R 相对 {base} 的 H0 等待 P99 配对中位变化 {x['p99_ns_change_pct']:+.2f}%，{ok}下降 30% 的目标。")
    print("\n结果仅覆盖本批内建夹具。零窗口未出现不能证明无饥饿，连续压力没有输出逐次排队、授予与超时回收时戳。"
          "结论不覆盖 LockCoop 在线动作、数据库或裸机。")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("matrix",type=Path)
    render(p.parse_args().matrix)
