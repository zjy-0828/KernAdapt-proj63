"""Verify the dated fact index against the original Git blobs, even after README changes."""
import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / "evidence/proj63/2026-12-15-p0"
FACTS = DATA / "facts"
BASE = "2b35893a962987959c99762af96886c0fe455393"
FILEMAP = "b986e6578c5465049edadc06a32fcf62ecf2825267211df3547212b999853ece"


def need(condition, name):
    if not condition:
        raise ValueError(name)


def digest(buf):
    return hashlib.sha256(buf).hexdigest()


def stored(path):
    return json.loads(path.read_bytes())


# Preserve all original checks, including the retired documentation.
PUBLIC_BASE = "0d98f9736243c937f87b2ad4d23aa33645ffd910"
HISTORICAL = {
    "evidence/proj63/2026-12-15-p0/facts/claims.md",
    "evidence/proj63/2026-12-15-p0/facts/corrections.md",
    "evidence/proj63/2026-12-15-p0/facts/supplement.json",
    "evidence/proj63/2026-12-15-p0/origin/03-ai-origin-signoff.patch",
    "evidence/proj63/2026-12-15-p0/origin/04-README与设计稿.patch",
    "evidence/proj63/2026-12-15-p0/origin/rehearsal.md",
    "kernel/patches/p0-1215/README.md",
    "kernel/patches/p0-1215/SHA256SUMS",
    "tests/proj63/integration/models/README.md",
}
PUBLISHED_MAP = "3add5208b6d58bb18b84aab143f39c88cccffb21fae68ca5830f26741a40b7de"


def historical(repo, path):
    return read_git(repo, "cat-file", "blob", PUBLIC_BASE + ":" + path)


def inventory(repo):
    source = "evidence/proj63/2026-12-15-p0/origin/files.tsv"
    raw = historical(repo, source)
    need(digest(raw) == FILEMAP, "original index changed")
    items = list(csv.DictReader(io.StringIO(raw.decode("utf-8")), delimiter="\t"))
    names = {r["path"] for r in items}
    need(len(items) == len(names) == 258 and HISTORICAL <= names, "original coverage")
    public = (ROOT / source).read_bytes()
    need(digest(public) == PUBLISHED_MAP, "published index changed")
    current = list(csv.DictReader(io.StringIO(public.decode("utf-8")), delimiter="\t"))
    need(current == [r for r in items if r["path"] not in HISTORICAL], "published coverage")
    for r in items:
        path = r["path"]
        f = ROOT / path
        need(f.resolve() == f and f.is_relative_to(ROOT), "invalid input path: " + path)
        data = historical(repo, path) if path in HISTORICAL else f.read_bytes()
        need(digest(data) == r["sha256"], "changed original input: " + path)
    print(f"Verified {len(items)} original inputs ({len(current)} in tree, {len(HISTORICAL)} in Git)")


def read_git(repo, *args, stdin=b""):
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(key, None)
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", repo, "-c", "protocol.allow=never", *args],
        input=stdin, timeout=45, env=env)


def blobs(repo, paths):
    """Read an exact baseline without checkout, network access or index changes."""
    names = sorted(paths)
    req = "".join(f"{BASE}:{path}\n" for path in names).encode()
    stream = io.BytesIO(read_git(repo, "cat-file", "--batch", stdin=req))
    result = {}
    for path in names:
        header = stream.readline().split()
        need(len(header) == 3 and header[1] == b"blob", f"missing {BASE}:{path}. Use a full clone via --reference")
        buf = stream.read(int(header[2]))
        need(stream.read(1) == b"\n", "truncated Git object: " + path)
        result[path] = buf
    need(not stream.read(), "unexpected Git output")
    return result


def locate(loc, files, raw):
    segments = 0
    for refs in loc["locators"].values():
        for ref in refs:
            need(all(ref[k] == v for k, v in files[ref["id"]].items()), "locator source identity")
            lines = raw[ref["path"]].splitlines(keepends=True)
            bounds = list(map(int, ref["lines"].split("-")))
            need(1 <= bounds[0] <= bounds[-1] <= len(lines), ref["lines"])
            snippet = b"".join(lines[bounds[0]-1:bounds[-1]])
            need(digest(snippet) == ref["excerpt_sha256"], ref["path"] + ":" + ref["lines"])
            segments += 1
    unique = {r["path"] for refs in loc["locators"].values() for r in refs}
    need((len(unique), segments) == (33, 50), "locator coverage")


