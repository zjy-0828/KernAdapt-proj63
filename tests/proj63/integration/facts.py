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


def inventory():
    raw = (DATA / "origin/files.tsv").read_bytes()
    need(digest(raw) == FILEMAP, "handoff index changed")
    items = list(csv.DictReader(io.StringIO(raw.decode("utf-8")), delimiter="\t"))
    need(len(items) == len({r["path"] for r in items}) == 258, "handoff coverage")
    for r in items:
        f = ROOT / r["path"]
        need(f.resolve() == f and f.is_relative_to(ROOT) and f.is_file() and
             digest(f.read_bytes()) == r["sha256"], "changed handoff file: " + r["path"])
    print(f"Local handoff | {len(items)} original files match the pinned index")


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
    # Reuse Dot's original read-only validator in a small snapshot, without switching the user's tree.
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
    lines = (FACTS / table["path"]).read_text(encoding="utf-8").splitlines()
    need(len(table["wording_lines"]) == 25 and all(label in lines[n-1]
         for label, n in table["wording_lines"].items()), "wording index")
    archive = (FACTS / history["archive"]["path"]).read_text(encoding="utf-8")
    names = re.findall(r"^\| \d+ \| " + chr(96) + r"([^" + chr(96) + r"]+)", archive, re.M)
    original = read_git(repo, "ls-tree", "-d", "--name-only", BASE + ":evidence/proj63").decode().splitlines()
    need(len(names) == 103 and sorted(names) == sorted(original), "archive directory inventory")
    print("Baseline only | 480 CSV rows, 48 statistics, 4 graphs, 25 wording entries; 103 directories listed")


def verify(repo):
    loc = stored(FACTS / "raw-locators.json")
    facts = stored(FACTS / "facts.json")
    sources = stored(FACTS / "history/sources.json")
    need(loc["revision"] == facts["revision"] == sources["revision"] == BASE, "wrong baseline")
    board = (FACTS / "board-source.html.txt").read_bytes()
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
    pins = warm["keys"](blobs(repo, ["log/SHA256SUMS"])["log/SHA256SUMS"])
    material = blobs(repo, pins)
    parsed = [warm["parse"](p, material[p], h) for p, h in sorted(pins.items())]
    need(parsed == stored(FACTS / "warm256.json"), "historical warm256 raw data")
    ratios = warm["aggregate"](parsed)
    need(ratios == stored(FACTS / "supplement.json")["warm256"]["results"], "historical ratios")
    print("Historical 256 KiB only | 6 pairs | P99, CPU/request, slower negative-window BG ratios:",
          *(ratios[k][0] for k in ("p99", "cpu_per_request", "slow_bg_rate_neg")))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--reference", type=Path, default=ROOT, help="local Git repo containing the pinned revision")
    try:
        inventory()
        verify(cli.parse_args().reference)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit("STOP: " + str(exc))
