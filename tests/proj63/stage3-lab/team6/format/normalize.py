#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Local AI-assisted review-only rendering. No build or installation."""
import argparse
from collections import Counter
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

REV = "3bb97c39578cfba1c37c04f6898d26776f151a53"
HEADER = b"""Subject: [LOCAL REVIEW] locking: show the isolated KernAdapt stage3 candidate

Show the 32 selected patches on pristine Linux 6.18 as one review diff.
Keep the selected mutex, rwsem and thread-context rwlock code, optional
UDF migration and historical diagnostics. Omit external test overlays.
Preserve GPL SPDX notices. Based on Linux and KernAdapt. AI assisted.

Local source review only. No sign-off, build or runtime claim.
---
"""


def need(check, label):
    if not check:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def state(p):
    return {str(f.relative_to(p)): sha(f.read_bytes()) for f in sorted(p.rglob("*")) if f.is_file()}


def command(args, cwd, data=None, allowed=(0,)):
    cp = subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, env={**os.environ, "LC_ALL": "C"})
    need(cp.returncode in allowed, (args, cp.returncode, cp.stdout[-1000:]))
    return cp.stdout


def apply(p, data, reverse=False):
    out = command(["patch", "-p1", "--fuzz=0", "--batch", "--no-backup-if-mismatch",
                   "--reverse" if reverse else "--forward"], p, data)
    need(not re.search(b"skipping|fuzz|Assuming|FAILED|Reversed", out), out)
    return out


def materialize(root, old, final, receipt):
    repo = root / "repo"
    def git(path):
        return command(["git", "show", REV + ":" + path], repo)

    need(receipt["revision"] == REV and receipt["forward_reverse"] == 32, "source review")
    for f, expected in receipt["postimage"].items():
        need(not f.startswith("/") and ".." not in Path(f).parts, f)
        src = root / "candidate" / ("Makefile.F" if f == "kernel/locking/Makefile" else "linux/" + f)
        data = src.read_bytes()
        need(sha(data) == expected, "candidate drift " + f)
        path = final / f
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    shutil.copytree(final, old)
    for i, row in reversed(list(enumerate(receipt["order"]))):
        sub = ("patches/proj63" if i < 2 else "kernel/patches/p0-1215" if i < 5 else
               "kernel/patches/latency16" if i < 29 else "tests/proj63/stage3")
        raw = git(sub + "/" + row["patch"])
        need(sha(raw) == row["sha256"], row)
        apply(old, raw, True)
    upstream = git("evidence/proj63/2026-12-15-p0/build/preimage.sha256")
    pre = {f: h for h, f in (s.split() for s in upstream.decode().splitlines())}
    pre.update({f: h for h, f in (s.split() for s in (root / "prepare03/before").read_text().splitlines())
                if f.startswith("fs/udf/")})
    need(len(pre) == 21 and state(old) == pre, "upstream preimage")
    return pre


def render(old, new):
    buf = bytearray(HEADER)
    for n in sorted(state(new)):
        src = old / n
        label = "a/" + n if src.exists() else "/dev/null"
        data = command(["diff", "-u", "--label", label, "--label", "b/" + n,
                        str(src) if src.exists() else "/dev/null", str(new / n)], old, allowed=(0, 1))
        if data:
            buf.extend(f"diff --git a/{n} b/{n}\n".encode())
            if not src.exists():
                buf.extend(b"new file mode 100644\n")
            buf.extend(data)
    return bytes(buf)


def lint(root, data):
    return command(["perl", "scripts/checkpatch.pl", "--no-tree", "--no-signoff", "--show-types",
                    "--strict", "--patch", "-"], root / "candidate/linux", data, allowed=(0, 1))


LAYOUT = "0dae693817d3881b70150dba5642ffef2c4b4789f74f0a6d1265bfc786f80072"
REVIEW = "94ad3a6630ccfeacbfa6f1a2b3cfb0b999ce5a4555b6915948c01fe15901fcd0"
FILES = {f"kernel/locking/proj63_{item}.c" for item in
         ("rwlock_direct_perf", "rwlock_typed_perf", "rwsem_fifo", "rwsem_fixture", "typed_function")}