def history(repo, facts, raw):
    history = facts["history"]
    checks = FACTS / "history"
    # Replay the original validator on a temporary snapshot of its exact Git inputs.
    with tempfile.TemporaryDirectory(prefix="proj63-facts-") as tmp:
        for path, data in raw.items():
            target = Path(tmp) / path
            need(target.resolve().is_relative_to(Path(tmp).resolve()), path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        audit = runpy.run_path(str(checks / "check_history.py"))
        with contextlib.redirect_stdout(io.StringIO()) as actual:
            audit["run"](Path(tmp))
        need(actual.getvalue().splitlines() == (checks / "independent.txt").read_text(encoding="utf-8").splitlines(),
             "historical CSV or Mixed11 results")
    graphs = history["graphs"]
    for g in graphs:
        a, b = g["first_last"]
        need(g["events"] == b-a+1 and digest(raw[g["log"]]) == g["sha256"], "chain input")
        for name, pin in g["outputs"].items():
            need(digest((checks / name).read_bytes()) == pin, "chain output: " + name)
    need(len(graphs) == 4 and sum(g["events"] for g in graphs) == 86, "chain coverage")
    table = history["corrections"]
    need(table["path"] == "corrections.md", "wrong historical table")
    lines = historical(repo, "evidence/proj63/2026-12-15-p0/facts/corrections.md").decode().splitlines()
    need(len(table["wording_lines"]) == 25 and all(label in lines[n-1]
         for label, n in table["wording_lines"].items()), "wording index")
    archive = (FACTS / history["archive"]["path"]).read_text(encoding="utf-8")
    names = re.findall(r"^\| \d+ \| " + chr(96) + r"([^" + chr(96) + r"]+)", archive, re.M)
    original = read_git(repo, "ls-tree", "-d", "--name-only", BASE + ":evidence/proj63").decode().splitlines()
    need(len(names) == 103 and sorted(names) == sorted(original), "archive directory inventory")
    print("Baseline only | 480 CSV rows, 48 statistics, 4 graphs, 25 wording entries; 103 directories listed")



def baseline_regression(repo, manifest):
    """Use exact Git inputs, including recorded links. Never rewrite a checkout or infer current results."""
    pins = {line[66:]: line[:64] for line in manifest.decode().splitlines()}
    need(len(pins) == 490, "original log coverage")
    # The original-package evidence/ contains relative links. Read targets only from this same Git tree.
    prefix = "log/performance/warm256/original-package/evidence/"
    listing = read_git(repo, "ls-tree", "-rz", BASE, "--", prefix)
    links = {item.split(b"\t", 1)[1].decode() for item in listing.split(b"\0") if item.startswith(b"120000 ")}
    need(len(links) == 14 and links <= pins.keys(), "original warm256 links")
    raw = blobs(repo, pins)
    for name, digest_pin in pins.items():
        buf = raw[name]
        if name in links:
            leaf = name.removeprefix(prefix)
            need("/" not in leaf and buf == ("../../raw/" + leaf).encode(), "unexpected target: " + name)
            buf = raw["log/performance/warm256/raw/" + leaf]
        need(digest(buf) == digest_pin, name)
    print("Baseline Git bytes only | 490 inputs, including 14 recorded warm256 links")

    # Replay legacy checks against just their sealed inputs, independent of Git checkout line endings.
    with tempfile.TemporaryDirectory(prefix="proj63-old-") as folder:
        tmp = Path(folder).resolve()
        selected = ("tests/rwlock/", "log/rwlock/", "kernel/locking/rwlock/",
                    "log/cooperation/recheck/", "log/negative/sqlite-affinity/")
        extra = blobs(repo, ["tests/proj63/pi-completion/" + name for name in
                             ("rq-sqlite-audit.py", "sqlite-result-audit.py")])
        for name in ("validate-lifecycle.py", "validate-reader-workload.py"):
            key = "tests/cooperation/" + name
            extra[key] = raw[key]
        for path, data in {**{k: v for k, v in raw.items() if k.startswith(selected)}, **extra}.items():
            dest = tmp / path
            need(dest.resolve().is_relative_to(tmp), path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        def check(*args, reject=None):
            p = subprocess.run([sys.executable, "-X", "utf8", "-B", "-E", "-s", *args], cwd=tmp,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"),
                               capture_output=True, timeout=30)
            ok = p.returncode == 0 if reject is None else p.returncode != 0 and reject in p.stderr
            need(ok, str(args[0]) + ": " + p.stderr.decode("utf-8", "replace")[-480:])
            return p.stdout.decode("utf-8").replace("\r\r\n", "\r\n").splitlines()

        runs = check("tests/rwlock/replay_legacy.py", "log/rwlock")
        need(len(runs) == 12 and len({s.split()[1] for s in runs}) == 12, "V5 archived boots")
        check("tests/rwlock/test_replay.py", "log/rwlock")
        image = stored(tmp / "kernel/locking/rwlock/validated-build.json")["profiles"]["C"]["kernel_sha256"]
        for mode, validator in (("lifecycle", "validate-lifecycle"), ("workload", "validate-reader-workload")):
            original = tmp / "log/cooperation/recheck" / mode
            host, serial = stored(original / "host.json"), original / "serial.log"
            need(host["kernel_sha256"] == image and host["qemu_rc"] == 0
                 and digest(serial.read_bytes()) == host["serial_sha256"], "historical C: " + mode)
            # Call the pure parser on authenticated bytes. The Linux live file loader remains unchanged.
            parse = runpy.run_path(str(tmp / f"tests/cooperation/{validator}.py"))["audit"]
            result = parse(serial.read_bytes() if mode == "lifecycle" else serial)
            need(result == stored(original / "audit.json"), "historical C result: " + mode)
        print("Baseline V5 | 12 archived boots, paired C digest mutation rejected | old C lifecycle + workload")

        sqlite = tmp / "log/negative/sqlite-affinity"
        for order in ("ef", "fe"):
            for load in ("busy", "spare"):
                block = sqlite / f"block-{order}-{load}-on-affinity"
                need(stored(block / "plan.json")["groups"] == [order], "SQLite order")
                args = ("tests/proj63/pi-completion/rq-sqlite-audit.py", block, load)
                rows = list(csv.DictReader(check(*args, "--bg", "2,3")))
                need([row["tag"] for row in rows] == [f"01-{i}-{arm}" for i, arm in enumerate(order, 1)]
                     and all(row["load"] == load for row in rows), "SQLite placement")
                check(*args, reject=b"scheduling state or placement")
        print("Baseline SQLite | 4 blocks, 8 archived boots | CPU 2,3 accepted, CPU 2 alone rejected")


def verify(repo):
    loc = stored(FACTS / "raw-locators.json")
    facts = stored(FACTS / "facts.json")
    sources = stored(FACTS / "history/sources.json")
    need(loc["revision"] == facts["revision"] == sources["revision"] == BASE, "wrong baseline")
    board = historical(repo, "evidence/proj63/2026-12-15-p0/facts/board-source.html.txt")
    need(digest(board) == loc["board_sha256"], "wrong historical board")
    ids = [f"F{i:02}" for i in range(1, 31)]
    need(list(loc["locators"]) == list(facts["claims"]) == ids, "claim IDs")
    seed = digest(board + b"\0" + "\n".join(ids).encode())
    draw = sorted(ids, key=lambda k: digest((seed + ":" + k).encode()))[:10]
    need(seed == loc["seed"] and draw == loc["draw"], "original sample selection")
    files = sources["files"]
    raw = blobs(repo, {f["path"] for f in files})
    need(len(raw) == len(files) == 41, "source coverage")
    by_id = {item["id"]: item for item in files}
    need(len(by_id) == len(files), "duplicate source IDs")
    for item in files:
        data = raw[item["path"]]
        git_id = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        need(git_id == item["git_blob"] and digest(data) == item["sha256"], item["path"])
    locate(loc, by_id, raw)
    print("Git", BASE, "| 30 claims, 50 line ranges in 33 files, original sample confirmed")
    history(repo, facts, raw)
    warm = runpy.run_path(str(HERE / "warm.py"))
    manifest = blobs(repo, ["log/SHA256SUMS"])["log/SHA256SUMS"]
    pins = warm["keys"](manifest)
    baseline_regression(repo, manifest)
    material = blobs(repo, pins)
    parsed = [warm["parse"](p, material[p], h) for p, h in sorted(pins.items())]
    need(parsed == stored(FACTS / "warm256.json"), "historical warm256 raw data")
    ratios = warm["aggregate"](parsed)
    need(ratios == json.loads(historical(repo, "evidence/proj63/2026-12-15-p0/facts/supplement.json"))["warm256"]["results"], "historical ratios")
    print("Historical 256 KiB only | 6 pairs | P99, CPU/request, slower negative-window BG ratios:",
          *(ratios[k][0] for k in ("p99", "cpu_per_request", "slow_bg_rate_neg")))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--reference", type=Path, default=ROOT, help="local Git repo containing the pinned revision")
    try:
        reference = cli.parse_args().reference
        inventory(reference)
        verify(reference)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit("STOP: " + str(exc))
