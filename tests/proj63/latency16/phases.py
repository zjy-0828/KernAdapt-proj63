#!/usr/bin/env python3
"""Stream p63bench v3 57Q captures by boot and case. No guest access."""
import argparse
from array import array
from collections import Counter, defaultdict, namedtuple
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import re

from stats import COLUMNS, EXTRA, EXTENDED, NAMES, rank

Row = namedtuple("Row", COLUMNS + EXTRA)
SOLO = {0, 5, 13, 21}
DUAL = {9, 12, 17, 20, 24, 25, 26, 27}
WITH_X = {2, 3, 10, 18, 28, 29, 30, 31}
BOTH_M = {12, 20}
ONE_M = {1, 11, 19, 22}
BEGIN = re.compile(r'P63BEGIN n=(\d+) u=(\d+) warm=(\d+) mask=(\w+) '
                   r'short=(\d+) long=(\d+) med=(\d+) pi=([01]{5})')

NOTES = """# 57Q 分段统计

cases.csv 每行对应一靴的一个场景及工作量。事件列为出现该事件的保留请求数。
phases.csv 是同组各指标的最近秩分位数。tails.csv 按 H 总等待选第 99 百分位和
最大值所在的原始请求，时间相同时按 seq 递增排序。空白表示不适用，零保留原义。
warm 只用于序列核对，未参与统计。各靴独立，未按命中、超时或时钟分辨率筛样。

- ns 为客体单调时钟纳秒。h_wait 是 got − attempt 原值，包含请求时间戳发布。
  h_done 从 H 请求到 H 释放后采样。x_wait 从 X 请求到 X 获取。
  x_done 从 X 请求到 X 释放后采样，chain 场景包括释放 bridge。
  both_done_from_first 从两者最早请求到两者较晚完成，both_done_from_h 从 H 请求起算。
  X 先后按时间戳严格比较，平局另计。chain 的 X 等 primary，H 等 bridge。
  尝试先后无法证明实际进队先后。采样完成顺序也不等于锁转移顺序。
- critical_l 是 end 最晚的读者或持有者编号，相同取 L0。ready 从 H 请求到该 L 的 start，
  work 从 start 到 end，handoff 从 end 到 H got，包含解锁、竞争者、唤醒与调度。
  got_minus_release 为相对该 L 解锁返回后时间戳的有符号差，可能为负。
  got_minus_all_releases 相对两位 L 中最后一个解锁返回采样，两者可能不同。
  all_recorded_from_h 从 H 尝试到所有实测角色的最后端点，含 M 最后工作、L 和 X
  解锁返回及 H 完成。L 的解锁后采样可能因抢占推迟。未记录协调者和服务线程的结束时间。
  各分位数独立，不能相加或用来修正总等待。
- overlap 是半开墙钟时间窗交集长度，含抢占与停顿，不证明同时执行指令。
  H 窗口为请求至获取，L 工作窗口为 start 至 end，L 持有观测窗口为 held 至 end，
  M 窗口为 mstart 至 mend。同核由记录的客体 CPU 编号核对。M 的 start_from_h
  和 done_from_h 均从 H 的请求时间戳起算，包含解除等待及干扰。
- nv、niv 是自愿和非自愿切换次数增量，delay 为 sched_info.run_delay 增量。
  H 采样覆盖请求前至释放后，L 覆盖获取前至释放后。不能把增量视为等待窗内的精确阻塞，
  零也不能排除中断或宿主停顿。X、M 没有切换计数。prio 为内核优先级，数值越小越高。
  提升和恢复仅核对单点采样及启动日志的 FIFO 基准，不能独立证明 PI 或永久恢复。
- 结果只做描述性拆解，时钟、负载及正式配对验收沿用原协议和独立核验。
"""


def overlap(a, b, c, d):
    return max(0, min(b, d) - max(a, c))


