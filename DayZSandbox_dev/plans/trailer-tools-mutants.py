"""Herramientas del tráiler (briefs 2026-12-02 ambiente y 2026-12-01 F4 parte 2): mutaciones T1-T16.

Cada una se aplica, se corre solo lo que la debe matar y se restaura. Las del mod las cubren
las X4 de M24 y M25 en test_mod_static.py.

Uso, desde DayZSandbox_dev/ con NODE_PATH y PLAYWRIGHT_BROWSERS_PATH del gate:
    python3 plans/trailer-tools-mutants.py [T1,T5,...]
Sale 0 si mueren todas las elegidas. No corras otra suite a la vez.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PP = "app/web/src/panels/PropertiesPanel.tsx"
CP = "app/web/src/panels/CamerasPanel.tsx"
EL = "app/backend/env_live.py"
CL = "app/backend/camera_live.py"
SV = "app/backend/server.py"
SO = "app/backend/store.py"

# (id, [(fichero, viejo, nuevo, veces)], (guion, filas) o None, pruebas unitarias o None)
MUTANTS = [
    ("T1", [(EL, '("rain_m", "e_rain_m", "lluvia", 10),', '("rain_m", "e_rain_m", "lluvia", 11),', 1)], None, "test_env_live.py"),
    ("T2", [(EL, '        if delta > 60:', '        if delta > 120:', 1)], None, "test_env_live.py"),
    ("T3", [(EL, '    if _is_int(snow_asked) and snow_asked >= 0:', '    if _is_int(snow_asked):', 1)], None, "test_env_live.py"),
    ("T4", [(EL, '    e_snow = -1 if snow is None else round(float(snow) * 1000)', '    e_snow = 0 if snow is None else round(float(snow) * 1000)', 1)], None, "test_env_live.py"),
    ("T5", [(SV, '                self.send_json(403, fail("forbidden", "Solo la persona aplica el ambiente"))\n                return\n', '', 1)], None, "test_env_live.py"),
    ("T6", [(EL, '        if amb_errs:', '        if False:', 1)], None, "test_env_live.py"),
    ("T7", [(EL, '    return _is_int(frozen) and frozen in (0, 1)', '    return _is_int(frozen)', 1)], None, "test_env_live.py"),
    ("T8", [(SO, '                if key != "nieve":', '                if False:', 1)], None, "test_store.py"),
    ("T9", [(PP, "[{ name: 'ambient.set', args: { nieve: on ? 0 : null } }]", "[{ name: 'ambient.set', args: { nieve: 0 } }]", 1)], ("ambiente", "AM2"), None),
    ("T10", [(PP, "return `Aplicado, pero no coincide: ${(live.diffs ?? []).join(', ')}`;", "return 'Aplicado, pero no coincide';", 1)], ("ambiente", "AM4"), None),
    ("T11", [(SV, '                self.send_json(403, fail("forbidden", "Solo la persona suelta la camara libre"))\n                return\n', '', 1)], None, "test_f4_camera.py"),
    ("T12", [(CL, '        if prev is not None and not seq > prev:', '        if False:', 1)], None, "test_f4_camera.py"),
    ("T13", [(CL, '    if mode == "free" and (playing != 0 or cam_id != ""):', '    if False:', 1)], None, "test_f4_camera.py"),
    ("T14", [(CP, '    y: (pose[1] - ground) / 1000,', '    y: pose[1] / 1000,', 1)], ("camaras", "CM10"), None),
    ("T15", [(PP, '          list[idx] = keyFromGameCam(gameCam, prev.focus, prev.t);', '          list[idx] = keyFromGameCam(gameCam, prev.focus, prev.t + 1);', 1)], ("camaras", "CM12"), None),
    ("T16", [(CP, '            const isNew = seq > markBaseline;', '            const isNew = seq >= markBaseline;', 1)], ("camaras", "CM10"), None),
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