def tokens(root, path):
    """Clang raw lexer only. No preprocessing, includes, compilation or linking."""
    data = command(["clang", "-cc1", "-dump-raw-tokens", path], root)
    token = re.compile(rb"(\w+) '(.*?)'\t[^\n]*Loc=<[^\n]*>\n", re.S)
    idx = 0
    seen = []
    while idx < len(data):
        m = token.match(data, idx)
        need(m, f"unparsed clang token {path} at {idx}")
        kind, literal = m.groups()
        idx = m.end()
        if kind == b"unknown":
            need(literal.isspace(), f"non-whitespace unknown in {path}")
            continue
        seen.append([kind.decode(), literal.decode()])
    # Even whitespace in a macro body can distinguish object-like and function-like defines.
    # Preserve all directive lines verbatim, including continuations.
    continuation = False
    directives = []
    for line in (root / path).read_bytes().splitlines(keepends=True):
        if continuation or line.lstrip().startswith(b"#"):
            directives.append(line.decode())
            continuation = line.rstrip(b"\r\n").endswith(b"\\")
    need(seen and not continuation, path)
    return seen, directives


WHY = {
    "AVOID_BUG": "历史客体夹具用 BUG_ON 终止不可信样本。改成告警后继续会改变控制流。保留原断言，限隔离诊断。",
    "MEMORY_BARRIER": "夹具用 acquire/release 等同步事件与状态。未补逐点配对注释，词法复核无法证明弱内存正确性。",
    "VSPRINTF_SPECIFIER_PX": "夹具通过原始地址核对锁与持有者身份。有地址暴露风险，串口留在受控环境，公开前须脱敏。",
    "CONFIG_DESCRIPTION": "原 help 段少于检查器建议的四行。Kconfig 文本和依赖保持原样，扩充说明另审。",
    "FILE_PATH_CHANGES": "原组合新增十一项源码，未擅自指定 Linux 维护人。上游投稿前核对 MAINTAINERS。",
    "LONG_LINE": "原静态初始化宏或组合配置条件超过 100 列。保留预处理行和续行，避免宏边界变化。",
    "SUSPECT_CODE_INDENT": "原夹具的 else 与后续 if 之间有 #endif。双槽开时组成 else if，关闭时单独判断阻塞，保留两配置。",
    "EMBEDDED_FUNCTION_NAME": "event 是串口字段名，blocked 是故障文本。替换为 __func__ 会改变输出协议。",
    "AVOID_EXTERNS": "保留已有局部试验声明，移动头文件或可见性需另验配置组合。",
    "FUNCTION_ARGUMENTS": "原诊断回调 p63_top_recheck 的局部原型省略形参名。补名会改变词法序列。",
    "MACRO_ARG_UNUSED": "DEBUG_RWSEMS_WARN_ON 的参数按调试开关省略。不能为消除告警而强制额外求值。",
    "LEADING_SPACE": "原 typed_action 夹具的两处分支 return 使用空格。无严重错误，本轮只重排五份报错夹具。",
    "TYPO_SPELLING": "acknowledgement 是注释中的英式拼写。本轮逐字保留注释。",
    "UNDOCUMENTED_SETUP": "原诊断启动项未进入 Linux 内核参数手册，只供受控客体选择夹具。",
    "MACRO_ARG_REUSE": "静态初始化宏复用声明名。只应传无副作用的声明标识符，未改变展开方式。",
    "MULTIPLE_ASSIGNMENTS": "保留原运算符和赋值顺序。拆成多个赋值表达式需要另验。",
    "BRACES": "分支的原大括号不对称。加减大括号会改变词法序列。",
    "LINE_SPACING": "原声明或函数之间空行数量与样式建议不符。未扩大到全树排版。",
    "COMPARISON_TO_NULL": "原式显式比较 NULL，改写会更换表达式词法。",
    "OPEN_ENDED_LINE": "保留原有跨行书写，未改表达式。",
    "PARENTHESIS_ALIGNMENT": "参数续行与左括号未完全对齐。保留原作用域与表达式顺序。",
    "SPACING": "运算符或声明空白未完全符合严格建议，单列检查项。",
    "UNNECESSARY_PARENTHESES": "保留原括号和分组，避免词法变动。",
}


