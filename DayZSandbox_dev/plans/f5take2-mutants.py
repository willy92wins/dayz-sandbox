"""F5 parte 2 (brief 2026-12-02-m1-f5-tomas-2): mutaciones G1-G13 del backend y la web.

Cada una se aplica, se corre solo lo que la debe matar y se restaura. Las del mod las cubre
la X4 de M26 en test_mod_static.py.

Uso, desde DayZSandbox_dev/ con NODE_PATH y PLAYWRIGHT_BROWSERS_PATH del gate:
    python3 plans/f5take2-mutants.py [G1,G5,...]
Sale 0 si mueren todas las elegidas. No corras otra suite a la vez.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SK = "app/backend/take_skew.py"
TL = "app/backend/take_live.py"
BR = "app/backend/bridge.py"
TP = "app/web/src/panels/TakesPanel.tsx"

# (id, [(fichero, viejo, nuevo, veces)], (guion, filas) o None, pruebas unitarias o None)
MUTANTS = [
    ("G1", [(SK, "        if hi <= 100:", "        if hi < 100:", 1)], None, "test_take_skew.py"),
    ("G2", [(SK, "        elif lo > 100:", "        elif lo >= 100:", 1)], None, "test_take_skew.py"),
    ("G3", [(SK, '            lo_ms = a["lo_ms"] - cam_hi', '            lo_ms = a["lo_ms"] - cam_lo', 1)], None, "test_take_skew.py"),
    ("G4", [(SK, 'q["fto"] == 0', 'q["fto"] <= 2', 1)], None, "test_take_skew.py"),
    ("G5", [(SK, "        if not _is_int(fto) or fto < 0:", "        if not _is_int(fto):", 1)], None, "test_take_skew.py"),
    ("G6", [(TL, "        if len(same) >= 3:", "        if len(same) >= 2:", 1)], None, "test_f5_take.py"),
    ("G7", [(TL, "            last3 = same[-3:]", "            last3 = same[:3]", 1)], None, "test_f5_take.py"),
    ("G8", [(TL, '                    if item["veredicto"] == "pasa":', "                    if False:", 1)], None, "test_f5_take.py"),
    ("G9", [(BR, "                        ok_read = valid_skew_read(read)", "                        ok_read = True", 1)], None, "test_f5_take.py"),
    ("G10", [(TL, " and was_rolling and ", " and ", 1)], None, "test_f5_take.py"),
    ("G11", [(TP, "if (a.veredicto === 'pasa') ver = 'cumple \\u2264 100 ms';", "if (a.veredicto !== 'falla') ver = 'cumple \\u2264 100 ms';", 1)], ("tomas", "TM7"), None),
    ("G12", [(TP, "? 'Desfase sin medir'", "? ''", 1)], ("tomas", "TM7"), None),
    ("G13", [(TP, "const kind = a.kind === 'gesture' ? 'gesto' : 'movimiento';", "const kind = 'movimiento';", 1)], ("tomas", "TM7"), None),
]

def run(cmd, env=None):
    p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def build():
    p = subprocess.run(["npm", "run", "build"], cwd=os.path.join(ROOT, "app/web"),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def main():
    pick = set(sys.argv[1].split(",")) if len(sys.argv) > 1 else None
    results = []
    for mid, edits, e2e, unit in MUTANTS:
        if pick and mid not in pick:
            continue
        saved = {}
        try:
            for path, old, new, times in edits:
                full = os.path.join(ROOT, path)
                if full not in saved:
                    with open(full, encoding="utf-8") as f:
                        saved[full] = f.read()
                with open(full, encoding="utf-8") as f:
                    s = f.read()
                if s.count(old) != times:
                    raise SystemExit("%s: el ancla aparece %d veces en %s" % (mid, s.count(old), path))
                with open(full, "w", encoding="utf-8") as f:
                    f.write(s.replace(old, new))
            killed_by = []
            if unit:
                rc, _ = run([sys.executable, "-m", "unittest", "discover", "-s", "app/tests", "-t", "app", "-p", unit])
                if rc != 0:
                    killed_by.append(unit)
            if any(p.startswith("app/web/") for p, _o, _n, _t in edits):
                rc, out = build()
                if rc != 0:
                    killed_by.append("build")
            if e2e and "build" not in killed_by:
                guion, rows = e2e
                env = dict(os.environ, DSBX_GUION=guion, DSBX_ONLY=rows)
                rc, out = run([sys.executable, "app/tests/e2e_studio.py"], env=env)
                if rc != 0 or "FALLA" in out or "PARCIAL" not in out:
                    killed_by.append(rows)
            verdict = "MUERE" if killed_by else "VIVE"
            results.append((mid, verdict, killed_by))
            print("%s %s %s" % (mid, verdict, ",".join(killed_by)), flush=True)
        finally:
            for full, text in saved.items():
                with open(full, "w", encoding="utf-8") as f:
                    f.write(text)
    build()
    alive = [m for m, v, _k in results if v == "VIVE"]
    print("vivas: %s" % (",".join(alive) or "ninguna"))
    return 1 if alive else 0


if __name__ == "__main__":
    sys.exit(main())
