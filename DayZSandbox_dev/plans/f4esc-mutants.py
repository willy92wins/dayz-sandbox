"""F4 Esc, fin de camino y parada con menu (reglas M22 y M23, 2026-12-02): cada mutante quita una parte del reapuntalado con la camara activa
y solo su regla debe caer. Uso, desde DayZSandbox_dev/:  python3 plans/f4esc-mutants.py  (sale 0 si mueren todos)."""
import shutil
import sys
import tempfile
from pathlib import Path

DEV = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEV))
from app.tests.test_mod_static import ALL_CHECKS  # noqa: E402

MOD = DEV.parent / "DayZSandbox"
F = "scripts/5_Mission/DSBX_CamClient.c"
MUTANTS = [
    ("E1", "sin ReassertWhileActive en Tick", "\t\tif (m_Active)\n\t\t{\n\t\t\tReassertWhileActive();\n\t\t}\n", ""),
    ("E2", "sin reponer el control",
     "\t\t\tmg.PlayerControlDisable(INPUT_EXCLUDE_ALL);\n\t\t}\n\t\tif ((ReadHudFlagsMask()",
     "\t\t}\n\t\tif ((ReadHudFlagsMask()"),
    ("E3", "sin reponer el HUD",
     "\t\t\tApplyHiddenHudFlags();\n\t\t}\n\t\tif (ReadAuxVisMask() != 0)",
     "\t\t}\n\t\tif (ReadAuxVisMask() != 0)"),
    ("E4", "bits sin QUICKBAR_DISABLE", "CAM_HUD_HIDDEN_BITS = 391;", "CAM_HUD_HIDDEN_BITS = 263;"),
    ("E5", "al final del camino se queda quieta", "\t\t\tStop();\n\t\t\treturn;\n\t\t}\n\t\tApplyAt(m_T);",
     "\t\t\tm_Playing = false;\n\t\t\treturn;\n\t\t}\n\t\tApplyAt(m_T);"),
    ("E6", "parar con menu abierto devuelve el control ya",
     "\t\tif (IsMenuOpen())\n\t\t{\n\t\t\tm_PendingRelease = true;\n\t\t}\n\t\telse\n\t\t{\n\t\t\tSetPlayerControlDisabled(false);\n\t\t}",
     "\t\tSetPlayerControlDisabled(false);"),
    ("E7", "el control pendiente no vuelve nunca",
     "\t\t\tm_PendingRelease = false;\n\t\t\tSetPlayerControlDisabled(false);\n\t\t}\n\t\tif (m_Active)",
     "\t\t\tm_PendingRelease = false;\n\t\t}\n\t\tif (m_Active)"),
    ("E8", "soltar la camara sin devolver la vista", "\t\t\t\t\tg_Game.SelectPlayer(null, viewer);\n", ""),
]


def main():
    alive = []
    for mid, desc, old, new in MUTANTS:
        rule = "M23" if mid in ("E5", "E6", "E7", "E8") else "M22"
        tmp = Path(tempfile.mkdtemp()) / "DayZSandbox"
        shutil.copytree(MOD, tmp)
        path = tmp / F
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit("%s: el ancla aparece %d veces" % (mid, text.count(old)))
        path.write_text(text.replace(old, new), encoding="utf-8")
        failed = [k for k, fn in ALL_CHECKS.items() if fn(tmp)]
        dies = failed == [rule]
        if not dies:
            alive.append(mid)
        print(mid, "MUERE" if dies else "VIVE", failed, desc, flush=True)
        shutil.rmtree(tmp.parent)
    print("vivas: %s" % (",".join(alive) or "ninguna"))
    return 1 if alive else 0


if __name__ == "__main__":
    sys.exit(main())
