"""Hallazgos de implementación S3: slot vanilla heredado y rechazo de act_behaviour_run."""

from pathlib import Path
import os
import unittest

import fake_ext_actor
import fake_peer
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


class TestS3ImplSafety(unittest.TestCase):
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
