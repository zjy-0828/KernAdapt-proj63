"""Generate two explanatory diagrams strictly from the archived measurements."""
import argparse
import csv
from html import escape
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
NAVY = "#112d45"
TEAL = "#007666"
RUST = "#ab4c20"
GRAY = "#476176"


def table(name):
    with (BASE / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def start(title, description, height):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" '
        f'viewBox="0 0 1120 {height}" role="img" aria-labelledby="t d">',
        f'<title id="t">{escape(title)}</title><desc id="d">{escape(description)}</desc>',
        '<rect width="100%" height="100%" rx="16" fill="#f4f8fb"/>',
        '<g font-family="Inter,Segoe UI,Microsoft YaHei,Noto Sans CJK SC,sans-serif">',
    ]


def label(x, y, content, size=18, color=NAVY, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(content))}</text>')


def cancel():
    rows = [r for r in table("evidence/log/mixed/docker-11/container-boot/snapshots.csv")
            if r["case"] == "cancel"]
    phases = ["base", "middle", "chain", "cancelled", "transfer"]
    if [r["phase"] for r in rows[:5]] != phases or len(rows) != 8:
        raise ValueError("Unexpected Mixed 11 cancel phases")
    r = rows[0]
    if len({(row["t2"], row["t1"], row["th"]) for row in rows}) != 1:
        raise ValueError("Thread identity changed")
    values = [int(row["e2"]) for row in rows[:5]]
    if values != [89, 59, 19, 59, 89] or rows[3]["blh"] != "0" or rows[3]["bl1"] == "0":
        raise ValueError("Remaining donor no longer matches the example")
    title = "跨锁撤销时，L2 还继承谁的优先级？"
    desc = "内层持锁者的有效优先级依次为 " + "、".join(map(str, values))
    out = start(title, desc, 398)
    out += [label(42, 49, title, 27, NAVY, 700),
            label(42, 83, f'Mixed 11    /    H · TID {r["th"]}      L1 · TID {r["t1"]}      L2 · TID {r["t2"]}', 17, GRAY),
            label(1074, 82, "内核数值越小，优先级越高", 16, GRAY, anchor="end")]
    yval = {89: 262, 59: 207, 19: 142}
    points = [(118 + i * 221, yval[v]) for i, v in enumerate(values)]
    for y in yval.values():
        out.append(f'<path d="M58 {y}H1062" stroke="#c9d9e2" stroke-dasharray="5 5"/>')
    out.append('<polyline fill="none" points="' + ' '.join(f"{x},{y}" for x,y in points) +
               '" stroke="#42877f" stroke-width="4"/>')
    captions = ["L2 持有写锁", "L1 等待 L2", "H 阻塞于 L1", "H 取消，L1 仍等待", "L2 交出写锁"]
    for i, ((x,y),v) in enumerate(zip(points,values)):
        color = RUST if i == 3 else TEAL
        out += [f'<circle cx="{x}" cy="{y}" r="26" fill="{color}"/>',
                label(x, y+8, v, 23, "#ffffff", 700, "middle"),
                label(x, 326, captions[i], 18, color if i == 3 else NAVY, 600, "middle"),
                label(x, 357, phases[i], 16, GRAY, 400, "middle")]
    return out


def inversion():
    rows = table("evidence/proj63/2026-12-06-mutex-chain/summary.csv")
    title = "普通 mutex · 同一夹具下的高优先级线程等锁时间"
    out = start(title, "每组二十次独立启动。左列为关闭 PI，右列为开启 PI。单位为毫秒。", 360)
    out += [label(42, 48, title, 26, NAVY, 700),
            label(42, 81, "历史同源对照   /   各 20 次启动   /   每一行独立刻度，数值越低越好", 17, GRAY),
            label(315, 124, "PI 关闭  ·  ms", 17, GRAY, 600),
            label(710, 124, "PI 开启  ·  ms", 17, TEAL, 600)]
    for i, (case, name) in enumerate([("inversion", "优先级反转"), ("multiple", "多等待者"),
                                     ("uncontended", "无竞争对照")]):
        vals = []
        for group in ("off", "on"):
            row, = (r for r in rows if r["group"] == group and r["case"] == case)
            if not row["valid"] == row["attempted"] == "20" or row["failed"] != "0":
                raise ValueError(f"Incomplete {case} / {group}")
            vals.append(float(row["wait_ns_median"])/1e6)
        y = 163 + 60*i
        out.append(label(43, y+7, name, 20, NAVY, 600))
        for j, v in enumerate(vals):
            x = 315 + 395*j
            color = GRAY if j == 0 else (TEAL if vals[1] < vals[0] else RUST)
            out.append(f'<rect x="{x}" y="{y-10}" rx="3" width="{242*v/max(vals):.2f}" height="20" fill="{color}"/>')
            out.append(label(x+344, y+7, f"{v:.3f}", 20, color, 600, "end"))
    out.append(label(42, 335, "计时范围为发起请求至取得锁。无竞争项含夹具开销，不代表单条锁指令耗时。", 16, GRAY))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true", help="regenerate after the underlying batches are validated")
    args = ap.parse_args()
    for name, draw in [("docs/img/mechanism/mixed-cancel.svg", cancel),
                       ("docs/img/experiment/mutex-wait.svg", inversion)]:
        path = BASE / name
        picture = "\n".join(draw() + ["</g></svg>", ""])
        if args.write:
            path.write_text(picture, encoding="utf-8")
        elif path.read_text(encoding="utf-8") != picture:
            raise ValueError("Diagram inconsistent with measurements: " + name)
        print("Matched", name)


if __name__ == "__main__":
    main()
