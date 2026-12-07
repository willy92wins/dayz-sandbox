"""Apoyo en el suelo de los edificios de una escena (2026-12-06).

Medido antes del arreglo:
- Partida F2P del 24-nov (evidence/m1/F2P/*/run/samples/bridge_tap.jsonl, filas de checkpoint
  `[lid, ci, x_mm, y_mm, z_mm, yaw_mdeg, gy_mm]`): los seis Land_* de la escena salen con y_mm == gy_mm
  exacto; los objetos de inventario, de -9 a +53 mm, porque el motor si los apoya.
- p3d de esas clases: autocentrados, con el origen binarizado en el centro de la caja. El LOD visual
  baja de ese origen 1,243 m (Land_Container_1Bo y _1Aoh), 1,684 (Land_Wreck_V3S), 1,448
  (Land_Wreck_Ikarus) y 0,750 (Land_Wreck_Volha_Police): eso quedaba bajo el suelo.

El arreglo pide cada edificio (config House) ya en y = gy + GroundLift(cls), con FLAGS_BUILDING
(FLAGS_ROOT sin ECE_TRACE y con ECE_KEEPHEIGHT). GroundLift es GetBoundingCenter()[1] del modelo, leido
una vez por clase en una copia local estatica del p3d. Nada mueve el objeto tras CreateObjectEx (T3-03 del
brief de F2-partida): el testigo de F2P toma la pose en EEInit, dentro de CreateObjectEx, y F2P-12 la
compara con el censo a 5 cm (qa/f2p_eval.py:96) y F2P-08 a 0,5 m.
"""

import re
import unittest

from app.backend.scene_plan import EPS_Q, SUPPORT_TOL_OBJETO, check_apply_predicate
from app.tests.test_f2_live import DOC_ID, LiveBase
from app.tests.test_mod_static import REAL_MOD_DIR, _find_class_body, _find_method_body, _strip_comments

SCENE_REL = "scripts/3_Game/DSBX_Scene.c"
OPS_REL = "scripts/3_Game/DSBX_SceneOps.c"

ECE_TRACE = 4  # scripts/3_game/ce/centraleconomy.c:10
ECE_KEEPHEIGHT = 524288  # scripts/3_game/ce/centraleconomy.c:28

_CONST_RE = r"\bconst\s+int\s+{name}\s*=\s*(\d+)\s*;"
_KINDOF_RE = re.compile(r"\breturn\s+g_Game\s*\.\s*IsKindOf\s*\(\s*cls\s*,\s*\"House\"\s*\)\s*;")
_MODEL_RE = re.compile(
    r"\bg_Game\s*\.\s*ConfigGetText\s*\(\s*CFG_VEHICLESPATH\s*\+\s*\"\s\"\s*\+\s*cls\s*\+\s*\"\smodel\"\s*,\s*model\s*\)")
_PROBE_RE = re.compile(
    r"\bObject\s+probe\s*=\s*g_Game\s*\.\s*CreateStaticObjectUsingP3D\s*\(\s*model\s*,[^;]*,\s*true\s*\)\s*;")
_BC_RE = re.compile(r"\bvector\s+(\w+)\s*=\s*probe\s*\.\s*GetBoundingCenter\s*\(\s*\)\s*;")
_LIFT_RE = r"\blift\s*=\s*{bc}\s*\[\s*1\s*\]\s*;"
_DELETE_RE = re.compile(r"\bg_Game\s*\.\s*ObjectDelete\s*\(\s*probe\s*\)\s*;")
_CACHE_FIND_RE = re.compile(r"\bs_GroundLift\s*\.\s*Find\s*\(\s*cls\s*,\s*lift\s*\)")
_CACHE_SET_RE = re.compile(r"\bs_GroundLift\s*\.\s*Set\s*\(\s*cls\s*,\s*lift\s*\)\s*;")

_TARGET = "vector targetPos = Vector(fx, gy + lift, fz);"
_BRANCH_RE = re.compile(
    r"else\s+if\s*\(\s*DSBX_Scene\s*\.\s*IsBuildingClass\s*\(\s*clsName\s*\)\s*\)\s*\{(?P<body>[^{}]*)\}")
_LIFT_INIT_RE = re.compile(r"\bfloat\s+lift\s*=\s*0\.0\s*;")


