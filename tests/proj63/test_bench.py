#!/usr/bin/env python3
"""Exercise the unprivileged workload and offline summary through their CLIs."""
import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[2]
bench = root / "envr/build/bin/owner_progress_bench"
for args in (["--critical-us", ""], ["--threads", "2147483647", "--hog-threads", "1"]):
    result = subprocess.run([bench, "--mode", "convoy", *args], capture_output=True)
    assert result.returncode == 2, result

cpu = max(os.sched_getaffinity(0))
with subprocess.Popen(["taskset", "-c", str(cpu), bench, "--mode", "convoy",
                       "--threads", "2", "--hog-threads", "1", "--pin-cpus", "2",
                       "--duration", "1", "--start-delay-ms", "0"],
                      stdout=subprocess.PIPE, text=True) as proc:
    tasks = Path(f"/proc/{proc.pid}/task")
    deadline = time.monotonic() + 5
    while len(list(tasks.iterdir())) < 4:
        assert time.monotonic() < deadline and proc.poll() is None
        time.sleep(0.01)
    time.sleep(0.1)
    for task in tasks.iterdir():
        assert os.sched_getaffinity(int(task.name)) == {cpu}, task
    output, _ = proc.communicate(timeout=10)
    assert proc.returncode == 0 and "Lock wait p99 " in output

with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    config = directory / "owner_progress_microbench_config.json"
    config.write_text('{"fixture": true}')
    raw = directory / "owner_progress/raw/default_t2_r01"
    raw.mkdir(parents=True)
    (raw / "env.json").write_text('{"scheduler":"default","threads":2,"bench_returncode":0}')
    (raw / "owner_progress.json").write_text('{"counters":{"contention_events":1}}')
    (raw / "bench.log").write_text(output)
    subprocess.run([sys.executable, root / "src/lockcoop/scripts/owner_progress/run_owner_progress_microbench.py",
                    "--phase", "summarize", "--root", directory, "--schedulers", "default",
                    "--threads", "2"], check=True)
    with (directory / "summary_owner_cases.csv").open() as handle:
        assert next(csv.DictReader(handle))["n"] == "1"
    assert config.read_text() == '{"fixture": true}'
print("PASS  argument validation, inherited CPU affinity and offline summary")
