"""Hallazgos de implementación S3: slot vanilla heredado y rechazo de act_behaviour_run."""

from pathlib import Path
import json
import os
import shutil
import tempfile
import unittest

import fake_ext_actor
import fake_peer
import s3_eval
import s3_run
import wire

QA_DIR = Path(__file__).resolve().parents[1]
X_ACTOR = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Actor.c"

_BEH_REASONS = (
    "bad_args:core",
    "bad_args:step",
    "bad_args:threat",
    "bad_args:nums",
    "bad_args:once_shape",
    "bad_args:loop_shape",
    "bad_args:hold_duration",
    "bad_args:wp_cols",
    "bad_args:job",
)


class _StubPeer:
    frame = 1

    def __init__(self):
        self.now = 1000.0

    def lease_valid(self):
        return True

    def local_ms(self):
        return self.now


def _pack(strs=None, nums=None, ncols=None, scols=None, rows=None):
    return wire.pack_payload(strs, nums, ncols, scols, rows)


def _scene_two_actors():
    return _pack(
        {"cap_mode": "normal"}, {"props_n": 2.0},
        ["x_m", "z_m"], ["actor_id", "character", "wardrobe_spec"],
        [{"actor_id": "actor_1", "character": "SurvivorM_Mirek", "wardrobe_spec": "",
          "x_m": 4520.0, "z_m": 10320.0},
         {"actor_id": "actor_2", "character": "SurvivorF_Eva", "wardrobe_spec": "",
          "x_m": 4524.0, "z_m": 10324.0}],
    )


def _ext_with_actors():
    peer = _StubPeer()
    jobs = fake_peer.JobMgr(peer)
    ext = fake_ext_actor.create_ext(peer, jobs)
    ext.init(peer, jobs)
    packed = _scene_two_actors()
    st, rs, _pl = ext.on_start_op(
        {"verb": "act_scene_apply", "op_id": "scene-1", "qa_fault": None},
        wire.unpack_payload(packed), packed)
    if st != "done":
        raise AssertionError((st, rs))
    return ext


class _Env:
    """Override de entorno con restauracion exacta (los defaults del fake se leen al crear ext)."""

    def __init__(self, **values):
        self.values = values
        self.old = {}

    def __enter__(self):
        for key, value in self.values.items():
            self.old[key] = os.environ.get(key)
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)
        return self

    def __exit__(self, *_exc):
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return False


def _mutated_copy(src, transform):
    tmp = Path(tempfile.mkdtemp()) / src.name
    tmp.write_text(transform(src.read_text(encoding="utf-8")), encoding="utf-8")
    return tmp