def check_apoyo_suelo(scene_code: str, ops_code: str) -> list[str]:
    """Violaciones de la regla de apoyo sobre el codigo ya sin comentarios."""
    violations = []
    consts = _find_class_body(scene_code, "DSBX_SceneConst") or ""
    root = re.search(_CONST_RE.format(name="FLAGS_ROOT"), consts)
    building = re.search(_CONST_RE.format(name="FLAGS_BUILDING"), consts)
    if not root or not building:
        violations.append("APOYO: faltan FLAGS_ROOT o FLAGS_BUILDING en DSBX_SceneConst")
    elif int(building.group(1)) != (int(root.group(1)) & ~ECE_TRACE) | ECE_KEEPHEIGHT:
        violations.append("APOYO: FLAGS_BUILDING no es FLAGS_ROOT sin ECE_TRACE y con ECE_KEEPHEIGHT")

    scene = _find_class_body(scene_code, "DSBX_Scene") or ""
    is_building = _find_method_body(scene, "IsBuildingClass")
    if not is_building or not _KINDOF_RE.search(is_building):
        violations.append("APOYO: IsBuildingClass no es g_Game.IsKindOf(cls, \"House\") (los Land_ del juego)")
    lift_body = _find_method_body(scene, "GroundLift")
    if not lift_body:
        violations.append("APOYO: falta static float GroundLift(string cls) en DSBX_Scene")
    else:
        bc = _BC_RE.search(lift_body)
        if not _MODEL_RE.search(lift_body):
            violations.append("APOYO: GroundLift no lee el model de CfgVehicles")
        if not _PROBE_RE.search(lift_body):
            violations.append("APOYO: la sonda no es una copia local (createLocal true) del p3d")
        if not bc or not re.search(_LIFT_RE.format(bc=re.escape(bc.group(1))), lift_body):
            violations.append("APOYO: lift no es la componente y de GetBoundingCenter() de la sonda")
        if not _DELETE_RE.search(lift_body):
            violations.append("APOYO: la sonda no se borra")
        if not _CACHE_FIND_RE.search(lift_body) or not _CACHE_SET_RE.search(lift_body):
            violations.append("APOYO: GroundLift no guarda la medida por clase (una sonda por clase)")

    step = _find_method_body(ops_code, "StepCreate")
    if not step:
        violations.append("APOYO: falta StepCreate en DSBX_SceneOps")
        return violations
    if re.search(r"\bobj\s*\.\s*SetPosition\s*\(", step) or "RestOnGround" in step:
        violations.append("APOYO: StepCreate mueve el objeto tras CreateObjectEx (T3-03: el testigo toma la pose en EEInit)")
    branch = _BRANCH_RE.search(step)
    if not branch:
        violations.append("APOYO: falta la rama else if (DSBX_Scene.IsBuildingClass(clsName)) tras la de criaturas")
    else:
        body = branch.group("body")
        if "flags = DSBX_SceneConst.FLAGS_BUILDING;" not in body:
            violations.append("APOYO: un edificio no se crea con FLAGS_BUILDING")
        if "lift = DSBX_Scene.GroundLift(clsName);" not in body:
            violations.append("APOYO: un edificio no lee su apoyo con GroundLift")
    i_init = _LIFT_INIT_RE.search(step)
    i_creature = step.find("flags = DSBX_SceneConst.FLAGS_CREATURE;")
    i_target = step.find(_TARGET)
    i_create = step.find("g_Game.CreateObjectEx(clsName, targetPos,")
    if step.count(_TARGET) != 1 or not i_init or min(i_creature, i_create) < 0:
        violations.append("APOYO: StepCreate no pide el objeto en Vector(fx, gy + lift, fz) con lift inicializado a 0")
    elif branch and not (i_init.start() < i_creature < branch.start() < i_target < i_create):
        violations.append("APOYO: el apoyo se calcula antes de pedir la posicion y de crear, y no en criaturas")
    return violations


def check_diag_solo_en_diag(raw: str, token: str = "GroundDiag") -> list[str]:
    """Cada linea con `token` va dentro de un #ifdef DIAG_DEVELOPER ... #endif (texto crudo)."""
    violations = []
    depth_diag = 0
    stack = []
    for n, line in enumerate(raw.splitlines(), 1):
        s = line.strip()
        m = re.match(r"#\s*(ifdef|ifndef)\s+(\w+)", s)
        if m:
            is_diag = m.group(1) == "ifdef" and m.group(2) == "DIAG_DEVELOPER"
            stack.append(is_diag)
            depth_diag += is_diag
            continue
        if re.match(r"#\s*else\b", s) and stack:
            violations.append(f"APOYO: linea {n}: #else no admitido alrededor del diag")
            continue
        if re.match(r"#\s*endif\b", s) and stack:
            depth_diag -= stack.pop()
            continue
        if token in line and depth_diag == 0:
            violations.append(f"APOYO: linea {n}: {token} fuera de #ifdef DIAG_DEVELOPER")
    return violations


