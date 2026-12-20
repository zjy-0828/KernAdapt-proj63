#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline in-memory regression checks, no guest or synthetic result files."""
import ast
from collections import Counter
from pathlib import Path
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import check2
sys.modules["check"]=check2
from selftest import Synthetic


class Transport(unittest.TestCase):
    def test_unchanged_witness_checks(self):
        def functions(name):
            return {f.name:ast.dump(f) for f in ast.parse((HERE/name).read_bytes()).body
                    if isinstance(f,(ast.FunctionDef,ast.ClassDef))}
        a,b=functions("check.py"),functions("check2.py")
        for name in ("plan","readone","monitor","fields","Reader","event_map","order","mutex_case",
                     "rwsem_case","pair","old","v5","chronology","mutations"):
            self.assertEqual(a[name],b[name],name)

    def test_locations(self):
        channels=Counter()
        labels=check2.plan()
        for name in labels:
            path,sha=check2.disk(name)
            channels[sha]+=1
            mode,num,arm=name.split("-")
            expected="retries/" if name=="v5-01-A" else "boots/"
            self.assertEqual(check2.bootpath(name),expected+name)
            if mode in ("pair","compat"):
                self.assertTrue(path.endswith("/busy.cpio"))
            elif mode=="old" and num=="01":
                self.assertTrue(path.endswith("/"+arm+"/old.cpio"))
            else:
                self.assertTrue(path.endswith("/framed/"+mode+".cpio"))
        self.assertEqual(channels[check2.FRAMED["v5"]],6)
        self.assertEqual(channels[check2.FRAMED["old"]],18)
        self.assertEqual(channels[check2.BUSY],46)
        self.assertNotIn(check2.RT_AUX,channels)
        with self.assertRaisesRegex(ValueError,"unknown excluded"):
            check2.disk("v5-01-B",True)

    def test_never_repair_original(self):
        root=HERE.parents[1]/"legacy01"
        record=check2.readone(root/"boots"/check2.BAD_NAME)
        catalog={"A":dict(kernel=check2.KERNEL["A"])}
        with self.assertRaisesRegex(ValueError,"wrong initrd"):
            check2.verify(check2.BAD_NAME,record,catalog)
        with self.assertRaisesRegex(ValueError,"row order P63RUN_TRIGGER_BEGIN"):
            check2.verify(check2.BAD_NAME,record,catalog,True)
        for field in ("meta","result"):
            record[field]["initrd"]=check2.FRAMED["v5"]
        with self.assertRaisesRegex(ValueError,"wrong cmd"):
            check2.verify(check2.BAD_NAME,record,catalog)
        for field in ("meta","result"):
            record[field]["cmd"][-3]=check2.disk(check2.BAD_NAME)[0]
        with self.assertRaisesRegex(ValueError,"row order P63RUN_TRIGGER_BEGIN"):
            check2.verify(check2.BAD_NAME,record,catalog)


if __name__=="__main__":
    unittest.main(verbosity=2)
