from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path

ARCHIVE = Path("C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda")
ROOT = Path(__file__).resolve().parents[2]
r7 = json.loads((ROOT / "_encargo/r7/ref/procedencia.json").read_text(encoding="utf-8"))
r18 = json.loads((ROOT / "_encargo/r18/procedencia_r18.json").read_text(encoding="utf-8"))
cited = list(r18["sesiones"])
cited_ids = [s["run"] for s in cited]
r7_ids = [s["run"] for s in r7["sesiones"]]
disk = []
for d in sorted(ARCHIVE.glob("run_*")):
    if not d.is_dir():
        continue
    p = d / "datos" / "samples.json"
    if not p.is_file():
        continue
    raw = p.read_bytes()
    doc = json.loads(raw)
    rows = doc.get("samples") or []
    n_done = sum(1 for r in rows if r.get("status") == "done")
    disk.append(
        {
            "run": d.name,
            "n_done": n_done,
            "n_rows": len(rows),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    )
disk_ids = [x["run"] for x in disk]
extra = [x for x in disk if x["run"] not in cited_ids]
print("n_disk", len(disk))
print("n_cited_r18", len(cited))
print("n_r7", len(r7_ids))
print("SUM cited done (procedencia r18 campo done)", sum(s["done"] for s in cited))
print("SUM r7 done", sum(s["done"] for s in r7["sesiones"]))
print("SUM disk n_done", sum(x["n_done"] for x in disk))
print("extra", [x["run"] for x in extra])
print("CITADAS")
for s in cited:
    d = next(x for x in disk if x["run"] == s["run"])
    print(s["run"], "done_meta", s["done"], "done_scan", d["n_done"], d["sha256"])
print("EXTRA")
for x in extra:
    print(x["run"], x["n_done"], x["sha256"])

target = 47249
by_id = {x["run"]: x["n_done"] for x in disk}
print("BUSCA 47249")
found = []
# all subsets of 16 is 65536, ok
ids = disk_ids
n = len(ids)
for r in range(0, n + 1):
    for comb in itertools.combinations(ids, r):
        s = sum(by_id[i] for i in comb)
        if s == target:
            found.append(comb)
            if len(found) >= 8:
                break
    if len(found) >= 8:
        break
print("n_combos_found_cap8", len(found))
for comb in found:
    print("combo n=", len(comb), sorted(comb))
if not found:
    # closest
    best = None
    for r in range(0, n + 1):
        for comb in itertools.combinations(ids, r):
            s = sum(by_id[i] for i in comb)
            dist = abs(s - target)
            if best is None or dist < best[0]:
                best = (dist, s, comb)
    print("closest", best[0], "sum", best[1], "n", len(best[2]), sorted(best[2]))
