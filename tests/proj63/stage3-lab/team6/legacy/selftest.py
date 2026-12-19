#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic in-memory protocol checks only. No guest, no archived boot reads."""
import sys
import unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check
sys.path.insert(0, str(HERE.parents[1]/"repo/tests/rwlock"))
from test_synthetic import make


def old_rows(pi):
    out=[f"P63TL_BEGIN pi={pi} control=0"]
    roles={"L":(1,79),"R1":(1,79),"H":(2,19),"R2":(2,59),"W":(3,19)}
    for c in ["writer_reader","writer_writer","readers_writer"]:
        def emit(role,phase,r,w,ev,state=0):
            cpu,base=roles[role]
            eff=19 if pi and phase=="with_waiter" else base
            out.append(f"P63TL case={c} role={role} phase={phase} tid={cpu+50} cpu={cpu} base={base} eff={eff} "
                       f"readers={r} writers={w} state={state} evidence={ev}")
        if c.startswith("writer"):
            out.append(f"P63TL_PULSE case={c} active={pi} owner_on_cpu={1-pi} done=1 cpu=1 base=9")
            wr=int(c=="writer_writer")
            emit("L","acquired",0,1,1-pi)
            emit("H","waiting",0,1,1 if pi else (511 if wr else 767),2*pi)
            emit("L","with_waiter",0,1,1)
            emit("L","released",0,0,0)
            emit("H","acquired",1-wr,wr,1-pi)
            emit("H","released",0,0,0)
        else:
            emit("R1","acquired",1,0,1-pi)
            emit("R2","acquired",2,0,1-pi)
            emit("W","waiting",2,0,1 if pi else 1280,2*pi)
            emit("R1","shared",2,0,1)
            emit("R2","shared",2,0,1)
            emit("R2","released",1,0,0)
            emit("R1","last",1,0,1)
            emit("R1","released",0,0,0)
            emit("W","acquired",0,1,1-pi)
            emit("W","released",0,0,0)
        out.append(f"P63TL_END case={c} violations=0")
    for k in ("read","write","read_irqsave","write_irqsave","read_bh","write_bh"):
        irq,bh=int("irqsave" in k),int("bh" in k)
        out.append(f"P63TL_NATIVE op={k} held={1+bh*512} irq={irq} bh={bh} after=0 restored=1")
    return out


class Synthetic(unittest.TestCase):
    def test_plan(self):
        plan=check.plan()
        self.assertEqual(len(set(plan)),72)
        self.assertEqual(plan[6:9],["v5-01-A","v5-01-B","v5-01-on"])
        self.assertEqual(plan[15:18],["v5-02-on","v5-02-B","v5-02-A"])
        self.assertEqual(plan[-2:],["pair-20-on","pair-20-off"])

    def test_old(self):
        for pi in (0,1):
            rows=old_rows(pi)
            self.assertEqual(check.old(check.Reader(rows),pi),dict(typed=3,native=6))
            with self.assertRaisesRegex(ValueError,"old holder"):
                check.old(check.Reader([x.replace("evidence=1","evidence=0") if "phase=with_waiter" in x
                                        else x for x in rows]),pi)
            with self.assertRaisesRegex(ValueError,"row order"):
                check.old(check.Reader(rows[:-1]+rows[-2:-1]),pi)

    def test_v5(self):
        for arm in "ABC":
            rows=[x for x in make(arm,False).decode().splitlines() if x.startswith("P63TR_")]
            self.assertEqual(check.v5(check.Reader(rows),"on" if arm=="C" else arm),dict(v5=1))
        with self.assertRaisesRegex(ValueError,"V5 slot owner"):
            check.v5(check.Reader([x.replace("owner=201","owner=999") for x in rows]),"on")
        with self.assertRaisesRegex(ValueError,"V5 stage order"):
            check.v5(check.Reader([x.replace("entered=0","entered=1") if "first=2 left=1" in x
                                   else x for x in rows]),"on")
        with self.assertRaisesRegex(ValueError,"V5 donation"):
            check.v5(check.Reader([x.replace("eff=19","eff=120") for x in rows]),"on")


if __name__=="__main__":
    unittest.main(verbosity=2)

