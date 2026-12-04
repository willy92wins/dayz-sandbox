import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
import s_mapa_eval as EV

p = Path(r"_encargo/recertvu/diag_sessions/r2a/diag_r1.jsonl")
lines = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
pt = [x for x in lines if x.get("kind")=="patch" and x.get("candidate")=="R2A31"][0]
rows = pt["rows"]
print("sea_class_m field:", pt.get("sea_class_m"), "step:", pt.get("step_px_m"))
# check cells y<=1 and sea_b
bad = []
for r in range(16):
    for c in range(16):
        y, sb = rows[r][c]
        if y <= 1.0 and sb != 1.0:
            bad.append((r,c,y,sb))
        if y > 1.0 and sb != 0.0:
            bad.append((r,c,"high-sea0-bad",y,sb))
print("cells y<=1 but sea_b!=1:", len(bad))
for b in bad[:20]: print(b)
# central line col 8
line = [rows[k][8] for k in range(16)]
print("central col8:")
for k,cell in enumerate(line): print(k, cell)