# DayZDiag 1.30, tanda del 6-dic con 886bb00: en GroundDiag, `clip[0][1].ToString()` y `geom[0][1].ToString()`
# daban "Virtual Machine Exception: Index out of range (1 >= 0)", una vez por edificio. Vanilla nunca llama a un
# metodo sobre un doble indice: copia antes el elemento (`vector min = minMax[0];`,
# 4_world/classes/constructionbase.c:304) y usa un solo indice (`value[1].ToString()`,
# 5_mission/gui/debugmonitor.c:131).
_METODO_TRAS_DOBLE_INDICE_RE = re.compile(r"\]\s*\[[^\]]*\]\s*\.\s*\w+\s*\(")


def check_sin_metodo_tras_doble_indice(raw: str) -> list[str]:
    """Ninguna llamada a metodo sobre un elemento con doble indice (`a[i][j].Metodo(`), sin contar comentarios."""
    violations = []
    for n, line in enumerate(_strip_comments(raw).splitlines(), 1):
        if _METODO_TRAS_DOBLE_INDICE_RE.search(line):
            violations.append(f"APOYO: linea {n}: metodo sobre un doble indice")
    return violations


def _real_sources() -> tuple[str, str]:
    scene = _strip_comments((REAL_MOD_DIR / SCENE_REL).read_bytes().decode("utf-8"))
    ops = _strip_comments((REAL_MOD_DIR / OPS_REL).read_bytes().decode("utf-8"))
    return scene, ops


class TestApoyoSueloMod(unittest.TestCase):
    def test_mod_real_cumple(self):
        scene, ops = _real_sources()
        self.assertEqual(check_apoyo_suelo(scene, ops), [])

    def test_mutaciones_tumban_la_regla(self):
        scene, ops = _real_sources()
        orient = "obj.SetOrientation(Vector(fyaw, 0.0, 0.0));"
        self.assertEqual(ops.count(orient), 1)
        self.assertEqual(ops.count(_TARGET), 1)
        mutants = {
            "sin subir": (scene, ops.replace(_TARGET, "vector targetPos = Vector(fx, gy, fz);", 1)),
            "signo cambiado": (scene, ops.replace(_TARGET, "vector targetPos = Vector(fx, gy - lift, fz);", 1)),
            "SetPosition tras crear (T3-03)": (scene, ops.replace(orient, orient + "\nobj.SetPosition(targetPos);", 1)),
            "flags de raiz en edificios": (scene, ops.replace(
                "flags = DSBX_SceneConst.FLAGS_BUILDING;", "flags = DSBX_SceneConst.FLAGS_ROOT;", 1)),
            "sin leer el apoyo": (scene, ops.replace("lift = DSBX_Scene.GroundLift(clsName);", "", 1)),
            "apoyo tambien en criaturas": (scene, ops.replace(
                "flags = DSBX_SceneConst.FLAGS_CREATURE;",
                "flags = DSBX_SceneConst.FLAGS_CREATURE;\nlift = DSBX_Scene.GroundLift(clsName);", 1).replace(
                "else if (DSBX_Scene.IsBuildingClass(clsName))", "if (DSBX_Scene.IsBuildingClass(clsName))", 1)),
            "FLAGS_BUILDING con ECE_TRACE": (scene.replace("29885472", "29885476", 1), ops),
            "sin filtro de edificio": (scene.replace("return g_Game.IsKindOf(cls, \"House\");", "return true;", 1), ops),
            "componente x del centro": (scene.replace("lift = bc[1];", "lift = bc[0];", 1), ops),
            "sonda en red": (scene.replace("Vector(0.0, 0.0, 0.0), 1.0, true);", "Vector(0.0, 0.0, 0.0), 1.0, false);", 1), ops),
            "sonda sin borrar": (scene.replace("g_Game.ObjectDelete(probe);", "", 1), ops),
            "sin guardar por clase": (scene.replace("s_GroundLift.Set(cls, lift);", "", 1), ops),
            "sin helper": (scene.replace("GroundLift(string cls)", "GroundLiftX(string cls)", 1), ops),
        }
        for name, (m_scene, m_ops) in mutants.items():
            with self.subTest(mutante=name):
                self.assertNotEqual((m_scene, m_ops), (scene, ops), "la mutacion no cambio el codigo")
                self.assertNotEqual(check_apoyo_suelo(m_scene, m_ops), [])

    def test_diag_solo_bajo_diag_developer(self):
        for rel in (SCENE_REL, OPS_REL):
            raw = (REAL_MOD_DIR / rel).read_bytes().decode("utf-8")
            with self.subTest(fichero=rel):
                self.assertIn("GroundDiag", raw)
                self.assertEqual(check_diag_solo_en_diag(raw), [])
        raw_ops = (REAL_MOD_DIR / OPS_REL).read_bytes().decode("utf-8")
        fuera = raw_ops.replace("#ifdef DIAG_DEVELOPER\n\t\t\tif (obj.IsInherited(Building))", "\t\t\tif (obj.IsInherited(Building))", 1)
        self.assertNotEqual(fuera, raw_ops)
        self.assertNotEqual(check_diag_solo_en_diag(fuera), [])

    def test_sin_metodo_tras_doble_indice(self):
        ficheros = sorted((REAL_MOD_DIR / "scripts").rglob("*.c"))
        self.assertIn("DSBX_Scene.c", [p.name for p in ficheros])
        for p in ficheros:
            with self.subTest(fichero=p.name):
                self.assertEqual(check_sin_metodo_tras_doble_indice(p.read_bytes().decode("utf-8", "replace")), [])
        malo = 'string s = " clip_min_y=" + clip[0][1].ToString();\n'
        self.assertNotEqual(check_sin_metodo_tras_doble_indice(malo), [])
        bueno = 'vector clipMin = clip[0];\nstring s = " clip_min_y=" + clipMin[1].ToString();\n'
        self.assertEqual(check_sin_metodo_tras_doble_indice(bueno), [])
        comentado = '// antes: clip[0][1].ToString()\nstring s = "";\n'
        self.assertEqual(check_sin_metodo_tras_doble_indice(comentado), [])