class TestS3ImplSafety(unittest.TestCase):
    def test_crate_cargo_is_read_ingame_after_create_and_before_reset(self):
        # Auditor VAL smapa4-s3: lectura GetCargo() de la caja tras CreateObjectEx y antes del reset (solo Print).
        src = X_ACTOR.read_text(encoding="utf-8")
        start = src.find("void PrintCrateCargo(")
        self.assertGreater(start, 0, "PrintCrateCargo missing")
        body = src[start:src.find("int SpawnProps(", start)]
        self.assertIn("GetInventory().GetCargo()", body)
        self.assertIn("GetItemCount()", body)
        self.assertIn("[DSBX_QA] crate_cargo tag=", body)
        spawn = src[src.find("int SpawnProps("):src.find("void DeleteObjectCounted(")]
        self.assertIn('PrintCrateCargo("after_create", obj)', spawn)
        self.assertLess(spawn.find("PrintCrateCargo"), spawn.find("m_Props.Insert(obj)"))
        reset = src.find('PrintCrateCargo("before_reset", prop)')
        self.assertGreater(reset, 0, "before_reset print missing")
        self.assertLess(reset, src.find("g_Game.ObjectDelete(prop)", reset))

    def test_item_fits_slot_walks_config_base_and_scalar_inventory_slot(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        start = src.find("bool ItemFitsSlot(")
        self.assertGreater(start, 0, "ItemFitsSlot missing")
        body = src[start:src.find("void BeginOp(", start)]
        self.assertIn("ConfigGetBaseName", body)
        self.assertIn("ConfigGetTextArray", body)
        self.assertIn("ConfigGetText(", body)
        self.assertIn("inventorySlot", body)
        self.assertNotIn(
            'ConfigGetTextArray("CfgVehicles " + itemClass + " inventorySlot"',
            body,
        )

    def test_dobehaviour_reject_reasons_are_distinct(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        start = src.find("void DoBehaviourRun(")
        self.assertGreater(start, 0)
        body = src[start:src.find("float NextRnd(", start)]
        for reason in _BEH_REASONS:
            self.assertIn('Reject(res, "' + reason + '")', body, reason)
        self.assertNotIn('Reject(res, "bad_args");', body)

    def test_fake_rejects_once_without_waypoints_as_once_shape(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "mode": "ONCE", "threat_case": "none"},
            {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0, "sample_step_ms": 500.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_behaviour_run", "op_id": "beh-old", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("rejected", "bad_args:once_shape"))

    def test_fake_accepts_partida_once_payload(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "mode": "ONCE", "threat_case": "none"},
            {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0, "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}],
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_behaviour_run", "op_id": "beh-live", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""), (st, rs))

    def test_dsbx_qa_fases_default_keeps_all_steps(self):
        old = os.environ.pop("DSBX_QA_FASES", None)
        try:
            self.assertIsNone(s3_run._fases_wanted())
        finally:
            if old is not None:
                os.environ["DSBX_QA_FASES"] = old

    def _get_fn_body(self, src, sig, next_sig):
        start = src.find(sig)
        self.assertGreater(start, 0, sig)
        end = src.find(next_sig, start)
        self.assertGreater(end, start, next_sig)
        return src[start:end]

    def _old_get_num(self, keys, key, default):
        value = default
        value = 0.0
        if key in keys:
            value = keys[key]
            return True, value
        return False, value

    def _new_get_num(self, keys, key, default):
        value = default
        if key in keys:
            value = keys[key]
            return True, value
        return False, value

    def test_get_num_absent_key_old_smashes_default_new_keeps_it(self):
        _, old_v = self._old_get_num({}, "radius_m", 15.0)
        self.assertEqual(old_v, 0.0)
        _, new_v = self._new_get_num({}, "radius_m", 15.0)
        self.assertEqual(new_v, 15.0)
        _, hit = self._new_get_num({"radius_m": 7.0}, "radius_m", 15.0)
        self.assertEqual(hit, 7.0)

    def test_c_get_num_does_not_zero_out_before_lookup(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = self._get_fn_body(src, "bool GetNum(", "int ColIndex(")
        head = body.split("while", 1)[0]
        self.assertNotIn("value = 0.0;", head)
        self.assertIn("value = args.nv.Get(i);", body)

    def test_c_get_str_does_not_blank_out_before_lookup(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = self._get_fn_body(src, "bool GetStr(", "bool GetNum(")
        head = body.split("while", 1)[0]
        self.assertNotIn('value = "";', head)
        self.assertIn("value = args.sv.Get(i);", body)

    def test_c_hold_clears_hands_before_create_in_hands(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = self._get_fn_body(src, "void DoEmoteRun(", "int ExpectedCmd(")
        hold_at = body.find("bool hold =")
        self.assertGreater(hold_at, 0)
        hold = body[hold_at:]
        self.assertIn("wait_hands", hold)
        self.assertIn("ClearHands(ent)", hold)
        self.assertNotIn("CreateInHands(DSBX_QA_ACT_HEAVY_CLASS)", hold)
        self.assertIn("interrupt_between_samples", hold[:hold.find("if (hold)")])
        drop = self._get_fn_body(src, "void DropHeavy(", "void DoEmoteRun(")
        self.assertIn("ClearHands(req.m_Actor)", drop)
        self.assertIn("void ClearHands(PlayerBase ent)", src)
        retire = self._get_fn_body(src, "void RetireActorReqs(", "void ClearHands(")
        self.assertIn("ClearHands(rec.m_Ent)", retire)
        clear = self._get_fn_body(src, "void ClearHands(PlayerBase ent)", "void DropHeavy(")
        self.assertIn("g_Game.ObjectDelete(held)", clear)
        self.assertIn("LocalDestroyEntityInHands()", clear)
        wait = self._get_fn_body(src, "void TickWaitHands(", "void TickWaitCombat(")
        self.assertIn("spawn_failed:hands_busy", wait)
        self.assertIn("spawn_failed:create_null", wait)
        self.assertIn("CreateInHands(DSBX_QA_ACT_HEAVY_CLASS)", wait)
        self.assertIn("DSBX_QA_ACT_HOLD_CLEAR_MS", src)

    def test_fake_create_in_hands_fails_when_occupied_old_c(self):
        ext = _ext_with_actors()
        self.assertIsNotNone(ext.create_in_hands("actor_1"))
        self.assertIsNone(ext.create_in_hands("actor_1"))
        ext.clear_hands("actor_1")
        self.assertIsNone(ext.create_in_hands("actor_1"), "borrado diferido: sigue ocupado")
        ext.on_tick(0.05)
        ext.on_tick(0.05)
        self.assertIsNotNone(ext.create_in_hands("actor_1"))

    def _emote_hold(self, ext, op_id, case):
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": case},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        return ext.on_start_op(
            {"verb": "act_emote_run", "op_id": op_id, "qa_fault": None},
            wire.unpack_payload(packed), packed)

    def test_fake_hold_spawn_failed_without_clear_then_ok_with_clear(self):
        ext = _ext_with_actors()
        ext.actors["actor_1"]["hands"] = "WoodenLog"
        self.assertIsNone(ext.create_in_hands("actor_1"), "C viejo: manos ocupadas -> spawn_failed")
        for case in ("never_starts", "cancel_before_start", "interrupt_between_samples"):
            ext2 = _ext_with_actors()
            ext2.actors["actor_1"]["hands"] = "WoodenLog"
            st, rs, _pl = self._emote_hold(ext2, "emo-" + case, case)
            self.assertEqual((st, rs), ("done", ""), case)
            self.assertEqual(ext2.hands_item("actor_1"), "WoodenLog")
            ext2.on_tick(0.05)
            ext2.on_tick(0.05)
            self.assertEqual(ext2.hands_item("actor_1"), "WoodenLog")

    def _old_c_hold_same_tick(self, ext, aid):
        """fd1ba79: ClearHands y CreateInHands en el mismo frame."""
        ext.clear_hands(aid)
        if ext.hands_item(aid) is not None:
            return "spawn_failed:hands_busy"
        if ext.create_in_hands(aid) is None:
            return "spawn_failed:create_null"
        return "ok"

    def test_old_c_same_tick_clear_fails_when_delete_deferred(self):
        ext = _ext_with_actors()
        ext.actors["actor_1"]["hands"] = "WoodenLog"
        self.assertEqual(self._old_c_hold_same_tick(ext, "actor_1"), "spawn_failed:hands_busy")
        ext.on_tick(0.05)
        ext.on_tick(0.05)
        self.assertIsNone(ext.hands_item("actor_1"))
        self.assertEqual(self._old_c_hold_same_tick(ext, "actor_1"), "ok")

    def test_fake_hold_waits_ticks_then_create_in_hands(self):
        ext = _ext_with_actors()
        ext.actors["actor_1"]["hands"] = "WoodenLog"
        st, rs, _pl = self._emote_hold(ext, "emo-wait", "never_starts")
        self.assertEqual((st, rs), ("done", ""))
        self.assertEqual(ext.hands_item("actor_1"), "WoodenLog")
        jid = "emo-wait"
        self.assertEqual(ext.jobs.get_state(jid), "running")
        ext.on_tick(0.05)
        self.assertEqual(ext.hands_item("actor_1"), "WoodenLog")
        ext.on_tick(0.05)
        self.assertEqual(ext.hands_item("actor_1"), "WoodenLog")
        self.assertEqual(ext.jobs.get_state(jid), "running")

    def test_dobehaviour_optional_nums_assign_only_on_hit(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = src[src.find("void DoBehaviourRun("):src.find("float NextRnd(")]
        self.assertIn("float radiusF = 15.0;", body)
        self.assertIn('if (GetNum(args, "radius_m", radiusTmp))', body)
        self.assertIn("radiusF = radiusTmp;", body)
        self.assertNotIn('GetNum(args, "radius_m", radiusF);', body)

    def test_startpoststopwatch_reject_reasons_are_distinct(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = self._get_fn_body(src, "void StartPostStopWatch(", "void EmoOnBound(")
        for reason in ("bad_args:no_req", "bad_args:no_cancel", "bad_args:job_attached"):
            self.assertIn('Reject(res, "' + reason + '")', body, reason)
        self.assertNotIn('Reject(res, "bad_args");', body)

    def test_fake_cancel_after_start_can_finish_before_stop(self):
        """e1ff079: finish_due solo en case==normal; nod nunca termina antes del stop."""
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "cancel_after_start"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "cas-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.state, "en_curso")
        self.assertGreater(req.cb, req.cb_max)
        ext.peer.now = req.start_tick + fake_ext_actor.EMOTE_PLAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.state, "terminado")
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.cancel_requested, 0)
        post = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "post_stop_watch"},
            {"post_watch_ms": 3000.0, "sample_step_ms": 250.0},
        )
        pst, prs, _ppl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "cas-post", "qa_fault": None},
            wire.unpack_payload(post), post)
        self.assertEqual((pst, prs), ("rejected", "bad_args:no_cancel"))

    def test_dsbx_qa_fases_parses_s2_s3(self):
        old = os.environ.get("DSBX_QA_FASES")
        os.environ["DSBX_QA_FASES"] = "S2,S3"
        try:
            self.assertEqual(s3_run._fases_wanted(), ["S2", "S3"])
        finally:
            if old is None:
                os.environ.pop("DSBX_QA_FASES", None)
            else:
                os.environ["DSBX_QA_FASES"] = old

class TestS3StepS5NoCrash(unittest.TestCase):
    """S5 con la sonda cerrando require_combat en ``agotado`` (partida 5822bb0, 28-nov): el runner no revienta."""

    def _run_s5(self, states):
        rows = [{"emote_state": s, "raw_p_canceled_b": 0.0} for s in states]
        recorded = []
        saved = {n: getattr(s3_run, n) for n in
                 ("_rest_reads", "_call", "_need", "_emote", "_wait_terminal", "_finish_job", "_rec")}

        class _Out:
            op_id = "op-1"

        s3_run._rest_reads = lambda ctx: None
        s3_run._call = lambda ctx, verb, *a, **k: _Out()
        s3_run._need = lambda out, what: out
        s3_run._emote = lambda ctx, key, case, nums=None, fault=None, actor="actor_1": _Out()
        s3_run._wait_terminal = lambda ctx, jid, timeout_s=90.0: None
        s3_run._finish_job = lambda ctx, out: (["p1"], rows, None)
        s3_run._rec = lambda ctx, tags, row: recorded.append((tags, row))
        try:
            fx = {"combat": {"faction_key": "k", "infected_class": "c", "dist_s5_m": 12.0}}
            return s3_run.step_s5(None, fx), recorded
        finally:
            for n, f in saved.items():
                setattr(s3_run, n, f)

    def test_agotado_closing_state_is_reported_not_a_crash(self):
        got, recorded = self._run_s5(["en_curso", "agotado"])
        self.assertEqual(got["emote_state"], "agotado")
        self.assertEqual(recorded[0][0], ("S3-07",))

    def test_terminado_and_rechazado_unchanged(self):
        self.assertEqual(self._run_s5(["en_curso", "terminado"])[0]["emote_state"], "terminado")
        self.assertEqual(self._run_s5(["rechazado"])[0]["emote_state"], "rechazado")
        self.assertEqual(self._run_s5(["en_curso", "terminado", "agotado"])[0]["emote_state"], "agotado")

    def test_no_closing_state_still_returns_last_row(self):
        self.assertEqual(self._run_s5(["en_curso", "en_curso"])[0]["emote_state"], "en_curso")


class TestS3Fix5PartidaB7da90b(unittest.TestCase):
    """Repro de la partida b7da90b (S3-01/03/04/05/07/08/11) y el arreglo minimo."""

    def test_attach_ex_fails_headgear_and_armband_like_engine(self):
        ext = _ext_with_actors()
        a = {"items": []}
        self.assertFalse(ext.attach_ex(a, "Headgear", "RadarCap_Black"))
        self.assertFalse(ext.attach_ex(a, "Armband", "Armband_Red"))
        self.assertEqual(a["items"], [])
        self.assertTrue(ext.attach_ex(a, "Body", "HikingJacket_Black"))
        self.assertEqual(a["items"], [("Body", "HikingJacket_Black")])

    def test_attach_world_recovers_headgear_after_attach_ex_fail(self):
        ext = _ext_with_actors()
        a = {"items": []}
        self.assertFalse(ext.attach_ex(a, "Headgear", "RadarCap_Black"))
        self.assertTrue(ext.attach_world(a, "Headgear", "RadarCap_Black"))
        self.assertEqual(a["items"], [("Headgear", "RadarCap_Black")])

    def test_scene_apply_headgear_is_observado_with_seed_via_fallback(self):
        peer = _StubPeer()
        jobs = fake_peer.JobMgr(peer)
        ext = fake_ext_actor.create_ext(peer, jobs)
        ext.init(peer, jobs)
        spec = (
            "Headgear:RadarCap_Black;Body:HikingJacket_Black;Legs:CargoPants_Black;"
            "Feet:AthleticShoes_Black;Back:AssaultBag_Black"
        )
        packed = _pack(
            {"cap_mode": "normal"}, {"props_n": 2.0, "seed_pre_gear_b": 1.0},
            ["x_m", "z_m"], ["actor_id", "character", "wardrobe_spec"],
            [{"actor_id": "actor_1", "character": "SurvivorM_Mirek", "wardrobe_spec": spec,
              "x_m": 4520.0, "z_m": 10320.0},
             {"actor_id": "actor_2", "character": "SurvivorF_Eva", "wardrobe_spec": spec,
              "x_m": 4524.0, "z_m": 10324.0}],
        )
        st, rs, pl = ext.on_start_op(
            {"verb": "act_scene_apply", "op_id": "scene-head", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        au = wire.unpack_payload(pl)
        self.assertEqual(au["str"].get("apply_state"), "observado")
        self.assertEqual(au["str"].get("failed_item"), "")
        self.assertEqual(au["num"].get("pre_gear_seeded_n"), 2.0)
        self.assertEqual(au["num"].get("created_props_n"), 2.0)
        slots1 = {slot for slot, _item in ext.actors["actor_1"]["items"]}
        self.assertIn("Headgear", slots1)

    def test_c_dressitem_falls_back_to_createobject_and_take(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = src[src.find("bool DressItem("):src.find("void DoReset(")]
        self.assertIn("CreateAttachmentEx", body)
        self.assertIn("CreateObjectEx", body)
        self.assertIn("LocalTakeEntityToTargetAttachmentEx", body)
        self.assertNotIn("LocalTakeEntityAsAttachmentEx", body)

    def test_propclass_and_fixture_use_woodencrate_not_chair(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = src[src.find("string PropClass("):src.find("vector PropPos(")]
        self.assertIn('"WoodenCrate"', body)
        self.assertNotIn("Land_Chair_1", body)
        fixture = (QA_DIR / "fixtures" / "s3_actors_preset.json").read_text(encoding="utf-8")
        self.assertIn("WoodenCrate", fixture)
        self.assertNotIn("Land_Chair_1", fixture)
        eval_src = (QA_DIR / "s3_eval.py").read_text(encoding="utf-8")
        self.assertIn('{"WoodenCrate", "Barrel_Green"}', eval_src)

    def test_c_loop_uses_own_idx_and_dist3_p0y(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("float Dist3P0Y(", src)
        body = src[src.find('if (run.m_Mode == "LOOP")'):src.find('if (run.m_Mode == "ROAM")')]
        self.assertIn("m_LoopIdx", body)
        self.assertIn("m_LoopReported", body)
        self.assertIn("Dist3P0Y", body)
        self.assertIn("forceRow = true", body)

    def test_c_roam_holds_dest_until_row_after_arrive(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        start = src.find('if (run.m_Mode == "ROAM")')
        self.assertGreater(start, 0)
        body = src[start:start + 1200]
        self.assertIn("m_DestReported", body)
        self.assertIn("Dist3P0Y", body)
        self.assertIn("SendRoamDest", body)
        send = src[src.find("void SendRoamDest("):src.find("bool AppendBehRow(")]
        self.assertIn("m_DestReported = false", send)

    def test_c_clap_ends_additive_after_1800(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("StickyAdditiveKey", src)
        fn = src[src.find("bool StickyAdditiveKey("):src.find("int EmoteIdByKey(")]
        self.assertIn('key == "clap"', fn)
        self.assertIn('key == "move"', fn)
        self.assertIn('key == "down"', fn)
        self.assertIn('key == "come"', fn)
        self.assertIn('key == "tauntthink"', fn)
        self.assertNotIn('key == "nod"', fn)
        self.assertNotIn('key == "shake"', fn)
        self.assertNotIn('key == "shrug"', fn)
        self.assertIn("EndStickyEmote", src)
        w = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c").read_text(encoding="utf-8")
        add = w[w.find("void DsbxEndAdditive("):w.find("override protected void CreateEmoteCallback(")]
        self.assertIn("DsbxEndAdditive", w)
        self.assertIn("EndCallbackCommand", add)
        # p13: END+FINISH no cierra move (never_finished); el FINISH sobra tras END.
        self.assertNotIn("CMD_ACTIONINT_FINISH", add)

    def test_fake_clap_finishes_after_sticky_delay(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "clap", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "clap-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.state, "en_curso")
        self.assertEqual(req.on_finish, 0)
        ext.peer.now = req.start_tick + 500.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 0)
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.state, "terminado")

    def test_runner_cancel_after_start_uses_clap(self):
        src = (QA_DIR / "s3_run.py").read_text(encoding="utf-8")
        self.assertIn('cancel_after_key = "clap"', src)

    def test_c_combat_engages_threat_and_reads_target(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        combat = src[src.find("void DoCombatStage("):src.find("int CountBuildings(")]
        self.assertIn("EngageThreat", combat)
        active = src[src.find("bool ActiveCombatNow("):src.find("void TickWaitHands(")]
        self.assertIn("CombatActive", active)
        exp = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c").read_text(encoding="utf-8")
        self.assertIn("AddTarget", exp)
        self.assertIn("eAI_GetTargetEntity", exp)
        self.assertIn("m_eAI_IsFightingFSM = true", exp)
        self.assertIn("m_eAI_IsFightingFSM", exp)
        self.assertIn("FightingNow", exp)
        self.assertIn("FightingNow", src[src.find("void BuildEmoRow("):src.find("void TickEmote(")])
        self.assertIn("ServerRequestEmoteCancel", src[src.find("void BeginCancel("):src.find("bool CleanupConditions(")])
        roam = src[src.find("bool due = run.m_DtsumMs"):src.find("if (finalRow)")]
        self.assertIn("m_LastEmitDtsum", roam)


class TestS3StepS6WaitsForTheFullRoam(unittest.TestCase):
    """S6 de la partida 3 (29-nov): el ROAM real dura 600 s y el runner esperaba 120 s."""

    def test_s6_waits_longer_than_the_roam_duration(self):
        waits = []
        saved = {n: getattr(s3_run, n) for n in
                 ("_need", "_reset", "_scene", "_observe", "_behaviour", "_wait_terminal", "_finish_job", "_rec", "_pt")}

        class _Out:
            def __init__(self, n):
                self.op_id = n

        durations = []
        s3_run._pt = lambda fx, key: (1.0, 2.0)
        s3_run._need = lambda out, what: out
        s3_run._reset = lambda ctx: None
        s3_run._scene = lambda ctx, fx, **k: None
        s3_run._observe = lambda ctx: None
        s3_run._behaviour = lambda ctx, actor, mode, nums=None, **k: (durations.append(nums["duration_ms"]) or _Out(actor))
        s3_run._wait_terminal = lambda ctx, jid, timeout_s=90.0: waits.append(timeout_s)
        s3_run._finish_job = lambda ctx, out: (["p"], [{"dist_center_m": 1.0, "out_of_radius_ticks_n": 0,
                                                       "path_len_m": 1.0, "dest_reached_n": 1}], None)
        s3_run._rec = lambda ctx, tags, row: None
        try:
            s3_run.step_s6(None, {})
        finally:
            for n, f in saved.items():
                setattr(s3_run, n, f)
        self.assertEqual(durations, [600000.0, 600000.0])
        self.assertEqual(len(waits), 2)
        for w in waits:
            self.assertGreater(w * 1000.0, 600000.0)


class TestS3Fix6PartidaDa90e8c(unittest.TestCase):
    def test_combat_cols_fighting_stays_zero_until_fsm_delay(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_2", "faction_key": "qa_hostile", "infected_class": "ZmbM_PatrolNormal_A"},
            {"dist_m": 2.5},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_combat_stage", "op_id": "c1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        early = ext.combat_cols("actor_2", 0.1, 1000.0)
        late = ext.combat_cols("actor_2", 0.9, 2000.0)
        self.assertEqual(early["fighting"], 0.0)
        self.assertEqual(late["fighting"], 1.0)

    def test_roam_skips_duplicate_dtsum_mid_job(self):
        last = 473478.0
        self.assertFalse(473478.0 > last)
        src = (QA_DIR / "fake_ext_actor.py").read_text(encoding="utf-8")
        self.assertIn("last_emit_vt", src)
        xsrc = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("m_LastEmitDtsum", xsrc)


class TestS3Fix7Partida4c7cb29(unittest.TestCase):
    def test_c_move_is_sticky_additive(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        fn = src[src.find("bool StickyAdditiveKey("):src.find("int EmoteIdByKey(")]
        self.assertIn('key == "clap"', fn)
        self.assertIn('key == "move"', fn)
        self.assertIn('key == "down"', fn)
        self.assertIn('key == "come"', fn)
        self.assertIn('key == "tauntthink"', fn)
        do = src[src.find("void DoEmoteRun("):src.find("bool NeedsStickyWait(")]
        self.assertIn("NeedsStickyWait", do)
        self.assertIn("ClearStickyLeftover", do)
        self.assertNotIn("ServerRequestEmoteCancel", do)

    def test_fake_move_finishes_after_sticky_delay(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.state, "en_curso")
        self.assertEqual(req.on_finish, 0)
        ext.peer.now = req.start_tick + 500.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 0)
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.state, "terminado")

    def test_fake_leftover_move_cleared_before_next_job(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-left", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.playing, 1)
        self.assertEqual(req.on_finish, 0)
        ext.jobs.end_job("move-left", "done", "")
        packed2 = _pack(
            {"actor_id": "actor_1", "emote_key": "clap", "test_case": "cancel_after_start"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "clap-cas", "qa_fault": None},
            wire.unpack_payload(packed2), packed2)
        self.assertEqual((st, rs), ("done", ""))
        self.assertEqual(req.on_finish, 1)
        new = ext.actor_reqs["actor_1"]
        self.assertIsNot(new, req)
        self.assertEqual(new.key, "clap")

    def test_c_engage_forces_fighting_fsm(self):
        exp = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c").read_text(encoding="utf-8")
        engage = exp[exp.find("override bool EngageThreat("):exp.find("override bool CombatActive(")]
        self.assertIn("AddTarget", engage)
        self.assertIn("m_eAI_IsFightingFSM = true", engage)

    def test_fake_require_combat_no_request_until_fsm(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_2", "faction_key": "qa_hostile", "infected_class": "ZmbM_PatrolNormal_A"},
            {"dist_m": 2.5},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_combat_stage", "op_id": "c7", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        emo = _pack(
            {"actor_id": "actor_2", "emote_key": "nod", "test_case": "require_combat"},
            {"combat_wait_ms": 5000.0, "start_timeout_ms": 5000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "rc-1", "qa_fault": None},
            wire.unpack_payload(emo), emo)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_2"]
        self.assertEqual(req.req_tick, 0.0)
        ext.peer.now = req.t_req + 400.0
        ext.on_tick(0.05)
        self.assertEqual(req.req_tick, 0.0)
        ext.peer.now = ext.combat_t0 + 900.0
        ext.on_tick(0.05)
        self.assertGreater(req.req_tick, 0.0)


class TestS3Fix10Partida6ca6300(unittest.TestCase):
    """fix10: no ServerRequestEmoteCancel al arrancar el job; secuencia shrug→clap→hold."""

    def _start(self, ext, key, case, op_id):
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": key, "test_case": case},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": op_id, "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        return ext.actor_reqs["actor_1"]

    def test_c_doemoterun_does_not_interrupt_before_startjob(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        do = src[src.find("void DoEmoteRun("):src.find("bool NeedsStickyWait(")]
        self.assertNotIn("ServerRequestEmoteCancel", do)
        self.assertNotIn("m_Callback.Cancel()", do)
        self.assertNotIn("em.m_Callback || em.m_bEmoteIsPlaying", do)
        self.assertIn("NeedsStickyWait", do)
        sticky = src[src.find("void ClearStickyLeftover("):src.find("void ProceedAfterClear(")]
        self.assertIn("EndStickyEmote", sticky)
        self.assertNotIn("ServerRequestEmoteCancel", sticky)

    def test_fake_shrug_clap_move_never_starts_cancel_after_start(self):
        ext = _ext_with_actors()
        shrug = self._start(ext, "shrug", "normal", "seq-shrug")
        ext.peer.now = shrug.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = shrug.start_tick + fake_ext_actor.EMOTE_PLAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(shrug.state, "terminado")
        self.assertEqual(shrug.playing, 0)
        ext.jobs.end_job("seq-shrug", "done", "")

        clap = self._start(ext, "clap", "normal", "seq-clap")
        self.assertEqual(clap.playing, 0)
        ext.peer.now = clap.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(clap.state, "en_curso")
        ext.peer.now = clap.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(clap.on_finish, 1)
        self.assertEqual(clap.state, "terminado")
        ext.jobs.end_job("seq-clap", "done", "")

        move = self._start(ext, "move", "normal", "seq-move")
        ext.peer.now = move.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = move.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(move.on_finish, 1)
        ext.jobs.end_job("seq-move", "done", "")

        never = self._start(ext, "nod", "never_starts", "seq-never")
        t0 = never.t_req
        for i in range(1, 8):
            ext.peer.now = t0 + i * 50.0
            ext.on_tick(0.05)
        self.assertEqual(never.playing, 0)
        self.assertEqual(never.can_play(), 0)
        self.assertIsNotNone(ext.hands_item("actor_1"))
        ext.peer.now = t0 + never.start_timeout + 1.0
        ext.on_tick(0.05)
        self.assertGreater(never.cancel_tick, 0.0)
        ext.peer.now = never.cancel_tick + fake_ext_actor.INV_BUSY_MS + 1.0
        ext.on_tick(0.05)
        ext.on_tick(0.05)
        self.assertGreater(never.cleanup_tick, 0.0)
        ext.jobs.end_job("seq-never", "done", "")

        cas = self._start(ext, "clap", "cancel_after_start", "seq-cas")
        self.assertEqual(cas.playing, 0)
        ext.peer.now = cas.t_req + fake_ext_actor.INV_BUSY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = cas.req_tick + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(cas.start_tick, 0.0)
        self.assertEqual(cas.state, "en_curso")


class TestS3Fix11Partida53bb478(unittest.TestCase):
    """fix11: wait_clear acotado, sticky_finish reintento, ClearFighting."""

    def test_c_wait_clear_has_hard_timeout(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("DSBX_QA_ACT_WAIT_CLEAR_MS = 2500.0", src)
        tick = src[src.find("void TickWaitClear("):src.find("int ExpectedCmd(")]
        self.assertIn("PrintWaitClearTimeout", tick)
        self.assertIn("ForceClearSticky", tick)
        self.assertNotIn("ServerRequestEmoteCancel", tick)
        self.assertIn("wait_clear timeout", src)
        force = src[src.find("void ForceClearSticky("):src.find("void PrintWaitClearTimeout(")]
        self.assertIn("EndCallbackCommand", force)
        self.assertIn("m_bEmoteIsPlaying = false", force)
        self.assertIn("m_Callback = null", force)

    def test_c_sticky_finish_retries(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("DSBX_QA_ACT_STICKY_RETRY_MS = 500.0", src)
        self.assertIn("DSBX_QA_ACT_STICKY_UNTIL_MS = 8000.0", src)
        act = src[src.find("void TickActive("):src.find("void TickCancelling(")]
        self.assertIn("PrintStickyFinish", act)
        self.assertIn("m_LastStickyFinishMs", act)
        self.assertIn("sticky_finish", src)

    def test_c_clear_fighting_after_combat_and_reset(self):
        wsrc = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c").read_text(encoding="utf-8")
        self.assertIn("void ClearFighting(", wsrc)
        exp = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c").read_text(encoding="utf-8")
        clr = exp[exp.find("override void ClearFighting("):]
        self.assertIn("m_eAI_IsFightingFSM = false", clr)
        xsrc = X_ACTOR.read_text(encoding="utf-8")
        do = xsrc[xsrc.find("void DoEmoteRun("):xsrc.find("bool NeedsStickyWait(")]
        self.assertIn("ClearFighting", do)
        rst = xsrc[xsrc.find("void DoReset("):xsrc.find("void StopActorJobs(")]
        self.assertIn("ClearFighting", rst)

    def test_fake_leftover_never_clears_still_emits_rows(self):
        ext = _ext_with_actors()
        ext.leftover_never_clears = True
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "clap", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "clap-stuck", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.playing, 1)
        self.assertEqual(req.on_finish, 0)
        ext.jobs.end_job("clap-stuck", "done", "")
        packed2 = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-after-stuck", "qa_fault": None},
            wire.unpack_payload(packed2), packed2)
        self.assertEqual((st, rs), ("done", ""))
        move = ext.actor_reqs["actor_1"]
        self.assertTrue(move.wait_clear)
        self.assertEqual(ext.jobs.jobs_by_id["move-after-stuck"]["rows_total"], 0)
        ext.peer.now = move.t_req + 2000.0
        ext.on_tick(0.05)
        self.assertTrue(move.wait_clear)
        self.assertEqual(ext.jobs.jobs_by_id["move-after-stuck"]["rows_total"], 0)
        ext.peer.now = move.t_req + fake_ext_actor.WAIT_CLEAR_MS + 1.0
        ext.on_tick(0.05)
        self.assertFalse(move.wait_clear)
        self.assertGreater(ext.jobs.jobs_by_id["move-after-stuck"]["rows_total"], 0)
        self.assertTrue(any("wait_clear timeout" in x for x in ext.wait_clear_logs))
        ext.peer.now = move.t_req + fake_ext_actor.WAIT_CLEAR_MS + fake_ext_actor.EMOTE_START_DELAY_MS + 50.0
        ext.on_tick(0.05)
        ext.peer.now = move.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertGreaterEqual(len(ext.sticky_logs), 1)
        self.assertTrue(any("sticky_finish" in x for x in ext.sticky_logs))


class TestS3Fix12PartidaE621238(unittest.TestCase):
    """fix12: sticky down/come/tauntthink, can_play_false, espera IsProcessing."""

    def test_c_sticky_includes_additive_loopers_not_finites(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        fn = src[src.find("bool StickyAdditiveKey("):src.find("int EmoteIdByKey(")]
        for k in ("clap", "move", "down", "come", "tauntthink"):
            self.assertIn('key == "%s"' % k, fn)
        for k in ("nod", "shake", "shrug"):
            self.assertNotIn('key == "%s"' % k, fn)
        self.assertIn("DSBX_QA_ACT_STICKY_RETRY_MS = 500.0", src)

    def test_c_can_play_false_diag_and_inv_wait(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn('Print("[DSBX_QA] can_play_false', src)
        self.assertIn("void PrintCanPlayFalse(", src)
        self.assertIn("InventoryBusy", src)
        self.assertIn("IsProcessing()", src)
        self.assertIn("void TickWaitInv(", src)
        self.assertIn("cmd_action=", src)
        self.assertIn("proc=", src)
        self.assertIn("DSBX_QA_ACT_INV_WAIT_MS", src)
        act = src[src.find("void TickActive("):src.find("void TickCancelling(")]
        self.assertIn("PrintCanPlayFalse", act)
        cancel = src[src.find("void TickCancelling("):src.find("void SettleAfterCleanup(")]
        self.assertIn("m_CleanupTick = now", cancel)

    def test_fake_down_come_tauntthink_get_finish_nod_does_not(self):
        ext = _ext_with_actors()
        for key in ("down", "come", "tauntthink"):
            packed = _pack(
                {"actor_id": "actor_1", "emote_key": key, "test_case": "normal"},
                {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
            )
            st, rs, _pl = ext.on_start_op(
                {"verb": "act_emote_run", "op_id": key + "-1", "qa_fault": None},
                wire.unpack_payload(packed), packed)
            self.assertEqual((st, rs), ("done", ""))
            req = ext.actor_reqs["actor_1"]
            ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.on_finish, 0)
            ext.peer.now = req.start_tick + 1801.0
            ext.on_tick(0.05)
            self.assertEqual(req.on_finish, 1)
            self.assertTrue(any(key in x for x in ext.sticky_logs))
            ext.jobs.end_job(key + "-1", "done", "")
            ext.sticky_logs = []
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "nod-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        nod = ext.actor_reqs["actor_1"]
        ext.peer.now = nod.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = nod.start_tick + fake_ext_actor.EMOTE_PLAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(nod.on_finish, 1)
        self.assertFalse(any("key=nod" in x for x in ext.sticky_logs))

    def test_fake_inv_busy_delays_cancel_after_start_and_diag(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "never_starts"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "post_watch_ms": 3000.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "ns-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        never = ext.actor_reqs["actor_1"]
        for i in range(1, 8):
            ext.peer.now = never.t_req + i * 50.0
            ext.on_tick(0.05)
        ext.peer.now = never.t_req + never.start_timeout + 1.0
        ext.on_tick(0.05)
        self.assertGreater(never.cancel_tick, 0.0)
        ext.peer.now = never.cancel_tick + fake_ext_actor.INV_BUSY_MS + 1.0
        ext.on_tick(0.05)
        ext.on_tick(0.05)
        self.assertGreater(never.cleanup_tick, 0.0)
        ext.jobs.end_job("ns-1", "done", "")
        ext.actors["actor_1"]["inv_busy_until"] = ext.peer.now + fake_ext_actor.INV_BUSY_MS
        packed2 = _pack(
            {"actor_id": "actor_1", "emote_key": "clap", "test_case": "cancel_after_start"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "cas-1", "qa_fault": None},
            wire.unpack_payload(packed2), packed2)
        self.assertEqual((st, rs), ("done", ""))
        cas = ext.actor_reqs["actor_1"]
        self.assertTrue(cas.wait_inv)
        ext.peer.now = cas.t_req + 50.0
        ext.on_tick(0.05)
        self.assertEqual(cas.start_tick, 0.0)
        ext.peer.now = cas.t_req + fake_ext_actor.INV_BUSY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = cas.req_tick + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(cas.start_tick, 0.0)
        self.assertTrue(any("can_play_false" in x for x in ext.canplay_logs))


class TestS3Fix14CmdModAndFinite(unittest.TestCase):
    """fix14: cmd_mod colgado y FINISH de gestos finitos sin OnFinish."""

    def test_c_force_clear_releases_command_modifier(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("void ReleaseCommandModifier(", src)
        self.assertIn("GetCommandModifier_Action()", src)
        self.assertIn("CMD_ACTIONINT_FINISH", src)
        force = src[src.find("void ForceClearSticky("):src.find("void PrintWaitClearTimeout(")]
        self.assertIn("ReleaseCommandModifier", force)
        clean = src[src.find("bool CleanupConditions("):src.find("void TickEmote(")]
        self.assertIn("CommandModifierAlive", clean)
        cancel = src[src.find("void TickCancelling("):src.find("void SettleAfterCleanup(")]
        self.assertIn("ReleaseCommandModifier", cancel)
        self.assertIn("PrintCleanupDiag", cancel)
        self.assertIn("cmd_mod", src[src.find("void PrintWaitClearTimeout("):src.find("void PrintStickyFinish(")])

    def test_c_finite_finish_after_4000_not_before(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        self.assertIn("DSBX_QA_ACT_FINITE_FINISH_MS = 4000.0", src)
        self.assertIn("finite_finish", src)
        act = src[src.find("void TickActive("):src.find("void TickCancelling(")]
        self.assertIn("PrintFiniteFinish", act)
        self.assertIn("DSBX_QA_ACT_FINITE_FINISH_MS", act)
        self.assertNotIn("key == \"shrug\"", src[src.find("bool StickyAdditiveKey("):src.find("int EmoteIdByKey(")])

    def test_fake_cmd_mod_blocks_cleanup_until_release(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "never_starts"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "post_watch_ms": 3000.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "ns-cmd", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        never = ext.actor_reqs["actor_1"]
        for i in range(1, 8):
            ext.peer.now = never.t_req + i * 50.0
            ext.on_tick(0.05)
        ext.actors["actor_1"]["cmd_mod"] = 1
        ext.leftover_cmd_mod_delete_fails = True
        ext.peer.now = never.t_req + never.start_timeout + 1.0
        ext.on_tick(0.05)
        self.assertGreater(never.cancel_tick, 0.0)
        ext.peer.now = never.cancel_tick + fake_ext_actor.INV_BUSY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(never.cleanup_tick, 0.0)
        ext.leftover_cmd_mod_delete_fails = False
        ext.peer.now = never.cancel_tick + 1001.0
        ext.on_tick(0.05)
        self.assertEqual(ext.cmd_mod("actor_1"), False)
        self.assertGreater(never.cleanup_tick, 0.0)

    def test_fake_finite_finish_at_4000_not_before(self):
        ext = _ext_with_actors()
        ext.finite_never_finishes = True
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "shrug", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "shrug-fin", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(req.start_tick, 0.0)
        ext.peer.now = req.start_tick + 3999.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 0)
        self.assertEqual(ext.finite_logs, [])
        ext.peer.now = req.start_tick + 4001.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertTrue(any("finite_finish" in x and "key=shrug" in x for x in ext.finite_logs))
        self.assertTrue(all("rel=" in x and float(x.split("rel=")[1].split()[0]) >= 4000.0
                            for x in ext.finite_logs))


class TestS3Fix16ClapCmdModAndHarness(unittest.TestCase):
    """fix16: clap ONETIME (FINISH no basta) + job_stop en job ya parado + cierre forzado del arnes."""

    def test_c_delete_command_modifier_and_interrupt(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        rel = src[src.find("void ReleaseCommandModifier("):src.find("bool NeedsStickyWait(")]
        self.assertIn("DeleteCommandModifier_Action", rel)
        self.assertIn("CMD_ACTIONINT_INTERRUPT", rel)
        force = src[src.find("void ForceClearSticky("):src.find("void PrintWaitClearTimeout(")]
        self.assertIn("InterruptCallbackCommand", force)
        self.assertIn("ReleaseCommandModifier", force)
        self.assertIn("cmd_mod_stuck", src)
        self.assertIn("job_stop_already_idle", src)
        w = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c").read_text(encoding="utf-8")
        add = w[w.find("void DsbxEndAdditive("):w.find("override protected void CreateEmoteCallback(")]
        self.assertIn("CMD_ACTIONINT_INTERRUPT", add)
        self.assertIn("ID_EMOTE_CLAP", add)

    def test_fake_clap_finish_does_not_clear_until_delete(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "clap", "test_case": "never_starts"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "post_watch_ms": 3000.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "clap-mod", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        never = ext.actor_reqs["actor_1"]
        for i in range(1, 8):
            ext.peer.now = never.t_req + i * 50.0
            ext.on_tick(0.05)
        ext.actors["actor_1"]["cmd_mod"] = 1
        ext.leftover_cmd_mod_never_clears = True
        ext.release_cmd_mod("actor_1", force=False)
        self.assertEqual(ext.cmd_mod("actor_1"), True)
        ext.peer.now = never.t_req + never.start_timeout + 1.0
        ext.on_tick(0.05)
        self.assertGreater(never.cancel_tick, 0.0)
        ext.peer.now = never.cancel_tick + 500.0
        ext.on_tick(0.05)
        self.assertEqual(never.cleanup_tick, 0.0)
        ext.leftover_cmd_mod_never_clears = False
        ext.release_cmd_mod("actor_1", force=True)
        ext.peer.now = never.cancel_tick + 1001.0
        ext.on_tick(0.05)
        self.assertEqual(ext.cmd_mod("actor_1"), False)
        self.assertGreater(never.cleanup_tick, 0.0)

    def test_fake_job_stop_on_already_idle_is_diagnosed(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "never_starts"},
            {"start_timeout_ms": 500.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "post_watch_ms": 100.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "idle-stop", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + 501.0
        ext.on_tick(0.05)
        self.assertGreater(req.cancel_tick, 0.0)
        ext.peer.now = req.cancel_tick + 1001.0 + req.post_watch
        ext.on_tick(0.05)
        self.assertTrue(req.cleanup_row_done)
        before = req.cancel_tick
        ext.on_job_end("idle-stop", "stopped", "")
        self.assertEqual(req.cancel_tick, before)
        self.assertTrue(any("job_stop_already_idle" in x for x in ext.job_stop_idle_logs))

    def test_ps1_forced_close_string(self):
        root = QA_DIR.parents[1]
        ps1 = (root / "_encargo" / "fix16" / "run_s3_partida_portatil.ps1").read_text(encoding="utf-8")
        self.assertIn("cierre_forzado_pid=", ps1)
        self.assertIn("motivo=sin_respuesta_wm_close", ps1)
        self.assertIn("espera_s=", ps1)
        self.assertIn("Stop-Process -Id", ps1)
        self.assertIn("DayZDiag_x64", ps1)
        self.assertIn("CloseMainWindow", ps1)


class TestS3WoodenCrateResetA3(unittest.TestCase):
    """Auditor VAL-dsbx-m1-s3-smapa-20261129 pto 2: WoodenCrate vacio y reset #10/A3."""

    def _apply_two_props(self):
        peer = _StubPeer()
        jobs = fake_peer.JobMgr(peer)
        ext = fake_ext_actor.create_ext(peer, jobs)
        ext.init(peer, jobs)
        packed = _pack({"cap_mode": "normal"}, {"props_n": 2.0})
        st, rs, pl = ext.on_start_op(
            {"verb": "act_scene_apply", "op_id": "scene-crate", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        au = wire.unpack_payload(pl)
        self.assertEqual(au["num"].get("created_props_n"), 2.0)
        return ext

    def test_fake_woodencrate_created_empty_reset_deletes_two_own_props(self):
        ext = self._apply_two_props()
        classes = [p["cls"] for p in ext.tracked_props]
        self.assertEqual(classes, ["WoodenCrate", "Barrel_Green"])
        crate = ext.tracked_props[0]
        self.assertEqual(crate["cargo"], [])
        foreign = ext.put_foreign("SewingKit", inside_crate=False)
        packed = _pack()
        st, rs, pl = ext.on_start_op(
            {"verb": "act_reset", "op_id": "rst-1", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        au = wire.unpack_payload(pl)
        self.assertEqual(au["num"].get("deleted_props_n"), 2.0)
        self.assertEqual(ext.tracked_props, [])
        self.assertEqual(ext.props_n, 0)
        self.assertTrue(foreign["alive"])
        self.assertEqual(len(ext.foreign_objects), 1)
        self.assertEqual(ext.foreign_objects[0]["cls"], "SewingKit")

    def test_fake_foreign_inside_crate_not_counted_in_deleted_props(self):
        ext = self._apply_two_props()
        foreign = ext.put_foreign("StoneKnife", inside_crate=True)
        self.assertEqual(ext.tracked_props[0]["cargo"][0]["cls"], "StoneKnife")
        packed = _pack()
        st, rs, pl = ext.on_start_op(
            {"verb": "act_reset", "op_id": "rst-cargo", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        au = wire.unpack_payload(pl)
        self.assertEqual(au["num"].get("deleted_props_n"), 2.0)
        self.assertTrue(foreign["alive"], "el fake no borra cargo ajeno (no esta en m_Props)")
        self.assertEqual(foreign["cls"], "StoneKnife")
        self.assertIn(foreign, ext.foreign_objects)

    def test_c_spawnprops_creates_crate_without_cargo(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        spawn = src[src.find("int SpawnProps("):src.find("void DeleteObjectCounted(")]
        self.assertIn("CreateObjectEx(PropClass(i)", spawn)
        self.assertNotIn("CreateInInventory", spawn)
        self.assertNotIn("CreateEntityInCargo", spawn)
        self.assertNotIn("GetInventory", spawn)
        prop = src[src.find("string PropClass("):src.find("vector PropPos(")]
        self.assertIn('"WoodenCrate"', prop)

    def test_c_doreset_objectdelete_tracked_props_without_cargo_walk(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        body = src[src.find("void DoReset("):src.find("void StopActorJobs(")]
        self.assertIn("g_Game.ObjectDelete(prop)", body)
        self.assertIn("m_Props.Get(p)", body)
        self.assertIn("deleted_props_n", body)
        self.assertNotIn("GetInventory", body)
        self.assertNotIn("GetCargo", body)
        self.assertNotIn("HasForeignDescendant", body)
        self.assertNotIn("retain_on_reset", body)

    def test_s3_10_class_mutant_woodencrate_still_dies(self):
        fx_dir = QA_DIR / "fixtures"
        actors = json.loads((fx_dir / "s3_actors_preset.json").read_text(encoding="utf-8"))
        marks = json.loads((fx_dir / "s3_marks.json").read_text(encoding="utf-8"))
        emotes = json.loads((fx_dir / "s3_emotes.json").read_text(encoding="utf-8"))
        combat = json.loads((fx_dir / "s3_combat_qa.json").read_text(encoding="utf-8"))
        healthy = s3_eval._eval_s3_10(
            {"actors": actors, "marks": marks, "emotes": emotes, "combat": combat},
            fx_dir)
        self.assertEqual(healthy["status"], "pass", healthy)
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "fx"
            shutil.copytree(fx_dir, dst)
            mutated = json.loads((dst / "s3_actors_preset.json").read_text(encoding="utf-8"))
            mutated["props"][0]["class"] = "SeaChest"
            (dst / "s3_actors_preset.json").write_text(
                json.dumps(mutated, indent=2) + "\n", encoding="utf-8")
            chk = s3_eval._eval_s3_10(
                {"actors": mutated, "marks": marks, "emotes": emotes, "combat": combat},
                dst)
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("props_classes", chk["detail"])


class TestS3Fix17P12InterruptPoisonQuiet(unittest.TestCase):
    """p12: INTERRUPT en move, combate que juega nod, quietud 2999 ms, roam residual."""

    def test_c_end_additive_interrupts_only_clap(self):
        w = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c").read_text(
            encoding="utf-8")
        add = w[w.find("void DsbxEndAdditive("):w.find("override protected void CreateEmoteCallback(")]
        self.assertIn("ID_EMOTE_CLAP", add)
        self.assertIn("CMD_ACTIONINT_INTERRUPT", add)
        self.assertIn("EndCallbackCommand", add)
        self.assertNotIn("CMD_ACTIONINT_FINISH", add)
        self.assertIn("if (!m_Callback)", add)
        interrupt_idx = add.find("CMD_ACTIONINT_INTERRUPT")
        clap_idx = add.find("ID_EMOTE_CLAP")
        self.assertLess(clap_idx, interrupt_idx)
        self.assertIn("if (m_CurrentGestureID == EmoteConstants.ID_EMOTE_CLAP)", add)

    def test_c_wait_combat_does_not_play_emote(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        fn = src[src.find("void TickWaitCombat("):src.find("void TickRequest(")]
        self.assertIn("IssueRequest(req, now, false)", fn)
        self.assertIn("BeginCancel(req, now, \"rechazado\", \"reject\")", fn)
        self.assertNotIn("IssueRequest(req, now, true)", fn)
        self.assertNotIn("IssueRequest(req, now, req.m_Fault != \"combat_emote_as_done\")", fn)

    def test_c_settled_emits_before_endjob_and_halts(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        fn = src[src.find("void TickEmote("):src.find("void TickWaitHands(")]
        settled = fn[fn.find('if (req.m_Phase == "settled")'):]
        self.assertIn("EmitEmoRow(req, \"periodic\", now)", settled)
        self.assertLess(settled.find('EmitEmoRow(req, "periodic", now)'), settled.find("m_Jobs.EndJob"))
        self.assertIn("StopActorMotion", settled)
        onend = src[src.find("override void OnJobEnd("):src.find("override void OnShutdown(")]
        self.assertIn("StopActorMotion(req.m_Actor)", onend)

    def test_fake_interrupt_nonclap_move_cancels_like_p12(self):
        ext = _ext_with_actors()
        ext.additive_interrupt_nonclap = True
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-p12", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.raw_p, 1)
        self.assertEqual(req.cause, "cb_canceled")
        self.assertIn("actor_1", ext.graph_poisoned)

    def test_fake_default_move_still_finishes_normal(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-ok", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.raw_p, 0)
        self.assertEqual(req.state, "terminado")
        self.assertNotIn("actor_1", ext.graph_poisoned)

    def test_fake_never_starts_quiet_window_covers_3000(self):
        ext = _ext_with_actors()
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "nod", "test_case": "never_starts"},
            {"start_timeout_ms": 500.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "post_watch_ms": 3000.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "ns-quiet", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + 501.0
        ext.on_tick(0.05)
        self.assertGreater(req.cancel_tick, 0.0)
        for ms in range(0, 4500, 250):
            ext.peer.now = req.cancel_tick + 50.0 + ms
            ext.on_tick(0.05)
        self.assertGreater(req.cleanup_tick, 0.0)
        job = ext.jobs.jobs_by_id["ns-quiet"]
        ncol = job["ncol"]
        n = len(ncol)
        ti = ncol.index("tick_ms")
        last_tick = job["ncell"][(job["rows_total"] - 1) * n + ti]
        self.assertGreaterEqual(last_tick - req.cleanup_tick, 3000.0)

class TestS3Fix18MoveEndOnly(unittest.TestCase):
    """p13 S3-04 move: END+FINISH no cierra; la via vanilla es END solo."""

    def _move(self, ext, op_id="move-fix18"):
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": op_id, "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        return req

    def test_fake_p13_end_finish_stuck_until_finish_timeout(self):
        ext = _ext_with_actors()
        ext.p13_move_end_finish_stuck = True
        req = self._move(ext)
        self.assertEqual(req.state, "en_curso")
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 0, "p13: END+FINISH no debe cerrar move")
        ext.peer.now = req.start_tick + 15001.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.raw_p, 1)
        self.assertEqual(req.cause, "cb_canceled")
        self.assertEqual(req.state, "cancelado")

    def test_fake_end_only_move_finishes_cb_normal(self):
        ext = _ext_with_actors()
        ext.p13_move_end_finish_stuck = False
        req = self._move(ext, "move-end-only")
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.raw_p, 0)
        self.assertEqual(req.cause, "cb_normal")
        self.assertEqual(req.state, "terminado")

    def test_c_default_fake_flag_matches_probe_fix(self):
        w = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c").read_text(
            encoding="utf-8")
        add = w[w.find("void DsbxEndAdditive("):w.find("override protected void CreateEmoteCallback(")]
        self.assertNotIn("CMD_ACTIONINT_FINISH", add)
        ext = _ext_with_actors()
        self.assertFalse(ext.p13_move_end_finish_stuck)

class TestS3Fix18S4Isolation(unittest.TestCase):
    """p13: el positivo sucio no debe envenenar los negativos de S4."""

    def _run(self, clean):
        calls = []
        saved = {n: getattr(s3_run, n) for n in
                 ("step_s4_positive", "step_s4_negatives", "_reset", "_scene", "_need")}
        class _Out:
            op_id = "op"
        s3_run._need = lambda out, what: out
        s3_run._reset = lambda ctx: (calls.append("reset") or _Out())
        s3_run._scene = lambda ctx, fx, **kw: (calls.append("scene") or _Out())
        s3_run.step_s4_positive = lambda ctx, fx: (None, {"clean": clean})
        s3_run.step_s4_negatives = lambda ctx, fx, tags, faults: calls.append("neg")
        try:
            s3_run._step_s4(None, {})
        finally:
            for n, f in saved.items():
                setattr(s3_run, n, f)
        return calls

    def test_dirty_positive_resets_and_reapplies_scene_before_negatives(self):
        calls = self._run(False)
        self.assertEqual(calls, ["reset", "scene", "neg"])

    def test_clean_positive_does_not_reset(self):
        calls = self._run(True)
        self.assertEqual(calls, ["neg"])

class TestS3Fix18MiniProbePhases(unittest.TestCase):
    """T5: S0,S1,S4,S5 es el minimo que deja S3-04/07/08/09 evaluables."""

    def test_s0_s1_s4_s5_runs_in_order(self):
        calls = []
        saved = {n: getattr(s3_run, n) for n in
                 ("step_s0", "step_s1", "step_s2_positive", "step_s2_negatives", "step_s3",
                  "step_s4_positive", "step_s4_negatives", "_step_s4", "step_s5", "step_s6",
                  "step_s7", "step_s8", "step_s9")}
        old = os.environ.get("DSBX_QA_FASES")
        os.environ["DSBX_QA_FASES"] = "S0,S1,S4,S5"
        s3_run.step_s0 = lambda ctx: calls.append("S0")
        s3_run.step_s1 = lambda ctx, fx: calls.append("S1")
        s3_run.step_s2_positive = lambda ctx, fx: calls.append("S2p")
        s3_run.step_s2_negatives = lambda ctx, fx: calls.append("S2n")
        s3_run.step_s3 = lambda ctx, fx: calls.append("S3")
        s3_run._step_s4 = lambda ctx, fx: calls.append("S4")
        s3_run.step_s5 = lambda ctx, fx: calls.append("S5")
        s3_run.step_s6 = lambda ctx, fx: calls.append("S6")
        s3_run.step_s7 = lambda ctx, fx: calls.append("S7")
        s3_run.step_s8 = lambda ctx, fx: calls.append("S8")
        s3_run.step_s9 = lambda ctx: calls.append("S9")
        try:
            s3_run._run_main(None, {})
        finally:
            for n, f in saved.items():
                setattr(s3_run, n, f)
            if old is None:
                os.environ.pop("DSBX_QA_FASES", None)
            else:
                os.environ["DSBX_QA_FASES"] = old
        self.assertEqual(calls, ["S0", "S1", "S4", "S5"])


class TestS3Fix19DormantWakeup(unittest.TestCase):
    """fix19: la FSM dormida no consume exp_pending_id; DsbxWakeActor (leido de la sonda) la despierta."""

    EXP = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
           / "DSBX_QA_Exp_Backend.c")

    def _start(self, ext, key, case, op_id):
        nums = {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0}
        packed = _pack({"actor_id": "actor_1", "emote_key": key, "test_case": case}, nums)
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": op_id, "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        return ext.actor_reqs["actor_1"]

    def _row(self, req):
        nums, svals = req.row("event", req.ext.peer.now)
        row = dict(zip(fake_ext_actor.E_NCOLS, nums))
        row.update(zip(fake_ext_actor.E_SCOLS, svals))
        return row

    def _no_setemote_wake(self):
        return _mutated_copy(
            self.EXP,
            lambda s: "\n".join(line for line in s.splitlines()
                                if 'DsbxWakeActor("setemote")' not in line) + "\n")

    def _no_wake_calls(self):
        return _mutated_copy(
            self.EXP,
            lambda s: "\n".join(line for line in s.splitlines()
                                if "ai.DsbxWakeActor(" not in line) + "\n")

    def test_real_probe_declares_wakeup_in_create_and_setemote(self):
        ext = _ext_with_actors()
        self.assertTrue(ext.wakeup_ok, ext.wakeup)
        self.assertTrue(ext.wakeup["definition"], ext.wakeup)
        self.assertTrue(ext.wakeup["setemote"], ext.wakeup)
        self.assertTrue(ext.wakeup["create"], ext.wakeup)

    def test_strip_only_setemote_wakeup_is_detected_as_missing(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(self._no_setemote_wake())):
            ext = _ext_with_actors()
            self.assertFalse(ext.wakeup_ok, ext.wakeup)
            self.assertTrue(ext.wakeup["definition"], ext.wakeup)
            self.assertTrue(ext.wakeup["create"], ext.wakeup)
            self.assertFalse(ext.wakeup["setemote"], ext.wakeup)
            self.assertEqual(ext.wakeup["reason"], "missing_wakeup")

    def test_missing_exp_backend_fails_closed_as_dormant_source(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(Path(tempfile.mkdtemp()) / "absent.c")):
            ext = _ext_with_actors()
            self.assertFalse(ext.wakeup_ok, ext.wakeup)
            self.assertEqual(ext.wakeup["reason"], "unreadable")

    def test_without_wakeup_cancel_after_start_retires_at_start_timeout_no_playing_row(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(self._no_wake_calls())):
            ext = _ext_with_actors()
            ext.peer.now = 1600.0  # actor born 1000: > DORMANT_SLEEP_MS
            req = self._start(ext, "clap", "cancel_after_start", "cas-dormant")
            ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.start_tick, 0.0)
            self.assertEqual(req.cb, 0)
            self.assertEqual(req.playing, 0)
            self.assertFalse(s3_run._playing(self._row(req)))
            self.assertFalse(s3_eval._started_b(self._row(req)))
            ext.peer.now = req.req_tick + req.start_timeout + 1.0
            ext.on_tick(0.05)
            self.assertGreater(req.cancel_tick, 0.0)
            self.assertEqual(req.state, "agotado")
            self.assertGreater(req.cleanup_tick, 0.0)
            ext.peer.now = req.cancel_tick + req.post_watch + 1.0
            ext.on_tick(0.05)
            self.assertEqual(ext.jobs.get_state(req.job), "done")
            self.assertEqual(ext.job_stop_idle_logs, [])
            self.assertTrue(ext.dormant_logs)

    def test_without_wakeup_normal_nod_never_starts(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(self._no_wake_calls())):
            ext = _ext_with_actors()
            ext.peer.now = 1600.0
            req = self._start(ext, "nod", "normal", "nod-dormant")
            ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.cb, 0)
            self.assertFalse(s3_eval._started_b(self._row(req)))
            ext.peer.now = req.req_tick + req.start_timeout + 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.state, "agotado")
            self.assertNotEqual(req.state, "terminado")

    def test_with_wakeup_cancel_after_start_binds_and_job_stop_cancels(self):
        ext = _ext_with_actors()
        ext.peer.now = 1600.0
        req = self._start(ext, "clap", "cancel_after_start", "cas-wake")
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(req.start_tick, 0.0)
        self.assertGreater(req.cb, 0)
        self.assertEqual(req.playing, 1)
        self.assertTrue(s3_run._playing(self._row(req)))
        self.assertTrue(s3_eval._started_b(self._row(req)))
        ext.on_job_end(req.job, "stopped", "")  # job_stop del runner
        self.assertEqual(req.cancel_requested, 1)
        ext.peer.now = req.cancel_tick + fake_ext_actor.EMOTE_DRAIN_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.cause, "cb_canceled")
        self.assertEqual(req.raw_p, 1)
        self.assertEqual(req.state, "cancelado")

    def test_waypoints_keep_actor_awake_even_without_wakeup(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(self._no_wake_calls())):
            ext = _ext_with_actors()
            packed = _pack(
                {"actor_id": "actor_1", "mode": "ONCE", "threat_case": "none"},
                {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0, "sample_step_ms": 500.0},
                ["wp_x_m", "wp_y_m", "wp_z_m"], [],
                [{"wp_x_m": 4530.0, "wp_y_m": 0.0, "wp_z_m": 10330.0}],
            )
            st, rs, _pl = ext.on_start_op(
                {"verb": "act_behaviour_run", "op_id": "beh-wp", "qa_fault": None},
                wire.unpack_payload(packed), packed)
            self.assertEqual((st, rs), ("done", ""))
            ext.peer.now = 2000.0
            self.assertFalse(ext.is_dormant("actor_1", ext.peer.now))


class TestS3Fix19EndFailClosed(unittest.TestCase):
    """P1 de Sol: sin EndCallbackCommand/END real el fake no puede aprobar con cb_normal."""

    W = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "4_World" / "DSBX_QA_W_Actor.c"

    def _move(self, ext):
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": "move", "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "move-broken", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(req.cb, 0)
        return req

    def _start_sticky(self, ext, key, op_id):
        packed = _pack(
            {"actor_id": "actor_1", "emote_key": key, "test_case": "normal"},
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
        )
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": op_id, "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        req = ext.actor_reqs["actor_1"]
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(req.cb, 0)
        return req

    def _assert_stuck(self, ext, req):
        """En el sticky_due no hay cierre normal; cae en cb_canceled al finish_timeout."""
        ext.peer.now = req.start_tick + 1801.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 0)
        self.assertNotEqual(req.cause, "cb_normal")
        self.assertEqual(req.state, "en_curso")
        ext.peer.now = req.start_tick + req.finish_timeout + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.cause, "cb_canceled")
        self.assertEqual(req.raw_p, 1)
        self.assertEqual(req.state, "cancelado")

    def test_a_current_code_closes_end_with_cb_normal(self):
        with _Env(DSBX_QA_W_ACTOR=None):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "end")
            self.assertFalse(ext.end_additive_invalid)
            self.assertFalse(ext.p13_move_end_finish_stuck)
            req = self._move(ext)
            ext.peer.now = req.start_tick + 1801.0
            ext.on_tick(0.05)
            self.assertEqual(req.on_finish, 1)
            self.assertEqual(req.cause, "cb_normal")
            self.assertEqual(req.state, "terminado")

    def test_c_commented_end_call_is_invalid(self):
        variants = {
            "line": lambda s: s.replace("EndCallbackCommand();",
                                        "// EndCallbackCommand();", 1),
            "block": lambda s: s.replace("EndCallbackCommand();",
                                         "/* EndCallbackCommand(); */", 1),
        }
        for name, transform in variants.items():
            with self.subTest(comment=name):
                mut = _mutated_copy(self.W, transform)
                with _Env(DSBX_QA_W_ACTOR=str(mut)):
                    ext = _ext_with_actors()
                    self.assertEqual(ext.end_additive_mode, "invalid")
                    self.assertTrue(ext.end_additive_invalid)
                    self._assert_stuck(ext, self._move(ext))

    def test_d_end_call_only_inside_string_literal_is_invalid(self):
        mut = _mutated_copy(
            self.W, lambda s: s.replace("EndCallbackCommand();",
                                        'Print("EndCallbackCommand()");', 1))
        with _Env(DSBX_QA_W_ACTOR=str(mut)):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "invalid")
            self.assertTrue(ext.end_additive_invalid)
            self._assert_stuck(ext, self._move(ext))

    def test_e_finish_without_end_is_invalid_for_every_nonclap_sticky(self):
        mut = _mutated_copy(
            self.W, lambda s: s.replace("EndCallbackCommand();",
                                        "CMD_ACTIONINT_FINISH;", 1))
        with _Env(DSBX_QA_W_ACTOR=str(mut)):
            for key in ("move", "down", "come", "tauntthink"):
                with self.subTest(key=key):
                    ext = _ext_with_actors()
                    self.assertEqual(ext.end_additive_mode, "invalid")
                    self.assertTrue(ext.end_additive_invalid)
                    req = self._start_sticky(ext, key, "e-%s" % key)
                    self._assert_stuck(ext, req)

    def test_f_end_plus_finish_is_finish_and_move_stays_stuck(self):
        mut = _mutated_copy(
            self.W, lambda s: s.replace(
                "EndCallbackCommand();",
                "EndCallbackCommand();\n\t\t"
                "m_Callback.InternalCommand(DayZPlayerConstants.CMD_ACTIONINT_FINISH);", 1))
        with _Env(DSBX_QA_W_ACTOR=str(mut)):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "finish")
            self.assertFalse(ext.end_additive_invalid)
            self.assertTrue(ext.p13_move_end_finish_stuck)
            req = self._move(ext)
            self._assert_stuck(ext, req)

    def test_missing_end_call_never_reports_cb_normal(self):
        mut = _mutated_copy(self.W, lambda s: s.replace("EndCallbackCommand();", "", 1))
        with _Env(DSBX_QA_W_ACTOR=str(mut)):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "invalid")
            self.assertTrue(ext.end_additive_invalid)
            self.assertTrue(ext.p13_move_end_finish_stuck)
            req = self._move(ext)
            ext.peer.now = req.start_tick + 1801.0
            ext.on_tick(0.05)
            self.assertEqual(req.on_finish, 0)
            self.assertNotEqual(req.cause, "cb_normal")
            self.assertEqual(req.state, "en_curso")
            ext.peer.now = req.start_tick + req.finish_timeout + 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.cause, "cb_canceled")
            self.assertEqual(req.raw_p, 1)
            self.assertEqual(req.state, "cancelado")

    def test_unreadable_end_probe_fails_closed(self):
        with _Env(DSBX_QA_W_ACTOR=str(Path(tempfile.mkdtemp()) / "absent.c")):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "invalid")
            self.assertTrue(ext.p13_move_end_finish_stuck)

    def test_undecodable_end_probe_fails_closed(self):
        bad = Path(tempfile.mkdtemp()) / "bad.c"
        bad.write_bytes(b"\xff\xfe\x80 void DsbxEndAdditive() { EndCallbackCommand(); }")
        with _Env(DSBX_QA_W_ACTOR=str(bad)):
            ext = _ext_with_actors()
            self.assertEqual(ext.end_additive_mode, "invalid")
            self.assertTrue(ext.p13_move_end_finish_stuck)

    def test_broken_end_cannot_be_hidden_by_a_clean_flag(self):
        mut = _mutated_copy(self.W, lambda s: s.replace("EndCallbackCommand();", "", 1))
        with _Env(DSBX_QA_W_ACTOR=str(mut)):
            ext = _ext_with_actors()
            req = self._move(ext)
            ext.peer.now = req.start_tick + 1801.0
            ext.on_tick(0.05)
            last = {"emote_state": req.state, "raw_p_canceled_b": req.raw_p}
            clean = not (
                last["emote_state"] != "terminado" or last["raw_p_canceled_b"] != 0)
            self.assertFalse(clean, last)
            # Aunque el positivo se declarase clean=True, el oraculo juzga la fila cruda: no hay
            # cierre normal (cb_normal/terminado/raw_p=0), asi que no puede quedar verde.
            nums, svals = req.row("event", ext.peer.now)
            row = dict(zip(fake_ext_actor.E_NCOLS, nums))
            row.update(zip(fake_ext_actor.E_SCOLS, svals))
            self.assertFalse(s3_eval._started_b(row) and row["on_finish_called_b"] == 1.0
                             and row["raw_p_canceled_b"] == 0.0, row)
            self.assertNotEqual(row["emote_state"], "terminado", row)


class TestS3Fix20DormantTickWake(unittest.TestCase):
    """fix20: create/setemote NO bastan; sin wake por tick la FSM vuelve a Dormant y congela el gesto."""

    EXP = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
           / "DSBX_QA_Exp_Backend.c")

    def _no_tick_wake(self):
        return _mutated_copy(
            self.EXP,
            lambda s: "\n".join(line for line in s.splitlines()
                                if 'DsbxWakeActor("tick")' not in line) + "\n")

    def _start_nod(self, ext):
        nums = {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0}
        packed = _pack({"actor_id": "actor_1", "emote_key": "nod", "test_case": "normal"}, nums)
        st, rs, _pl = ext.on_start_op(
            {"verb": "act_emote_run", "op_id": "nod-tick-wake", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual((st, rs), ("done", ""))
        return ext.actor_reqs["actor_1"]

    def _row(self, req):
        nums, svals = req.row("event", req.ext.peer.now)
        row = dict(zip(fake_ext_actor.E_NCOLS, nums))
        row.update(zip(fake_ext_actor.E_SCOLS, svals))
        return row

    def test_c_current_waypoint_is_the_per_tick_wake_pump(self):
        exp = self.EXP.read_text(encoding="utf-8")
        body = exp[exp.find("override vector CurrentWaypoint("):
                   exp.find("override bool TargetPositionIsFinal(")]
        self.assertIn('DsbxWakeActor("tick")', body, "falta el wake por tick en CurrentWaypoint")
        xsrc = X_ACTOR.read_text(encoding="utf-8")
        helper = xsrc[xsrc.find("void KeepEmoteActorAwake("):xsrc.find("override void OnTick(")]
        self.assertIn("CurrentWaypoint(req.m_Actor)", helper)
        tick = xsrc[xsrc.find("override void OnTick("):xsrc.find("void SafetyCleanup(")]
        self.assertIn("KeepEmoteActorAwake(req)", tick)
        self.assertLess(tick.find("KeepEmoteActorAwake(req)"), tick.find("TickEmote(req, timeslice)"))

    def test_real_probe_declares_tick_wake(self):
        ext = _ext_with_actors()
        self.assertTrue(ext.tick_wake, ext.wakeup)
        self.assertTrue(ext.wakeup["tick"], ext.wakeup)
        self.assertTrue(ext.wakeup["setemote"], ext.wakeup)

    def test_mutation_without_tick_wake_freezes_nod_until_finish_timeout(self):
        with _Env(DSBX_QA_EXP_BACKEND=str(self._no_tick_wake())):
            ext = _ext_with_actors()
            self.assertFalse(ext.tick_wake, ext.wakeup)
            self.assertTrue(ext.wakeup["setemote"], ext.wakeup)
            req = self._start_nod(ext)
            ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
            ext.on_tick(0.05)
            self.assertGreater(req.start_tick, 0.0)
            # >550 ms desde el wake de SetEmote: Dormant a mitad del nod (OnEntry DisableSimulation).
            ext.peer.now = req.start_tick + 700.0
            ext.on_tick(0.05)
            self.assertTrue(req.cb_present)
            self.assertEqual(req.on_finish, 0)
            ext.peer.now = req.start_tick + req.finish_timeout - 1.0
            ext.on_tick(0.05)
            self.assertEqual(req.on_finish, 0, "congelado: no debe llegar al OnFinish normal")
            row = self._row(req)
            self.assertEqual(row["on_finish_called_b"], 0.0, row)
            self.assertNotEqual(row["emote_state"], "terminado", row)
            ext.peer.now = req.start_tick + req.finish_timeout + 1.0
            ext.on_tick(0.05)
            self.assertGreater(req.cancel_tick, 0.0)
            self.assertNotEqual(req.state, "terminado")

    def test_with_tick_wake_nod_finishes_normally(self):
        ext = _ext_with_actors()
        self.assertTrue(ext.tick_wake, ext.wakeup)
        req = self._start_nod(ext)
        ext.peer.now = req.t_req + fake_ext_actor.EMOTE_START_DELAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertGreater(req.start_tick, 0.0)
        ext.peer.now = req.start_tick + fake_ext_actor.EMOTE_PLAY_MS + 1.0
        ext.on_tick(0.05)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.cause, "cb_normal")
        self.assertEqual(req.state, "terminado")
