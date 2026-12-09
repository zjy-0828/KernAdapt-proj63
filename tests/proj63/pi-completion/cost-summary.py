"""Mean caller CPU (ns/request) for separate diagnostic boots."""
import csv
from pathlib import Path
import statistics
import sys

writer = csv.writer(sys.stdout, lineterminator="\n")
writer.writerow(["boot","L_wake_W","L_wait_W","L_unlock","L_wait_H","L_verify","W_notify","H_unlock","H_notify","H_acquire","L_owner_check"])
segments = [(0,1),(1,2),(3,4),(4,5),(5,6),(7,8),(9,10),(10,11),(12,9),(13,14)]
for path in sorted(Path(sys.argv[1]).glob("*.serial")):
    rows = [line.split() for line in path.read_text(errors="replace").splitlines() if line.startswith("OPCPU ")]
    if [row[1] for row in rows] != [f"seq={i}" for i in range(128)]:
        raise ValueError(f"incomplete CPU diagnostic: {path}")
    times = [list(map(int,row[2:])) for row in rows]
    if any(len(row)!=15 or any(row[b]<row[a] for a,b in segments) for row in times):
        raise ValueError(f"invalid caller timestamps: {path}")
    writer.writerow([path.stem,*[round(statistics.mean(row[b]-row[a] for row in times)) for a,b in segments]])