# Componente y del boundingCenter (m) en la cabecera ODOL de los p3d del juego 1.30: lo que sube el origen.
BC_Y_ODOL_M = {
    "Land_Container_1Bo": 1.2092,
    "Land_Container_1Aoh": 1.2092,
    "Land_Wreck_V3S": 1.6030,
    "Land_Wreck_Ikarus": 1.4375,
    "Land_Wreck_Volha_Police": 0.7326,
    "Land_Wreck_Volha_Blue": 0.7369,
}


class TestApoyoSueloBackend(LiveBase):
    """Con el arreglo, el origen de estos Land_* queda a bc.y sobre gy: el apply sigue siendo observable."""

    def test_predicado_acepta_la_subida_medida(self):
        gen = {"session": "a" * 16, "op_id": "op-1", "rev": 1, "hash": "0" * 64, "plan_sha256": "0" * 64}
        last = {"session": "a" * 16, "op_id": "op-1", "verb": "scene.apply", "outcome": "done"}
        gy = 300000
        for cls, bc_y in BC_Y_ODOL_M.items():
            lift_mm = round(bc_y * 1000)
            with self.subTest(cls=cls, lift_mm=lift_mm):
                self.assertLessEqual(lift_mm, SUPPORT_TOL_OBJETO - EPS_Q)
                order = {
                    "session": "a" * 16, "op_id": "op-1", "epoch": "e" * 32, "verb": "scene.apply",
                    "args": {
                        "f2": 1, "doc_id": DOC_ID, "rev": 1, "hash": "0" * 64, "plan_sha256": "0" * 64,
                        "caps": {"objeto": 1, "infectado": 0, "animal": 0, "total": -1},
                        "classes": [cls], "lid": ["obj-01"], "ci": [0],
                        "x_mm": [1000], "z_mm": [1000], "yaw_mdeg": [0],
                    },
                    "expectation": {"obj-01": (cls, 1000.0, 1000.0)},
                }
                read = self.scene_read(
                    "e" * 32, generation=gen, n=1, last=last, obs_at="checkpoint",
                    rows=[["obj-01", 0, 1000, gy + lift_mm, 1000, 0, gy]])
                self.assertTrue(check_apply_predicate(order, read))


if __name__ == "__main__":
    unittest.main()
