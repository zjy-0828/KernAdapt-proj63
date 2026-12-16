"""Negative controls exercise the parsers even if the outer archive pin is intact."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
import zipfile

kvm = runpy.run_path(str(Path(__file__).with_name("replay_kvm.py")))


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = kvm["STORE"]
        cls.entries = json.loads((store / "index.json").read_bytes())["boots"]
        cls.archive = zipfile.ZipFile(store / "boots.zip")

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def test_corrupt_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.json").write_bytes((kvm["STORE"] / "index.json").read_bytes())
            with self.assertRaises(FileNotFoundError):
                kvm["replay"](root)
            (root / "boots.zip").write_bytes(b"incomplete")
            with self.assertRaisesRegex(ValueError, "changed archive"):
                kvm["replay"](root)

    def test_swapped_boot(self):
        raw = {k: self.archive.read("chain/" + k + ".raw") for k in kvm["CHANNELS"]}
        raw["serial"] = self.archive.read("chain-live/serial.raw")
        with self.assertRaisesRegex(ValueError, "channel hash"):
            kvm["check_boot"]("chain", self.entries["chain"],
                              self.archive.read("chain/terminal.json"), raw)

    def test_false_success(self):
        for name, old, new in [
            ("focused", "eff=39 readers=0 writers=1 value=1", "eff=79 readers=0 writers=1 value=1"),
            ("focused", "value=-4", "value=0"),
            ("focused", "eff=79 readers=2 writers=0", "eff=19 readers=2 writers=0"),
            ("crosscpu", "WITNESS owner=33", "WITNESS owner=34"),
            ("typed", "generation=2", "generation=3"),
            ("u02-clock", "clock=kvm-clock", "clock=other"),
            ("dual", "donor1=H", "donor1=X"),
            ("singleton-hit", "matches=1 expected=1", "matches=0 expected=1"),
            ("singleton-fallback", "order=HW", "order=WH"),
            ("chain", "ns=10 ", "ns=11 "),
            ("chain", "name=full_chain ns=10 base=89 eff=19", "name=full_chain ns=10 base=89 eff=79"),
            ("grant", "count=2 writer_gate=1 writer_entered=0", "count=2 writer_gate=1 writer_entered=1"),
            ("progress", "wlow=162075187", "wlow=1155536280"),
        ]:
            with self.subTest(case=name, mutation=old):
                s = self.archive.read(name + "/serial.raw").decode()
                self.assertIn(old, s)
                with self.assertRaises(ValueError):
                    kvm["check_events"](name, s.replace(old, new, 1))

    def test_warmup(self):
        s = self.archive.read("lp2-aa-1/serial.raw").decode()
        with self.assertRaisesRegex(ValueError, "trial order"):
            kvm["sample"](s.replace("i=1 warm=1", "i=1 warm=0"), "B", "mutex_pi")


if __name__ == "__main__":
    unittest.main()