def explanations(report):
    rows = ["severity\trule\tpatch_line\tfile\tline\treview"]
    counts = Counter()
    items = re.findall(rb"(?m)^(WARNING|CHECK):([A-Z_]+):[^\n]*\n#(\d+):[ \t]*(?:FILE: ([^:]+):(\d+):)?",
                       report)
    for entry in items:
        sev, rule, diff_line, path, line = [x.decode() for x in entry]
        note = WHY[rule]
        if rule == "MEMORY_BARRIER" and path == "kernel/locking/rwsem.c":
            note = "可选辅助线程先写 next 再 release 发布 ready，写者 acquire 读取 ready。对应 1670 和 1790 行，仍需逐点内存序说明。"
        if not path:
            need(rule == "FILE_PATH_CHANGES", rule)
            path = "added files"
        counts[sev + ":" + rule] += 1
        rows.append("\t".join((sev, rule, diff_line, path, line, note)))
    need(len(items) == 169 + 66 and all(y in WHY for y in (x[1].decode() for x in items)),
         "unexplained checkpatch items")
    return ("\n".join(rows) + "\n").encode(), counts


def run(root, here, tmp, record):
    def compare(name, data):
        path = here / name
        if record and not path.exists():
            path.write_bytes(data)
        need(path.read_bytes() == data, name + " drift")
    receipt = json.loads((here.parent / "source.json").read_bytes())
    old, tested, review = [tmp / f for f in ("base", "tested", "review")]
    base = materialize(root, old, tested, receipt)
    layout = (here / "layout-only.diff").read_bytes()
    need(sha(layout) == LAYOUT, "format delta")
    shutil.copytree(tested, review)
    need(b"offset" not in apply(review, layout), "layout offsets")
    formatted = state(review)
    need(len(formatted) == 32 and set(formatted) == set(receipt["postimage"]), "changed path set")
    changed = {k for k, v in formatted.items() if v != receipt["postimage"][k]}
    need(changed == FILES, changed)
    lex = {}
    for path in sorted(changed):
        before, directives = tokens(tested, path)
        need((before, directives) == tokens(review, path), path + " token drift")
        lex[path] = dict(tokens=len(before), token_sha256=sha(json.dumps(before).encode()),
                         directive_lines=len(directives), directives_sha256=sha("".join(directives).encode()))
    diff = render(old, review)
    need(sha(diff) == REVIEW and b"Signed-off-by:" not in diff and
         not re.search(rb"(?m)^\+\+\+ .*?\.(orig|rej)$", diff), "review identity")
    compare("review.patch", diff)
    need(b"offset" not in apply(review, layout, True) and state(review) == receipt["postimage"],
         "layout reverse")
    # In a temporary non-repo subdirectory; no index or working checkout is touched.
    command(["git", "apply", "--no-index", "--check", "--whitespace=error-all", "-"], old, diff)
    need(b"offset" not in apply(old, diff) and state(old) == formatted, "review forward")
    command(["git", "apply", "--no-index", "--reverse", "--check", "--whitespace=error-all", "-"],
            old, diff)
    need(b"offset" not in apply(old, diff, True) and state(old) == base, "review reverse")
    baseline = lint(root, render(old, tested))
    report = lint(root, diff)
    compare("before.txt", baseline)
    compare("after.txt", report)
    need(b"total: 0 errors, 169 warnings, 66 checks" in report and b"ERROR:" not in report,
         "style errors")
    inventory, counts = explanations(report)
    compare("diagnostics.tsv", inventory)
    full = command(["perl", "scripts/checkpatch.pl", "--no-tree", "--show-types", "--strict",
                    "--patch", "-"], root / "candidate/linux", diff, allowed=(1,))
    need(re.findall(rb"(?m)^ERROR:([A-Z_]+):", full) == [b"MISSING_SIGN_OFF"], "full checkpatch")
    compare("unsigned.txt", full)
    return dict(revision=REV, source_review=sha((here.parent / "source.json").read_bytes()),
                preimage=base, postimage=formatted, layout=LAYOUT, review=REVIEW, lexical=lex,
                token_count=sum(v["tokens"] for v in lex.values()), unchanged_files=27,
                git_apply_whitespace="forward and reverse check passed",
                gnu_patch="zero fuzz, zero offset, exact forward and reverse",
                checkpatch=counts, full_checkpatch_only_error="MISSING_SIGN_OFF",
                build_or_guest="not run for this rendering")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--record", action="store_true", help="save missing derived reports")
    cli.add_argument("--scratch", type=Path)
    args = cli.parse_args()
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(dir=(args.scratch or here).resolve(), prefix="style-") as td:
        print(json.dumps(run(args.root.resolve(), here, Path(td), args.record), indent=2))