def metrics(r, base, extra_medium=False):
    if not 0 < r.attempt <= r.got <= r.hdone:
        raise ValueError("invalid H endpoints")
    v = dict(h_wait_ns=r.got-r.attempt, h_done_ns=r.hdone-r.attempt,
             h_release_ns=r.hdone-r.got, h_nv=r.hnv, h_niv=r.hniv,
             h_delay_ns=r.hdelay, h_restore=r.hrestore)
    events = dict(h_restored=r.hrestore == base[5], h_nv_any=r.hnv > 0,
                  h_niv_any=r.hniv > 0, h_cpu_changed=r.hcpu != r.aftercpu)
    if r.id in SOLO:
        return v, events

    count = 2 if r.id in DUAL else 1
    last_release = max(r.l0_released, r.l1_released)
    m_end = max(r.mend0, r.mend1)
    v["got_minus_all_releases_ns"] = r.got-last_release
    v["all_recorded_from_h_ns"] = max(last_release, r.hdone, r.xdrop, m_end)-r.attempt
    if m_end:
        v["last_m_from_h_ns"] = m_end-r.attempt
        events["last_m_after_h"] = m_end > r.got
    last = int(count == 2 and r.l1_end > r.l0_end)
    v["critical_l"] = last
    for i in range(count):
        key = f"l{i}_"
        held, start, end, release, cpu, prio, restore, _ = r[8+i*8:16+i*8]
        if not 0 < held <= r.attempt <= start <= end <= release:
            raise ValueError(f"invalid L{i} endpoints")
        nv, niv = r[44+i], r[46+i]
        v.update({key+"ready_ns": start-r.attempt, key+"work_ns": end-start,
                  key+"unlock_ns": release-end, key+"nv": nv, key+"niv": niv,
                  key+"delay_ns": r[48+i], key+"prio": prio, key+"restore": restore})
        events.update({key+"restored": restore == base[i], key+"boosted": prio < base[i],
                       key+"nv_any": nv > 0, key+"niv_any": niv > 0})
        if i == last:
            v.update(ready_ns=start-r.attempt, work_ns=end-start, handoff_ns=r.got-end,
                     got_minus_release_ns=r.got-release)
            events["got_before_release_sample"] = r.got < release
        if (r.id in BOTH_M or r.id in ONE_M or (extra_medium and r.id in (2, 3, 10, 18, 30, 31)) or
                (24 <= r.id <= 27 and i == (r.id & 1))):
            a, b = r[29+i], r[31+i]
            if not 0 < a <= b or r[35+i] != cpu:
                raise ValueError(f"invalid M{i} endpoints or placement")
            key = f"m{i}_"
            v[key+"work_ns"] = b-a
            v[key+"start_from_h_ns"] = a-r.attempt
            v[key+"done_from_h_ns"] = b-r.attempt
            for label, lo, hi in (("l_work", start, end), ("l_held", held, end),
                                  ("h_wait", r.attempt, r.got)):
                span = overlap(a, b, lo, hi)
                v[key+label+"_overlap_ns"] = span
                events[key+label+"_overlap"] = span > 0
    if count == 2:
        span = overlap(r.l0_start, r.l0_end, r.l1_start, r.l1_end)
        v.update(l_work_overlap_ns=span, l1_start_minus_l0_end_ns=r.l1_start-r.l0_end)
        events.update(l_work_overlap=span > 0, l0_before_l1=r.l0_end <= r.l1_start,
                      l1_before_l0=r.l1_end <= r.l0_start)
    if r.id in WITH_X:
        if not 0 < r.xtry <= r.xgot <= r.xdrop:
            raise ValueError("invalid X endpoints")
        finish = max(r.hdone, r.xdrop)
        v.update(x_wait_ns=r.xgot-r.xtry, x_done_ns=r.xdrop-r.xtry,
                 x_got_to_drop_ns=r.xdrop-r.xgot, x_lead_ns=r.attempt-r.xtry,
                 x_got_minus_h_got_ns=r.xgot-r.got, x_drop_minus_h_done_ns=r.xdrop-r.hdone,
                 both_done_from_first_ns=finish-min(r.attempt, r.xtry),
                 both_done_from_h_ns=finish-r.attempt, x_prio=r.xprio, x_restore=r.xrestore)
        if r.id == 3:
            v.update(chain_first_handoff_ns=r.xgot-r.l0_end,
                     chain_got_after_x_ns=r.got-r.xdrop)
        events.update(x_restored=r.xrestore == base[2], x_boosted=r.xprio < base[2],
                      x_same_object=r.xobj == r.obj)
        for label, x, h in (("attempt", r.xtry, r.attempt), ("got", r.xgot, r.got),
                            ("done", r.xdrop, r.hdone)):
            events.update({f"x_{label}_first": x < h, f"h_{label}_first": h < x,
                           f"{label}_tie": h == x})
    return v, events


