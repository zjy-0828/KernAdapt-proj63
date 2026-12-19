#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic parser tests only. Never load a guest image or start a VM."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import serial, config, ARMS


class TextConfig:
    def __init__(self, text):
        self.text = text

    def read_text(self):
        return self.text


class Parser(unittest.TestCase):
    def test_counters(self):
        for arm in ARMS:
            with self.subTest(arm=arm):
                legacy = arm in ("base", "rt")
                pg = arm in ("observe", "progress")
                rt = int(arm == "rt")
                tag = f"synthetic-{arm}-01"
                line = f"console=ttyS0 ka15={tag}"
                log = ["Linux version 6.18.0 synthetic", "Lock dependency validator: test",
                       "Kernel command line: "+line,
                       f"KA15 BEGIN arm={arm} id={tag} rt={rt} typed={1-rt} reader={int(pg)} "
                       f"observe={int(arm=='observe')} cpus=4 r=101 w=102 next=103"]
                for n in range(100, 1001, 100):
                    log.append(f"KA15 STEP n={n} positive={n} delayed={n} stale_target={legacy*n} "
                               f"fast={int(not legacy)*n} downgrade={n} grant={pg*n} cancel={n} "
                               f"guard_cancel={pg*n} retry={n} payload={2*n}")
                log += [f"KA15 END arm={arm} id={tag} rounds=1000 clean=1 lockdep=1", "KA_GUEST_DONE"]
                raw = "\n".join(log)+"\n"
                self.assertEqual(serial(raw, arm, tag, line)["retry"], 1000)
                changes = {"r=101": "r=102", "positive=100 ": "positive=0 ",
                           "delayed=100 ": "delayed=0 ", "stale_target=": "stale_target=9",
                           "fast=": "fast=9", "grant=": "grant=9", "retry=100 ": "retry=0 ",
                           "cancel=100 ": "cancel=0 ", "guard_cancel=": "guard_cancel=9",
                           "payload=200\n": "payload=250\n", "clean=1": "clean=0",
                           "lockdep=1": "lockdep=0", "KA_GUEST_DONE": "WARNING: broken\nKA_GUEST_DONE",
                           tag: "other-id", log[6]+"\n": ""}
                for original, replacement in changes.items():
                    self.assertIn(original, raw)
                    with self.assertRaises(ValueError, msg=original):
                        serial(raw.replace(original, replacement, 1), arm, tag, line)
                with self.assertRaises(ValueError):
                    serial(raw+raw, arm, tag, line)

    def test_configs(self):
        for arm in ARMS:
            with self.subTest(arm=arm):
                bits = ("X86_64 SMP IKCONFIG PREEMPT PREEMPT_COUNT RT_MUTEXES PROVE_LOCKING "
                        "LOCKDEP DEBUG_LOCK_ALLOC DEBUG_RT_MUTEXES DEBUG_ATOMIC_SLEEP").split()
                if arm == "rt":
                    bits += ["PREEMPT_RT"]
                else:
                    bits += ["DEBUG_RWSEMS", "PROJ63_RWSEM_PI", "PROJ63_RWLOCK_PI"]
                if arm in ("observe", "progress"):
                    bits += ["PROJ63_RWSEM_READER_PI"]
                if arm == "observe":
                    bits += ["PROJ63_THREAD_RWLOCK_OBSERVE"]
                text = "".join("CONFIG_"+bit+"=y\n" for bit in bits)
                config(TextConfig(text), arm)
                for suffix in ("LOCK_STAT", "PROJ63_MUTEX_PI", "PREEMPT_RT", "DEBUG_RWSEMS"):
                    with self.assertRaises(ValueError):
                        config(TextConfig(text+f"CONFIG_{suffix}=y\n"), arm)
                with self.assertRaises(ValueError):
                    config(TextConfig(text.replace("DEBUG_ATOMIC_SLEEP=y", "DEBUG_ATOMIC_SLEEP=n")), arm)


if __name__ == "__main__":
    unittest.main()

