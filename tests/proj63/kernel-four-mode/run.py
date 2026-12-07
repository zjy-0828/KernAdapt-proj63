"""Cold boot the original eight-case kernel fixture using the four-mode runner."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
for name in ('repo','images','qemu-lab','initrd','out'):
    p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--mask', default='0,2,4,6')
a=p.parse_args()
spec=spec_from_file_location('four_mode',a.repo/'tests/proj63/four-mode/run.py')
driver=module_from_spec(spec)
spec.loader.exec_module(driver)
a.profile='futex'
a.pilot=False
driver.main(a,mask=a.mask,solo_description="original eight-case kernel fixture",
            workload_description="ordinary mutex, fixed 250000 critical and 12000000 interference iterations, original seven and retry cases; no application workload")
