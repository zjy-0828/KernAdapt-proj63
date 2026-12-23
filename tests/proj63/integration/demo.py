#!/usr/bin/env python3
"""Adapted from Dot's 2026-12-15 demo. Keep offline, original-site and live checks separate."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import stat
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / "evidence/proj63/2026-12-15-p0"
P0 = ROOT / "kernel/patches/p0-1215"
ORIGINAL_KIT = "6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb"
KIT = "43a2a8f7742bdeba18decdb0b6b2bff587f9413b66f9bc68bef2e00f59fde570"
WSL = "9073066b2a851f6f11ebc3dc478c7a046598ee8e2fb301536cb2f5b09a8f979d"
COLD = "0e7ce63e20df1d078f3ec705977272d45a9d8c89b30b8a0ea8bf312fffc1ec28"
SCOPE = "P0 only: rwsem 6, explicit thread rwlock 3, two-slot reader C 2. No performance or off/on timing."
# Fixed, independently admitted archive; this verb has no live or synthetic path.
ABBA_PLAN = "86a158d920ea780d4eedeaff814d0435fd88286288236f969dfd0abdc5702c1c"
ABBA_SEAL = "54a8a5f75aa8140de8e05a564f2dc1e0b7d8aa2b4cb8b9e11ab762a98dc451e4"
ABBA_REVIEW = "9bf04d88d57c18bafa8d47f7079d903186adcf1214c3463955ba0e3884d1b7f6"
ABBA_OUTER = "5d964a2d50514721edbd0bad057fd571e06028a9ae3f858c6a76881509bd86df"
ABBA_GATE = "38b78496bdac52d7413eab42bd3707d39b057ae4f84bf9c86fab1c64410356c5"
ABBA_CONTROL = "e62fde4962955f669072757ee56837445382cf95572c1dc933d5d9a68b2e2b65"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def checked(path, checksum):
    require(path.is_file() and not path.is_symlink() and digest(path) == checksum,
            "absent or mismatched: " + path.name)


def pin(folder, checksum):
    manifest = folder / "SHA256SUMS"
    checked(manifest, checksum)
    for line in manifest.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        f = folder / name
        require(f.resolve() == f and f.is_relative_to(folder), "unexpected manifest path")
        checked(f, expected)


def load(kit):
    pin(kit, KIT)
    return runpy.run_path(str(kit / "guest.py"))


def witnesses(mode, raw, arm="on"):
    """Pick exact line numbers only AFTER running the original semantic validator."""
    if mode == "rwsem":
        require(arm in ("off", "on"), "unknown rwsem arm")
        levels = (79, 39, 19, 39, 79) if arm == "on" else (79,) * 5
        fields = [("P63RW case=cancel event=" + key + " role=L ", value)
                  for key, value in zip(("entered", "with_mid", "with_high", "after_high_cancel",
                                         "after_mid_cancel"), levels)]
    elif mode == "rwlock":
        fields = [("P63TL case=writer_reader role=L phase=" + key + " ", value)
                  for key, value in zip(("acquired", "with_waiter", "released"), (79, 19, 79))]
    else:
        fields = [("P63TR_ACTOR n=3 first=%d index=%d " % (i, i), v)
                  for i, v in enumerate((19, 19, 120))]
    rows = []
    lines = raw.decode().splitlines()
    for key, value in fields:
        hits = [i for i, line in enumerate(lines, 1)
                if key in line and f" eff={value} " in line]
        require(len(hits) == 1 and (not rows or hits[0] > rows[-1]["line"]),
                "ambiguous or missing PI witness: " + key)
        rows.append({"line": hits[0], "eff": value})
    return rows


def inspect(g, mode, uid, raw, seen):
    require(uid not in seen, "repeated boot UUID")
    seen.add(uid)
    count = g["audit"](mode, raw, uid)
    return dict(mode=mode, uuid=uid, cases=count, serial=hashlib.sha256(raw).hexdigest(),
                witnesses=witnesses(mode, raw))


def display(rows):
    for row in rows:
        label = ("three different readers in turn: slot0, slot1, anonymous"
                 if row["mode"] == "reader" else "one owner in event order")
        points = ", ".join("L%d eff=%d" % (r["line"], r["eff"]) for r in row["witnesses"])
        print(row["mode"], row["uuid"], row["cases"], "cases |", label, "|", points)
    print(SCOPE)


def cold_replay(g, folder):
    index = folder / "status.json"
    checked(index, COLD)
    state = json.loads(index.read_bytes())
    require(state["status"] == "PASS" and state["config"] == g["CFG"] and
            state["gen"] == g["GEN"], "cold summary")
    seen, rows = set(), []
    for mode, meta in zip(g["MODES"], state["passed"], strict=True):
        original = "cboot" if mode == "reader" else mode
        require(meta["mode"] == original and meta["initrd"] == g["CPIO"][mode]
                and meta["exit"] == 0 and meta["new_kernel_and_generator_postcheck"], "cold inputs")
        base = folder / "evidence" / original
        checked(base / "receipt.txt", meta["receipt"])
        checked(base / "serial.txt", meta["serial"])
        receipt = (base / "receipt.txt").read_text(encoding="utf-8").splitlines()
        for pin_value in (state["kernel"], state["config"], state["gen"], meta["serial"],
                          meta["initrd"], g["QEMU"], g["BIOS"]):
            require(sum(s.startswith(pin_value + "  ") for s in receipt) == 1, "missing boot hash")
        [cmd] = [shlex.split(s) for s in receipt if " -accel " in s]
        n, threading, _, _ = g["MODES"][mode]
        require(meta["vcpus"] == n and "exit=0" in receipt and
                cmd[cmd.index("-uuid") + 1] == meta["uuid"] and
                cmd[cmd.index("-smp") + 1] == str(n) and
                cmd[cmd.index("-accel") + 1] == "tcg,thread=" + threading, "boot arguments")
        row = inspect(g, mode, meta["uuid"], (base / "serial.txt").read_bytes(), seen)
        require(row["cases"] == meta["case_count"] and row["serial"] == meta["serial"], "cold data")
        rows.append(row)
    print("OFFLINE ARCHIVE | cloud |", state["started"], state["ended"], "| image", state["kernel"])
    display(rows)
    return rows


def history(g, wsl, cold):
    # Only retained captures and their original checker are shipped, not the WSL launcher.
    manifest = DATA / "origin/wsl.sha256"
    checked(manifest, WSL)
    pins = {s[66:].removeprefix("./"): s[:64] for s in manifest.read_text(encoding="utf-8").splitlines()}
    expected = {k for k in pins if k.startswith(("mtx-1/", "live-1/"))} | {"check_receipts.py"}
    for rel in sorted(expected):
        checked(wsl / rel, pins[rel])
    print("OFFLINE ARCHIVE | older WSL mutex (no guest UUID) + separate Mixed11; NOT this P0 build.")
    runpy.run_path(str(wsl / "check_receipts.py"))["main"]()
    cold_replay(g, cold)


def portable_rows(g, out, image):
    seen, rows = set(), []
    for mode in g["MODES"]:
        log, meta = out / (mode + ".serial"), out / (mode + ".json")
        require(not log.is_symlink() and not meta.is_symlink(), "linked receipt")
        data = json.loads(meta.read_bytes())
        uid = data["nonce"]
        require(type(data["exit"]) is int and data == g["receipt"](mode, uid, image, 0, log),
                "boot identity, serial or exit")
        row = inspect(g, mode, uid, log.read_bytes(), seen)
        require(row["serial"] == data["serial"], "serial changed")
        rows.append(dict(row, receipt=digest(meta)))
    return rows


def p0(g, kit, build, out, image, live):
    require(re.fullmatch(r"[0-9a-f]{64}", image), "pass the approved bzImage SHA-256 explicitly")
    require(not out.is_symlink(), "output symlink")
    out = out.resolve()
    if live:
        require(not os.path.lexists(out) and out.parent.is_dir(), "live requires a fresh sibling output")
        require(not any(out.is_relative_to(root) for root in (kit, build)), "output inside inputs")
    else:
        require(out.is_dir(), "replay requires a retained output")
    require(not missing_p0(g, build), "incomplete P0 build")
    start, clock = datetime.now(timezone.utc), time.monotonic_ns()
    g["inputs"](build, image)
    if live:
        print("LIVE P0 | starting the pinned kit only |", start.isoformat(), "| image", image, flush=True)
        subprocess.run([sys.executable, "-IB", str(kit / "guest.py"), "live", str(build),
                        str(out), image], check=True, stdin=subprocess.DEVNULL,
                       env={"PATH": os.defpath, "LC_ALL": "C"})
    else:
        print("OFFLINE REPLAY | no new boot | image", image)
    pin(kit, KIT)
    rows = portable_rows(g, out, image)
    g["inputs"](build, image)
    if live:
        summary = dict(scope=SCOPE, kit=KIT, image=image, config=g["CFG"], boots=rows,
                       first_off_on_ns=None, sequence_start_utc=start.isoformat(),
                       sequence_end_utc=datetime.now(timezone.utc).isoformat(),
                       p0_elapsed_ns=time.monotonic_ns() - clock)
        with (out / "sequence.json").open("x", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("P0 dispatch + verification only (s)", summary["p0_elapsed_ns"] / 1e9)
    display(rows)


def missing_p0(g, build):
    src = build / "linux-6.18"
    posts = g["lib"]["listing"]("postimage.sha256")
    files = [build / "obj" / f for f in g["lib"]["FILESET"]] + [build / "artifacts.json"]
    missing = []
    if src.is_dir():
        files.extend(src / f for f in posts)
    else:
        missing.append(f"linux-6.18/ ({len(posts)} postimages)")
    return missing + [f.relative_to(build).as_posix() for f in files if not f.is_file() or f.resolve() != f]


def preflight_p0(g, kit, build, output, image):
    """Read-only. In particular, never invoke guest.tools(), which starts a version probe."""
    print("PREFLIGHT ONLY | no boot, compile, packaging or replay | sanitized PATH=" + os.defpath)
    print("Pinned kit: plain + reader init sources; expected fixtures: rwsem / rwlock / reader C")
    errors = []
    missing = missing_p0(g, build)
    if missing:
        errors.append("missing or linked build inputs: " + ", ".join(missing))
    if not re.fullmatch(r"[0-9a-f]{64}", image):
        errors.append("need the independently approved image SHA-256")
    if not errors and sys.version_info < (3, 11):
        errors.append("live kit requires Python 3.11+")
    if not errors:
        try:
            g["inputs"](build, image)  # Original postimages, artifact hashes and embedded fixture markers.
            print("Build inputs verified by original checker:", image)
        except (OSError, ValueError) as e:
            errors.append("build checks failed: " + str(e))
    gen = build / "obj/usr/gen_init_cpio"
    if gen.is_file() and not os.access(gen, os.X_OK):
        errors.append("gen_init_cpio not executable")
    out = output.resolve()
    if (output.is_symlink() or os.path.lexists(out) or not out.parent.is_dir()
            or not os.access(out.parent, os.W_OK | os.X_OK) or any(c.isspace() for c in str(out))
            or any(out.is_relative_to(root) for root in (kit, build))):
        errors.append("OUT needs a fresh, writable sibling path without spaces")
    for tool in ("gcc", "timeout", "qemu-system-x86_64"):
        found = shutil.which(tool, path=os.defpath)
        print(tool + ":", found or "NOT FOUND")
        if not found:
            errors.append("missing " + tool)
        elif tool == "qemu-system-x86_64":
            exe = Path(found).resolve(strict=True)
            data = exe.parents[1] / "share/qemu"
            if digest(exe) != g["QEMU"]:
                errors.append("QEMU digest mismatch")
            if not data.is_dir():
                errors.append("missing QEMU data directory")
            bios = data.parent / "seabios/bios-256k.bin"
            if not bios.is_file() or digest(bios) != g["BIOS"]:
                errors.append("BIOS absent or wrong digest")
    if errors:
        raise ValueError("; ".join(errors))
    print("STATIC CHECKS ONLY | version, libraries, static link, CPIO and real boots not tested")


def pair_identity(plan):
    """Bind the portable configuration and the two recorded kernel IDs. No image bytes here."""
    pair = DATA / "abba/pair"
    inputs = plan["inputs"]
    manifest = pair / "original.sha256"
    checked(manifest, inputs["pair"])
    hashes = {s[66:]: s[:64] for s in manifest.read_text(encoding="ascii").splitlines()}
    for name in ("pair.json", "on/.config", "off/.config", "on/auto.conf", "off/auto.conf",
                 "on/autoconf.h", "off/autoconf.h"):
        checked(pair / name, hashes[name])
    record = json.loads((pair / "pair.json").read_bytes())
    require(record["plan"] == inputs["build"], "wrong ABBA build")
    require(inputs["inputs"]["kit"] == ORIGINAL_KIT, "wrong ABBA source kit")
    pin(P0, KIT)
    series = {s[66:]: s[:64] for s in (P0 / "patches.sha256").read_text().splitlines()}
    require(record["patches"] == series, "different five-patch series")
    for task in plan["tasks"]:
        arm = task["arm"]
        r = record["arms"][arm]
        require(r["image"] == task["image"] == hashes[arm + "/bzImage"] and
                r["config"] == task["config"] == hashes[arm + "/.config"], "ABBA kernel/config")
        conf = (pair / arm / ".config").read_text(encoding="utf-8").splitlines()
        require(("CONFIG_PROJ63_RWSEM_PI=y" in conf) == (arm == "on") and
                "CONFIG_PROJ63_RWSEM_VM_TEST=y" in conf and
                "CONFIG_PROJ63_RWSEM_READER_PI=y" not in conf, "ABBA scope")


def replay_abba(site=None):
    """A copied archive attests recorded observations only. A site must also supply real FIFOs."""
    root = site.resolve(strict=True) if site is not None else DATA / "abba"
    verifier = HERE / "rwsem-gate"
    batch = root / "rwsem-abba-once"
    control, evidence = batch / "control", batch / "evidence"
    stems = ("01-off", "02-on", "03-on", "04-off")

    def exact(folder, names):
        require(folder.resolve() == folder and folder.is_dir() and
                {p.name for p in folder.iterdir()} == names, "unexpected paths: " + folder.name)

    def blob(f, cap):
        s = f.lstat()
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_size <= cap
                and f.resolve() == f, "invalid archive member: " + f.name)
        return f.read_bytes()

    pins = DATA / "origin/rwsem-gate.sha256"
    checked(pins, ABBA_GATE)
    [gate_sha] = [l[:64] for l in pins.read_text().splitlines() if l[66:] == "gate.py"]
    checked(verifier / "gate.py", gate_sha)
    gate = runpy.run_path(str(verifier / "gate.py"))
    exact(batch, {"control", "evidence", "plan.json"})
    plan = blob(batch / "plan.json", 16384)
    require(gate["digest"](plan) == ABBA_PLAN, "wrong ABBA plan")
    decoded = gate["read"](plan)
    pair_identity(decoded)
    review_raw = blob(root / "rwsem-abba-external-review.json", 4096)
    outer_raw = blob(root / "rwsem-abba-outer-receipt.json", 4096)
    require(gate["digest"](review_raw) == ABBA_REVIEW and gate["digest"](outer_raw) == ABBA_OUTER,
            "wrong ABBA reviewer or terminal receipt")
    review, outer = json.loads(review_raw), json.loads(outer_raw)
    require(review["plan"] == outer["plan_sha256"] == ABBA_PLAN and
            gate["digest"](outer["transcript"].encode()) == outer["transcript_sha256"] and
            outer["run_exit"] == review["observer_rc"] == review["supervisor_rc"] == 0, "outer status")

    names = {"observer", "begin", "draft", "attestation", "probe.read", "probe.write", "probe.ok"}
    names.update(n + ext for n in stems for ext in (".ready", ".offer", ".observed", ".accepted"))
    pipes = {"probe.pipe"} | {n + ".fifo" for n in stems}
    exact(control, names | pipes if site is not None else names)
    records = {n: blob(control / n, 2048) for n in names}
    ledger = {n: gate["digest"](b) for n, b in records.items()}
    require(ledger["draft"] == review["draft"] == ABBA_SEAL and
            ledger["attestation"] == review["attestation"] and
            ledger["observer"] == review["ready"], "external witness mismatch")
    fileset = {"seal.json"} | {n + ext for n in stems for ext in (".serial", ".json")}
    exact(evidence, fileset)
    files = {n: blob(evidence / n, gate["RAW"] if n.endswith(".serial") else 8192) for n in fileset}
    counts = gate["verify"](decoded["inputs"], plan, ABBA_PLAN, files, ABBA_SEAL)
    require(counts == (4, 24), "wrong pilot scope")
    # The original control hash can be checked using the recorded IDs without fabricating pipes.
    saved = {"probe.pipe": json.loads(records["probe.read"])["fifo_inode"]}
    rows = []
    total = 0
    for i, n in enumerate(stems):
        meta = gate["read"](files[n + ".json"])
        arm = meta["task"]["arm"]
        serial = files[n + ".serial"]
        seen = json.loads(records[n + ".observed"])
        saved[n + ".fifo"] = seen["witness"]["fifo_inode"]
        require(ledger[n + ".observed"] == review["streams"][i] and
                seen["serial"] == meta["serial"] and seen["bytes"] == len(serial) and
                seen["nonce"] == meta["task"]["nonce"] and seen["plan"] == ABBA_PLAN and
                json.loads(records[n + ".accepted"])["receipt"] == gate["digest"](files[n + ".json"]),
                "wrong external stream: " + n)
        points = witnesses("rwsem", serial, arm)
        total += serial.count(b"P63RW case=")
        rows.append((n, meta["start_utc"], seen["nonce"],
                     ", ".join("L%d eff=%d" % (r["line"], r["eff"]) for r in points)))
    if site is not None:
        for name, ino in saved.items():
            s = (control / name).lstat()
            require(stat.S_ISFIFO(s.st_mode) and s.st_nlink == 1 and s.st_ino == ino, "wrong FIFO")
    require(gate["digest"](gate["canonical"](ledger | saved)) == ABBA_CONTROL, "observer ledger")
    require(total == 316, "event count")
    mode = "site FIFOs checked" if site is not None else "recorded IDs only, no site FIFO verification"
    print("OFFLINE REPLAY | ordinary rwsem only | 4 x 6 = 24 cases | 316 events | no new boot |", mode)
    for row in rows:
        print(*row, sep=" | ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("replay-history", "replay-cold", "replay-rwsem-abba"):
        sub.add_parser(name)
    sub.add_parser("audit-site").add_argument("site", type=Path, help="original supervisor directory")
    for name in ("live-p0", "replay-p0", "preflight-p0"):
        cmd = sub.add_parser(name, help="P0 kit only. No fallback to archives.")
        cmd.add_argument("build", type=Path)
        cmd.add_argument("out", type=Path)
        cmd.add_argument("image", help="approved bzImage SHA-256")
    args = parser.parse_args()
    if args.action == "replay-rwsem-abba":
        return replay_abba()
    if args.action == "audit-site":
        return replay_abba(args.site)
    g = load(P0)
    if args.action == "replay-history":
        return history(g, DATA / "wsl", DATA / "guest")
    if args.action == "replay-cold":
        return cold_replay(g, DATA / "guest")
    if args.action == "preflight-p0":
        return preflight_p0(g, P0, args.build.resolve(), args.out, args.image)
    require(sys.version_info >= (3, 11), "P0 build and live receipts require Python 3.11+")
    work = args.build.resolve(strict=True)
    live = args.action == "live-p0"
    if live:
        require(sys.platform == "linux", "Linux x86_64 required")
        preflight_p0(g, P0, work, args.out, args.image)
    p0(g, P0, work, args.out, args.image, live)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit("STOP (no fallback): " + str(exc))
