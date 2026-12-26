# SPDX-License-Identifier: MIT
"""Emit only approved normal-functional fixtures; never build or boot."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def generate(kind):
    if kind in ("cost", "handoff"):
        yield (ROOT / (kind + ".c")).read_text()
        return
    if kind == "pressure":
        import subprocess, sys
        yield subprocess.check_output([sys.executable, "-B", str(ROOT / "pressure.py")], text=True)
        return
    if kind in ("spin", "mixed"):
        yield """#include <linux/proj63_spin_pi.h>
#if !defined(CONFIG_PROVE_LOCKING) || !defined(CONFIG_DEBUG_ATOMIC_SLEEP)
#error "strict spin test requires lockdep and atomic sleep checking"
#endif
"""
        for name in ["coverage.c", "spin.c", "rekey.c", "promote.c"] + (["stress.c","sources.c","graph.c","race.c","reader_exit.c","scale.c","reservation.c"] if kind=="mixed" else []):
            data=(ROOT / name).read_text()
            if name in ("scale.c","reservation.c"):
                yield "#define KA_MULTI_TEST"
                yield data
                yield "#undef KA_MULTI_TEST"
            else:
                yield data
        return
    # The final preprocessed config, not a nominal variant name, gates use.
    yield """/* Generated from the scoped normal-function fixtures. */
#include <linux/kconfig.h>
#if !defined(CONFIG_BUG) || !defined(CONFIG_PROVE_LOCKING) || \\
    !defined(CONFIG_DEBUG_ATOMIC_SLEEP)
#error "scoped functional fixtures require strict debug configuration"
#endif
#if !defined(CONFIG_PROJ63_MUTEX_PI) || !defined(CONFIG_PROJ63_RWSEM_PI) || \\
    !defined(CONFIG_PROJ63_RWSEM_READER_PI)
#error "scoped functional fixtures retain the Q PI baseline"
#endif
#if defined(CONFIG_PROJ63_GROUP_ADAPTIVE_WAIT) || \\
    defined(CONFIG_PROJ63_GROUP_SHORT_WAIT) || defined(CONFIG_PROJ63_GROUP_UDF)
#error "unrelated Stage4 features must remain off"
#endif
"""
    if kind == "off":
        yield """#if defined(CONFIG_PROJ63_GROUP_PI) || defined(CONFIG_PROJ63_SOURCE_PI)
#error "off fixture requires GROUP and SOURCE off"
#endif
"""
        names = ["coverage.c"]
    else:
        yield """#if !defined(CONFIG_PROJ63_GROUP_PI) || !defined(CONFIG_PROJ63_SOURCE_PI)
#error "group fixtures require GROUP and SOURCE"
#endif
"""
        names = {
            "group": ["coverage.c", "sources.c", "graph.c", "race.c", "reader_exit.c"],
            "scale": ["scale.c"],
            "bridge": ["transfer.c"],
            "reservation": ["reservation.c"],
        }.get(kind)
    if kind == "storm":
        # Bind only the normal group adapter shared by both writeback tests,
        # not the separate BRIDGE actor/initialization.
        yield (ROOT / "transfer.c").read_text().split("#define NR3", 1)[0]
        yield "#define R3_CHECK\n"
        yield (ROOT / "storm.c").read_text()
    elif names:
        for name in names:
            yield (ROOT / name).read_text()
    else:
        raise ValueError(kind)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", choices=("off", "group", "scale", "bridge", "storm", "reservation", "spin", "mixed", "cost", "handoff", "pressure"))
    args = parser.parse_args()
    print("\n".join(generate(args.fixture)), end="\n")

if __name__ == "__main__":
    main()
