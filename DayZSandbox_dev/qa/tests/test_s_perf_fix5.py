"""fix5: un solo juego de actores, fuga de eAIBase, pin de raices, N6 directo y wake ROAM."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import fake_ext_actor
import fake_ext_perf
import s_perf_run
from fake_peer import JobMgr

QA_DIR = Path(__file__).resolve().parents[1]
PROBE = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts"
PERF_C = PROBE / "5_Mission" / "DSBX_QA_X_Perf.c"
ACTOR_C = PROBE / "5_Mission" / "DSBX_QA_X_Actor.c"
W_ACTOR_C = PROBE / "4_World" / "DSBX_QA_W_Actor.c"
EXP_C = (
    QA_DIR
    / "probe"
    / "DayZSandbox_QA_Expansion"
    / "scripts"
    / "4_World"
    / "DSBX_QA_Exp_Backend.c"
)


def _src(path):
    return path.read_text(encoding="utf-8")


class Fix5ProbeStaticTests(unittest.TestCase):
    def test_step_apply_usa_bench_actor_create(self):
        src = _src(PERF_C)
        self.assertIn('actorExt.BenchActorCreate("a" + a.ToString(), character, ax, az)', src)
        self.assertNotRegex(src, r"SpawnRoot\(cls,\s*ax,\s*ay,\s*az,\s*FLAGS_AI,\s*4")
        self.assertNotIn('cls = "eAI_SurvivorM_Mirek"', src)

    def test_clear_scene_libera_actores_por_bench_release(self):
        src = _src(PERF_C)
        m = re.search(
            r"rec\.m_Kind == 4 && !preserved\.Get\(i\) && IsEntityAlive\(rec\.m_Ref\)\)\s*"
            r"\{\s*([A-Za-z_]+)\(rec\.m_Ref\);",
            src,
        )
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "DeleteActorEntity")

    def test_clear_scene_clasifica_por_hijos_directos(self):
        src = _src(PERF_C)
        start = src.index("protected void ClearScene")
        end = src.index("protected void ", start + 10)
        body = src[start:end]
        self.assertIn("skippedContainers", body)
        self.assertIn("preservedAncestors", body)
        self.assertIn("ForeignDirectN(rec.m_Ref)", body)
        self.assertRegex(body, r"if \(direct > 0\)[\s\S]*?skippedContainers")
        self.assertNotRegex(body, r"if \(ForeignDescendantsN\(rec\.m_Ref\) > 0\)[\s\S]{0,80}skippedContainers")

    def test_pin_objects_en_drive_y_snap(self):
        src = _src(PERF_C)
        self.assertIn("protected void PinObjects()", src)
        drive = re.search(
            r"protected void DriveScene\(float timeslice\)\s*\{[\s\S]{0,400}?PinObjects\(\);",
            src,
        )
        self.assertIsNotNone(drive)
        snap = re.search(
            r"InjectForeign\(\);\s*\}\s*PinObjects\(\);",
            src,
        )
        self.assertIsNotNone(snap)

    def test_pin_reaplica_posicion_contractual_de_raices(self):
        src = _src(PERF_C)
        start = src.index("protected void PinObjects()")
        end = src.index("protected ", start + 10)
        body = src[start:end]
        self.assertIn("rec.m_Kind == 1", body)
        self.assertIn("rec.m_BaseX", body)
        self.assertIn("rec.m_BaseZ", body)
        self.assertIn("SetPosition", body)

    def test_censo_separa_raices_de_carga_ajena(self):
        src = _src(PERF_C)
        start = src.index("protected void CountCensus")
        end = src.index("protected ", start + 10)
        body = src[start:end]
        self.assertIn("if (ent && ent.GetHierarchyParent())", body)
        self.assertIn("CensusSeen", body)
        self.assertNotIn("EnumerateInventory", body)
        self.assertIn("m_ForeignChest && IsEntityAlive(m_ForeignChest)", body)
        self.assertIn("m_N4ForeignRef && IsEntityAlive(m_N4ForeignRef)", body)
        self.assertRegex(body, r"dynamicN = dynamicN \+ 1")
        self.assertRegex(body, r"foreignN = foreignN \+ 1")
        self.assertIn("if (dynN > 0 || forN > 0)", src)

    def test_n4_crea_y_retira_el_estimulo_ajeno(self):
        src = _src(PERF_C)
        self.assertIn('snapFault == "foreign_present" || snapFault == "n4_foreign"', src)
        start = src.index("protected void EnsureN4Foreign()")
        body = src[start : src.index("protected void ClearN4Foreign()", start)]
        self.assertIn('CreateInInventory("Rag")', body)
        self.assertIn("protected void ClearN4Foreign()", src)
        self.assertIn("ClearN4Foreign();", src[src.index("protected void ClearScene("):])

    def test_raiz_no_muere_por_dano(self):
        src = _src(PERF_C)
        start = src.index("protected Object RegisterRoot(")
        body = src[start : src.index("protected Object SpawnRoot(", start)]
        self.assertIn("SetAllowDamage(false)", body)

    def test_inyeccion_coloca_rag_en_prenda_del_actor(self):
        src = _src(PERF_C)
        start = src.index("protected void InjectForeign()")
        end = src.index("protected void ", start + 10)
        body = src[start:end]
        self.assertRegex(body, r"m_Kind == 5 && grec\.m_Owner == actor\.m_Ref")
        self.assertRegex(body, r"garment\.GetInventory\(\)\.CreateInInventory\(\"Rag\"\)")

    def test_actor_crea_y_libera_por_backend(self):
        src = _src(ACTOR_C)
        self.assertIn("PlayerBase BenchActorCreate(string actorId", src)
        self.assertIn("bool BenchActorRelease(PlayerBase ent)", src)
        self.assertIn("backend.ReleaseActor", src)

    def test_roam_despierta_cada_tick(self):
        # Tras el premortem el wake corre en TODO modo de TickBehaviour (ROAM incluido), no solo en ROAM.
        src = _src(ACTOR_C)
        body = src.split("void TickBehaviour(", 1)[1].split("\n\tvoid ", 1)[0]
        self.assertRegex(body, r"if \(backend\)\s*\{\s*backend\.WakeActor\(ent\);")

    def test_backend_base_y_expansion_declaran_wake(self):
        base = _src(W_ACTOR_C)
        self.assertRegex(base, r"bool WakeActor\(PlayerBase actor\)\s*\{\s*return false;")
        exp = _src(EXP_C)
        self.assertRegex(exp, r"void DsbxWakeActor\(string why\)")
        self.assertIn('m_FSM.IsInState("Dormant")', exp)
        self.assertIn("m_FSM.StartDefault()", exp)
        self.assertRegex(exp, r"override bool WakeActor\(PlayerBase actor\)")


class Fix5RunnerTests(unittest.TestCase):
    def test_start_no_crea_ni_resetea_el_banco(self):
        verbs = []

        def fake_call(_ctx, verb, **_kw):
            verbs.append(verb)
            return SimpleNamespace(status="done", reason="", op_id=f"op{len(verbs)}",
                                   payload={"str": {"job": f"job{len(verbs)}"}})

        recorded = []

        class _Ctx:
            def record_scenario(self, row):
                recorded.append(row)

        driver = s_perf_run._ActorDriver(_Ctx(), "fixture", 2)
        with mock.patch.object(s_perf_run, "_actor_call", fake_call):
            driver.start()

        self.assertTrue(driver.setup_ok)
        self.assertEqual(verbs, ["act_observe", "act_behaviour_run", "act_emote_run"])
        self.assertNotIn("act_scene_apply", verbs)
        self.assertNotIn("act_reset", verbs)
        self.assertEqual(recorded[0]["scene_status"], "bench")
        self.assertEqual(recorded[0]["reset_op_id"], "")
        self.assertEqual(recorded[0]["scene_op_id"], "")

    def test_start_falla_si_observe_no_certifica(self):
        def fake_call(_ctx, verb, **_kw):
            status = "rejected" if verb == "act_observe" else "done"
            return SimpleNamespace(status=status, reason="busy", op_id="op",
                                   payload={"str": {"job": "job"}})

        class _Ctx:
            def record_scenario(self, row):
                pass

        driver = s_perf_run._ActorDriver(_Ctx(), "fixture", 2)
        with mock.patch.object(s_perf_run, "_actor_call", fake_call):
            driver.start()
        self.assertFalse(driver.setup_ok)
        self.assertIn("setup:rejected/busy", driver.failed)

    def test_finish_deja_vivos_los_actores_para_n6(self):
        verbs = []

        def fake_call(_ctx, verb, **_kw):
            verbs.append(verb)
            return SimpleNamespace(status="done", reason="", op_id="op", payload={"str": {"job": ""}})

        class _Ctx:
            def record_scenario(self, row):
                pass

        driver = s_perf_run._ActorDriver(_Ctx(), "inc2", 2)
        driver.setup_ok = True
        with mock.patch.object(s_perf_run, "_actor_call", fake_call):
            driver.finish()
        self.assertEqual(verbs, [])

    def test_snap_injecta_solo_la_primera_pagina(self):
        calls = []

        def fake_page(_ctx, step_id, page_n, inject=0, *, fault=None):
            calls.append((page_n, inject))
            return SimpleNamespace(
                status="done",
                reason="",
                op_id=f"p{page_n}",
                payload={"num": {"pages_n": 3.0}, "rows": []},
            )

        with mock.patch.object(s_perf_run, "_snap_page", fake_page):
            s_perf_run._snap_all(None, "fixture", inject=1)
        self.assertEqual(calls, [(0, 1), (1, 0), (2, 0)])


class _Peer:
    def __init__(self):
        self.frame = 1
        self._ms = 1000.0
        self.exts = []
        self.lease_valid = lambda: True

    def local_ms(self):
        return self._ms


def _peer_with_actors():
    peer = _Peer()
    jobs = JobMgr(peer)
    perf = fake_ext_perf.PerfFakeExt()
    perf.init(peer, jobs)
    actors = fake_ext_actor.ActorFakeExt()
    actors.init(peer, jobs)
    peer.exts = [perf, actors]
    return perf, actors, peer


class Fix5FakeTests(unittest.TestCase):
    def test_apply_registra_los_actores_del_banco(self):
        perf, actors, _peer = _peer_with_actors()
        perf.preflight_done = True
        st, reason, _pl = perf._op_step_apply(
            {"op_id": "op1", "verb": "perf_step_apply", "qa_fault": ""},
            {"step_id": "fixture"},
            {"objects_n": 20, "infected_n": 10, "animals_n": 3,
             "actors_n": 2, "wardrobe_per_actor_n": 5},
            "",
        )
        self.assertEqual((st, reason), ("done", ""))
        self.assertEqual(sorted(actors.actors), ["a0", "a1"])
        self.assertEqual(actors.actors["a0"]["real_class"], "eAI_SurvivorM_Mirek")
        self.assertEqual(actors.actors["a1"]["real_class"], "eAI_SurvivorF_Eva")

    def test_un_segundo_juego_choca_con_los_ids_del_banco(self):
        perf, actors, _peer = _peer_with_actors()
        perf.preflight_done = True
        perf._op_step_apply(
            {"op_id": "op1", "verb": "perf_step_apply", "qa_fault": ""},
            {"step_id": "fixture"},
            {"objects_n": 0, "infected_n": 0, "animals_n": 0,
             "actors_n": 2, "wardrobe_per_actor_n": 5},
            "",
        )
        rows = [
            {"actor_id": "a0", "character": "SurvivorM_Mirek", "wardrobe_spec": ""},
            {"actor_id": "a1", "character": "SurvivorF_Eva", "wardrobe_spec": ""},
        ]
        st, reason, _pl = actors._scene_apply(
            {"op_id": "scene2", "qa_fault": ""},
            {"str": {"cap_mode": "normal"}, "num": {"props_n": 0.0}, "rows": rows},
        )
        self.assertEqual((st, reason), ("rejected", "busy"))

    def test_bench_register_usa_las_posiciones_del_fixture(self):
        _perf, actors, _peer = _peer_with_actors()
        actors.bench_register(2)
        self.assertAlmostEqual(actors.actors["a0"]["x"], 7508.0)
        self.assertAlmostEqual(actors.actors["a0"]["z"], 7470.0)
        self.assertAlmostEqual(actors.actors["a1"]["x"], 7523.0)
        self.assertAlmostEqual(actors.actors["a1"]["z"], 7470.0)


class PremortemFixesTests(unittest.TestCase):
    """Premortem (Neon+Opus): lo que el fake no ve en DayZ real."""

    def test_wake_actor_runs_for_every_behaviour_mode_not_only_roam(self):
        src = ACTOR_C.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertIn("backend.WakeActor(ent);", src)
        self.assertNotIn('if (run.m_Mode == "ROAM")\n\t\t{\n\t\t\tbackend.WakeActor(ent);', src)

    def test_foreign_counters_skip_entities_set_for_deletion(self):
        src = PERF_C.read_text(encoding="utf-8").replace("\r\n", "\n")
        for fn in ("protected int ForeignDirectN", "protected int ForeignDescendantsN"):
            body = src.split(fn, 1)[1].split("protected ", 1)[0]
            self.assertIn("!child.IsSetForDeletion()", body, fn)


if __name__ == "__main__":
    unittest.main()