def analyze_boot(path):
    meta = json.loads((path/"result.json").read_text())
    raw = path/"rows.bin"
    if not (meta["ok"] and not meta.get("self_test") and meta["stride"] == EXTENDED.size
            and raw.stat().st_size == meta["rows"]*EXTENDED.size == meta["bytes"]):
        raise ValueError("incomplete 57Q capture")
    log = (path/"serial.log").read_text()
    extra_medium = 'P63XM extra=2,3,10,18,30,31 writers=28,29,30,31 cpu=1 fifo=40' in log
    (params,) = BEGIN.findall(log)
    n, u, warm, mask, short, long, med, pi = params
    warm = int(warm)
    base = {int(i): 99-int(fifo) for i, fifo in re.findall(
        r'P63ACT role=(\d+) pid=\d+ cpu=\d+ fifo=(\d+)', log)}
    if set(base) != set(range(6)):
        raise ValueError("missing worker priorities")
    block, _, arm = path.name.partition("-")
    digest = sha256()
    tables = []
    with raw.open("rb") as stream:
        for case, name in enumerate(NAMES):
            if not (int(mask, 16) & (1 << case)):
                continue
            for loops in ([0] if case in SOLO else [int(short), int(long)]):
                size = int(u if case in SOLO else n)
                columns = defaultdict(lambda: array("q"))
                totals = Counter()
                for seq in range(warm+size):
                    chunk = stream.read(EXTENDED.size)
                    digest.update(chunk)
                    row = Row._make(EXTENDED.unpack(chunk))
                    if row[:3] != (case, loops, seq):
                        raise ValueError(f"unexpected sequence {row[:3]}")
                    if seq < warm:
                        continue
                    values, events = metrics(row, base, extra_medium)
                    totals.update(events)
                    for key, value in values.items():
                        columns[key].append(value)
                if not size:
                    continue
                info = dict(boot=path.name, block=block, arm=arm, pi=pi, id=case, name=name,
                            loops=loops, med=int(med), warm=warm, count=size)
                waits = columns["h_wait_ns"]
                order = sorted(range(size), key=waits.__getitem__)
                tails = [dict(info, point=label, seq=i+warm,
                              **{k: col[i] for k, col in columns.items()})
                         for label, i in (("p99", rank(order, 99)), ("max", order[-1]))]
                levels = []
                for key, col in columns.items():
                    ordered = sorted(col)
                    levels.append(dict(info, metric=key, p50=rank(ordered, 50),
                                       p95=rank(ordered, 95), p99=rank(ordered, 99),
                                       maximum=ordered[-1]))
                tables.append((dict(info, **totals), levels, tails))
        if stream.read(1):
            raise ValueError("unexpected trailing rows")
    if not tables or digest.hexdigest() != meta["sha256"]:
        raise ValueError("invalid checksum or empty capture")
    return tables


def analyze(root, dest):
    boots = [root] if (root/"result.json").exists() else sorted(
        p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d+-.+", p.name))
    if not boots:
        raise ValueError("no boots found")
    # Keep only one boot of summaries. Spool sparse records so a later
    # boot may introduce a previously absent role without losing columns.
    fields = {key: {} for key in ("cases", "phases", "tails")}
    count = 0
    with TemporaryDirectory() as tmp:
        for boot in boots:
            try:
                groups = analyze_boot(boot)
            except Exception as exc:
                raise ValueError(f"{boot}: {exc}") from exc
            count += len(groups)
            for index, (label, keys) in enumerate(fields.items()):
                with (Path(tmp)/label).open("a") as spool:
                    for group in groups:
                        for row in ([group[0]] if index == 0 else group[index]):
                            keys.update(dict.fromkeys(row))
                            spool.write(json.dumps(row)+"\n")
            del groups
        dest.mkdir(parents=True, exist_ok=False)
        for label, keys in fields.items():
            with (Path(tmp)/label).open() as spool, (dest/(label+".csv")).open("w", newline="") as out:
                writer = csv.DictWriter(out, fieldnames=list(keys))
                writer.writeheader()
                writer.writerows(map(json.loads, spool))
    (dest/"README.md").write_text(NOTES)
    print(f"{len(boots)} boots, {count} strata")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    analyze(args.root, args.dest)
