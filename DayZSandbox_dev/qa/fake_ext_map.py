"""Homologo Python de DSBX_QA_X_Map (prefijo map_, 0 RPC)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import struct

import s_mapa_eval
import wire
from fake_peer import FakeExt

PREFIX = "map_"
RPC_BASE = 26102870
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "s_mapa_puntos.json"
WORLD_SIZE = 15360.0
SEA_CLASS_M = 1.0
TIDE_MEAN_M = 0.75
TIDE_AMP_M = 0.25
TIDE_PERIOD_S = 12.5
DEL_WAIT_K = 10
BARREL_BBOX_MIN_Y = -0.0838766098022461
BARREL_BBOX_MAX_Y = 0.9212318658828735
_VERBS = frozenset({"map_world_read", "map_feature_locate", "map_place_ground"})


def _clip32(s):
    if not isinstance(s, str):
        return ""
    return s[:32]


def _load_fixture():
    env_path = os.environ.get("DSBX_QA_MAP_FIXTURE", "").strip()
    if env_path:
        try:
            data = json.loads(Path(env_path).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    frozen = s_mapa_eval._load_frozen_fixture()
    if isinstance(frozen, dict):
        return frozen
    try:
        return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class MapFakeExt(FakeExt):
    def __init__(
        self,
        legacy_sea: bool = False,
        same_frame_census: bool = False,
        delete_lag_frames: int = 1,
    ):
        super().__init__()
        self.peer = None
        self.jobs = None
        self.m_SpawnSeqN = 0
        self.spawns_n = 0
        self.cleanup_n = 0
        self.objects = {}
        self._next_ref = 1
        self._seen = {}
        self.legacy_sea = bool(legacy_sea)
        # Modelo fiel del motor: ObjectDelete se aplica al cerrar el frame, asi
        # que el censo del mismo frame aun ve el objeto propio.  El modo legacy
        # reproduce la sonda b473de4 (censo en el mismo frame y post_frame_n
        # declarado +1) para que el veredicto offline coincida con la partida.
        self.same_frame_census = bool(same_frame_census)
        # Frames que el indice espacial del motor retiene el objeto borrado
        # despues de ObjectDelete (0/1/2/11).  Con lag > K la sonda debe emitir
        # el censo honesto y el oraculo falla cleanup_own_object_remains.
        self.delete_lag_frames = max(0, int(delete_lag_frames))
        self._pending_del = []
        self._pending_place = None
        self._fx = _load_fixture()
        self._patches = []
        self._surfaces = {}
        cap = self._fx.get("certifying_capture") or {}
        for pid, p in (cap.get("patches") or {}).items():
            roi = p.get("world_roi_m") or []
            samples = p.get("samples_256") or []
            if len(roi) == 4 and len(samples) == 256:
                self._patches.append((tuple(float(x) for x in roi), samples))
        pg = (cap.get("surfaces") or {}).get("P_GROUND") or {}
        pgp = pg.get("patch") or {}
        if isinstance(pgp.get("samples_256"), list) and len(pgp["samples_256"]) == 256:
            self._patches.append((tuple(float(x) for x in pgp["world_roi_m"]), pgp["samples_256"]))
        for sid, s in (cap.get("surfaces") or {}).items():
            if isinstance(s, dict):
                self._surfaces[sid] = s

    def init(self, peer, jobs):
        self.peer = peer
        self.jobs = jobs

    def handles(self, verb, role):
        return role == "server" and verb in _VERBS

    def on_shutdown(self):
        self._wipe()

    def _wipe(self):
        if self.objects:
            self.cleanup_n += 1
        self.objects.clear()
        self._pending_del = []
        self._pending_place = None

    def _apply_pending_deletes(self):
        for ref, _frame in self._pending_del:
            self.objects.pop(ref, None)
        self._pending_del = []

    def _apply_due_deletes(self):
        """Aplica los borrados cuyo frame ya cerro (motor: al cerrar el frame)."""
        frame = int(self._frame())
        keep = []
        for ref, dframe in self._pending_del:
            if int(dframe) + self.delete_lag_frames <= frame:
                self.objects.pop(ref, None)
            else:
                keep.append((ref, dframe))
        self._pending_del = keep

    def on_tick(self, timeslice_s):
        # Cierre de frame del motor: ObjectDelete se aplica al frame siguiente.
        self._apply_due_deletes()

    def _tick_ms(self):
        return float(self.peer.local_ms()) if self.peer else 0.0

    def _frame(self):
        return float(self.peer.frame) if self.peer else 0.0

    def _tide_m(self):
        t_s = self._tick_ms() / 1000.0
        return TIDE_MEAN_M + TIDE_AMP_M * math.sin(2.0 * math.pi * t_s / TIDE_PERIOD_S)

    def _surface_is_sea(self, y):
        """Aprox. vanilla: estanque/mar a y<=0. El test E9 puede sustituirlo."""
        return float(y) <= 0.0

    def _sea_b(self, y):
        yv = float(y)
        if self.legacy_sea:
            surface_is_sea = bool(self._surface_is_sea(yv))
            return 1.0 if (surface_is_sea or yv <= float(self._tide_m())) else 0.0
        return 1.0 if yv <= SEA_CLASS_M else 0.0

    def _sample(self, x, z):
        for sid, s in self._surfaces.items():
            if abs(float(s["req_x_m"]) - x) <= 0.05 and abs(float(s["req_z_m"]) - z) <= 0.05:
                y = float(s["terrain_y_m"])
                sb = self._sea_b(y)
                return y, sb, s
        for roi, samples in self._patches:
            xmin, zmin, xmax, zmax = roi
            if xmin - 1e-6 <= x <= xmax + 1e-6 and zmin - 1e-6 <= z <= zmax + 1e-6:
                cu = (x - xmin) / 3.75
                cv = (zmax - z) / 3.75
                if 0.0 <= cu <= 15.0 and 0.0 <= cv <= 15.0:
                    c0 = min(int(math.floor(cu)), 15)
                    r0 = min(int(math.floor(cv)), 15)
                    c1 = c0 + 1 if c0 < 15 else 15
                    r1 = r0 + 1 if r0 < 15 else 15
                    fx = cu - float(c0)
                    fy = cv - float(r0)

                    def cell_y(rr, cc):
                        return float(samples[rr * 16 + cc][0])

                    a = cell_y(r0, c0)
                    b = cell_y(r0, c1)
                    c = cell_y(r1, c0)
                    d = cell_y(r1, c1)
                    if fx >= fy:
                        y = a + (b - a) * fx + (d - b) * fy
                    else:
                        y = a + (c - a) * fy + (d - c) * fx
                    sb = self._sea_b(y)
                    if abs(cu - round(cu)) < 1e-9 and abs(cv - round(cv)) < 1e-9:
                        rr = int(round(cv))
                        cc = int(round(cu))
                        y = cell_y(rr, cc)
                        sb = self._sea_b(y)
                    return y, sb, None
        if z < 2800.0:
            return -2.0, self._sea_b(-2.0), None
        # Tierra de malla alta: con y_min observado ~1 m el luma de y=2 m
        # comprimía MAP-01 (mean_abs_diff_flipped < 15).
        return 80.0, self._sea_b(80.0), None

    def _road_ray(self, x, z, terrain_y):
        y, _sb, surf = self._sample(x, z)
        road = terrain_y
        ray_b = 0.0
        hit_y = 0.0
        hit_cls = ""
        if surf is not None:
            road = float(surf.get("road_y_m", terrain_y))
            ray_b = float(surf.get("ray_hit_b", 0.0))
            hit_y = float(surf.get("hit_y_m", 0.0))
            hit_cls = str(surf.get("hit_class_id") or "")
        return road, ray_b, hit_y, hit_cls

    def on_start_op(self, op, args_unpacked, raw_args):
        verb = op["verb"]
        if verb == "map_world_read":
            return self._world_read(args_unpacked)
        if verb == "map_feature_locate":
            return self._locate(args_unpacked)
        if verb == "map_place_ground":
            return self._place(op, args_unpacked)
        return ("rejected", "unknown_verb", wire.empty_payload())

    def _world_read(self, args_unpacked):
        st = args_unpacked["str"]
        nm = args_unpacked["num"]
        mode = st.get("mode_id", "")
        if mode not in ("grid_row", "patch_row"):
            return ("rejected", "bad_args", wire.empty_payload())
        for k in ("x0_m", "z0_m", "step_m", "row_n", "chunk_n"):
            if k not in nm:
                return ("rejected", "bad_args", wire.empty_payload())
        x0 = float(nm["x0_m"])
        z0 = float(nm["z0_m"])
        step = float(nm["step_m"])
        row_n = float(nm["row_n"])
        chunk_n = float(nm["chunk_n"])
        if step <= 0.0 or row_n < 0.0 or not (1.0 <= chunk_n <= 8.0):
            return ("rejected", "bad_args", wire.empty_payload())
        n = int(round(chunk_n))
        rows = []
        for c in range(n):
            x = x0 + c * step
            y, sb, _ = self._sample(x, z0)
            rows.append({"y_m": y, "sea_b": sb})
        payload = wire.pack_payload(
            scalars_str={"world_name": "chernarusplus", "mode_id": mode},
            scalars_num={
                "world_size_m": WORLD_SIZE,
                "sea_level_m": self._tide_m(),
                "x0_m": x0,
                "z0_m": z0,
                "step_m": step,
                "row_n": row_n,
                "tick_ms": self._tick_ms(),
                "frame": self._frame(),
            },
            num_cols=["y_m", "sea_b"],
            row_dicts=rows,
        )
        return ("done", "", payload)

    def _locate(self, args_unpacked):
        st = args_unpacked["str"]
        nm = args_unpacked["num"]
        point_id = st.get("point_id", "")
        kind = st.get("feature_kind", "")
        mode = st.get("mode_id", "")
        if kind not in ("relief_peak", "coast_ns", "coast_ew") or mode not in ("calibrate", "verify"):
            return ("rejected", "bad_args", wire.empty_payload())
        for k in ("x_min_m", "z_min_m", "x_max_m", "z_max_m"):
            if k not in nm:
                return ("rejected", "bad_args", wire.empty_payload())
        has_req = "req_x_m" in nm or "req_z_m" in nm
        if mode == "calibrate" and has_req:
            return ("rejected", "bad_args", wire.empty_payload())
        if mode == "verify" and ("req_x_m" not in nm or "req_z_m" not in nm):
            return ("rejected", "bad_args", wire.empty_payload())
        xmin = float(nm["x_min_m"])
        zmin = float(nm["z_min_m"])
        xmax = float(nm["x_max_m"])
        zmax = float(nm["z_max_m"])
        if xmax <= xmin or zmax <= zmin:
            return ("rejected", "bad_args", wire.empty_payload())
        grid_y = []
        grid_s = []
        for r in range(16):
            row_y = []
            row_s = []
            for c in range(16):
                sx = xmin + 3.75 * c
                sz = zmax - 3.75 * r
                y, sb, _ = self._sample(sx, sz)
                if kind in ("coast_ns", "coast_ew") and not any(
                    abs(float(s["req_x_m"]) - sx) <= 0.05 for s in self._surfaces.values()
                ):
                    in_patch = False
                    for roi, _samples in self._patches:
                        if roi[0] - 1e-3 <= sx <= roi[2] + 1e-3 and roi[1] - 1e-3 <= sz <= roi[3] + 1e-3:
                            in_patch = True
                            break
                    if not in_patch:
                        if kind == "coast_ns":
                            y, sb = (3.0, 0.0) if r < 8 else (-1.0, 1.0)
                        else:
                            y, sb = (3.0, 0.0) if c < 8 else (-1.0, 1.0)
                row_y.append(y)
                row_s.append(sb)
            grid_y.append(row_y)
            grid_s.append(row_s)
        found = 0.0
        srv_x = srv_y = srv_z = prom = 0.0
        a0 = (0.0, 0.0, 0.0, 0.0)
        a1 = (0.0, 0.0, 0.0, 0.0)
        if kind == "relief_peak":
            ymax = max(grid_y[r][c] for r in range(16) for c in range(16))
            yborder = max(
                grid_y[r][c] for r in range(16) for c in range(16) if r in (0, 15) or c in (0, 15)
            )
            prom = ymax - yborder
            any_sea = any(grid_s[r][c] != 0.0 for r in range(16) for c in range(16))
            m_srv = [
                (r, c)
                for r in range(1, 15)
                for c in range(1, 15)
                if grid_y[r][c] >= ymax - 0.5
            ]
            if (not any_sea) and prom >= 5.0 and 1 <= len(m_srv) <= 9:
                found = 1.0
                srv_x = sum(xmin + 3.75 * c for _, c in m_srv) / float(len(m_srv))
                srv_z = sum(zmax - 3.75 * r for r, _ in m_srv) / float(len(m_srv))
                srv_y = ymax
                br, bc = max(
                    ((r, c) for r in range(16) for c in range(16) if r in (0, 15) or c in (0, 15)),
                    key=lambda rc: grid_y[rc[0]][rc[1]],
                )
                ir, ic = max(
                    ((r, c) for r in range(1, 15) for c in range(1, 15)),
                    key=lambda rc: grid_y[rc[0]][rc[1]],
                )
                a0 = (xmin + 3.75 * bc, zmax - 3.75 * br, grid_y[br][bc], grid_s[br][bc])
                a1 = (xmin + 3.75 * ic, zmax - 3.75 * ir, grid_y[ir][ic], grid_s[ir][ic])
        else:
            if kind == "coast_ns":
                line_s = [grid_s[k][8] for k in range(16)]
                line_y = [grid_y[k][8] for k in range(16)]
            else:
                line_s = [grid_s[8][k] for k in range(16)]
                line_y = [grid_y[8][k] for k in range(16)]
            cands = [
                k
                for k in range(3, 14)
                if all(line_s[t] == 0.0 for t in range(0, k)) and all(line_s[t] == 1.0 for t in range(k, 16))
            ]
            if len(cands) == 1:
                kstar = cands[0]
                yland = struct.unpack("<f", struct.pack("<f", float(line_y[kstar - 1])))[0]
                prom = float(yland) - float(SEA_CLASS_M)
                if prom >= 0.20:
                    found = 1.0
                    srv_y = yland
                    if kind == "coast_ns":
                        srv_x = xmin + 30.0
                        srv_z = zmax - (kstar - 0.5) * 3.75
                        a0 = (srv_x, zmax - (kstar - 1) * 3.75, yland, 0.0)
                        a1 = (srv_x, zmax - kstar * 3.75, line_y[kstar], 1.0)
                    else:
                        srv_x = xmin + (kstar - 0.5) * 3.75
                        srv_z = zmax - 30.0
                        a0 = (xmin + (kstar - 1) * 3.75, srv_z, yland, 0.0)
                        a1 = (xmin + kstar * 3.75, srv_z, line_y[kstar], 1.0)
        req_x = float(nm["req_x_m"]) if mode == "verify" else 0.0
        req_z = float(nm["req_z_m"]) if mode == "verify" else 0.0
        err_xz = 0.0
        err_refl = 0.0
        if mode == "calibrate":
            decision = "located" if found == 1.0 else "rejected"
            reason = "" if found == 1.0 else "feature_not_found"
        else:
            err_xz = math.hypot(req_x - srv_x, req_z - srv_z)
            err_refl = abs((WORLD_SIZE - req_z) - srv_z)
            if req_x < 0.0 or req_x > WORLD_SIZE or req_z < 0.0 or req_z > WORLD_SIZE:
                decision, reason = "rejected", "out_of_map"
            elif found == 0.0:
                decision, reason = "rejected", "feature_not_found"
            elif err_xz >= 10.0 and err_refl < 50.0 and abs(req_x - srv_x) < 50.0:
                decision, reason = "rejected", "inverted_axis"
            elif err_xz >= 10.0:
                decision, reason = "rejected", "verification_error_exceeded"
            else:
                decision, reason = "verified", ""
        payload = wire.pack_payload(
            scalars_str={
                "point_id": _clip32(point_id),
                "mode_id": mode,
                "decision_id": decision,
                "reject_reason_id": reason,
            },
            scalars_num={
                "req_x_m": req_x,
                "req_z_m": req_z,
                "srv_feature_found_b": found,
                "srv_x_m": srv_x,
                "srv_y_m": srv_y,
                "srv_z_m": srv_z,
                "prominence_m": prom,
                "err_xz_m": err_xz,
                "err_reflected_z_m": err_refl,
                "tick_ms": self._tick_ms(),
                "frame": self._frame(),
            },
            num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
            row_dicts=[
                {"sx_m": a0[0], "sz_m": a0[1], "y_m": a0[2], "sea_b": a0[3]},
                {"sx_m": a1[0], "sz_m": a1[1], "y_m": a1[2], "sea_b": a1[3]},
            ],
        )
        return ("done", "", payload)

    def _place(self, op, args_unpacked):
        st = args_unpacked["str"]
        nm = args_unpacked["num"]
        point_id = st.get("point_id", "")
        class_id = st.get("class_id", "")
        if "req_x_m" not in nm or "req_z_m" not in nm or not class_id:
            return ("rejected", "bad_args", wire.empty_payload())
        req_x = float(nm["req_x_m"])
        req_z = float(nm["req_z_m"])
        frame0 = int(self._frame())
        seq_pre = self.m_SpawnSeqN
        fault = op.get("qa_fault") or ""
        out_map = req_x < 0.0 or req_x > WORLD_SIZE or req_z < 0.0 or req_z > WORLD_SIZE
        terrain_y = 0.0
        road_y = 0.0
        ray_b = 0.0
        hit_y = 0.0
        hit_cls = ""
        if not out_map:
            terrain_y, _sb, _ = self._sample(req_x, req_z)
            road_y, ray_b, hit_y, hit_cls = self._road_ray(req_x, req_z, terrain_y)
        elevated = (not out_map) and (
            (road_y - terrain_y > 0.25) or (ray_b == 1.0 and hit_y > terrain_y + 0.25)
        )
        decision = "rejected"
        reason = ""
        do_spawn = False
        if out_map:
            reason = "out_of_map"
        elif elevated and fault != "ignore_elevated_surface":
            reason = "elevated_surface"
            if fault == "spawn_then_reject":
                do_spawn = True
        else:
            do_spawn = True
        census_pre = sorted(self.objects.items())
        pre_count = len(census_pre)
        obs_class = ""
        ent_id = 0
        obs_x = obs_y = obs_z = 0.0
        bbox_min = BARREL_BBOX_MIN_Y
        bbox_max = BARREL_BBOX_MAX_Y
        obs_surf = 0.0
        own_ref = 0
        del_frame = 0
        if do_spawn:
            if self.peer is not None and not self.peer.lease_valid():
                self.cleanup_n += 1
                self.objects.clear()
                self._pending_del = []
                return ("error", "lease_expired", wire.empty_payload())
            self.m_SpawnSeqN += 1
            self.spawns_n += 1
            own_ref = self._next_ref
            self._next_ref += 1
            obs_class = _clip32(class_id)
            obs_x = req_x
            obs_z = req_z
            obs_y = terrain_y - bbox_min
            obs_surf = terrain_y
            self.objects[own_ref] = {"class_id": class_id, "x": obs_x, "z": obs_z}
            del_frame = frame0
            self._pending_del.append((own_ref, del_frame))
            self.cleanup_n += 1
            if reason == "":
                decision = "placed"
        else:
            self.cleanup_n += 1
            self.objects.clear()
            self._pending_del = []
        spawned = bool(do_spawn)
        state = {
            "op_id": op.get("op_id", ""),
            "frame0": frame0,
            "tick_ms": self._tick_ms(),
            "seq_pre": seq_pre,
            "seq_post": self.m_SpawnSeqN,
            "point_id": point_id,
            "decision": decision,
            "reason": reason,
            "hit_cls": hit_cls,
            "obs_class": obs_class,
            "req_x": req_x,
            "req_z": req_z,
            "terrain_y": terrain_y,
            "road_y": road_y,
            "ray_b": ray_b,
            "hit_y": hit_y,
            "ent_id": ent_id,
            "obs_x": obs_x,
            "obs_y": obs_y,
            "obs_z": obs_z,
            "bbox_min": bbox_min,
            "bbox_max": bbox_max,
            "obs_surf": obs_surf,
            "pre_count": pre_count,
            "census_pre": census_pre,
            "own_ref": own_ref,
            "del_frame": del_frame,
            "trace": [],
            "wait_n": 0,
        }
        if spawned and not self.same_frame_census and self.peer is not None:
            # Fiel al motor: ObjectDelete se aplica al cerrar el frame, asi que
            # el censo posterior solo puede tomarse cuando el bucle avanza frame.
            self._pending_place = state
            return ("pending", "", wire.empty_payload())
        if spawned:
            # Legacy b473de4: se declara un frame posterior pero se consulta ya.
            census_post = sorted(self.objects.items())
            payload = self._place_payload(state, del_frame + 1, census_post)
            self._apply_pending_deletes()
            return ("done", "", payload)
        census_post = sorted(self.objects.items())
        payload = self._place_payload(state, int(self._frame()), census_post)
        return ("done", "", payload)

    def on_finish_op(self, op, args_unpacked):
        state = self._pending_place
        if state is None or state.get("op_id") != op.get("op_id", ""):
            return ("rejected", "unknown_verb", wire.empty_payload())
        del_frame = int(state["del_frame"])
        waited = int(self._frame()) - del_frame
        if waited < 1:
            # El motor aun no ha cerrado el frame del borrado.
            return ("pending", "", wire.empty_payload())
        self._apply_due_deletes()
        waited = min(waited, DEL_WAIT_K)
        own_present = state["own_ref"] in self.objects
        trace = state.setdefault("trace", [])
        if not trace or trace[-1][0] != waited:
            trace.append((waited, own_present))
        state["wait_n"] = waited
        if own_present and waited < DEL_WAIT_K:
            # El indice espacial aun retiene el objeto: esperar otro frame.
            return ("pending", "", wire.empty_payload())
        self._pending_place = None
        census_post = sorted(self.objects.items())
        return ("done", "", self._place_payload(state, int(self._frame()), census_post))

    def _trace_str(self, state) -> str:
        parts = ["f%d:%d" % (w, 1 if present else 0) for w, present in state.get("trace", [])]
        return _clip32(",".join(parts))

    def _place_payload(self, state, post_frame, census_post):
        rows = []
        for ref, _ent in state["census_pre"]:
            rows.append({"id_n": float(ref), "ref_n": float(ref), "phase_s": "pre"})
        for ref, _ent in census_post:
            rows.append({"id_n": float(ref), "ref_n": float(ref), "phase_s": "post"})
        obs_class = state["obs_class"]
        nums = {
            "req_x_m": state["req_x"],
            "req_z_m": state["req_z"],
            "terrain_y_m": state["terrain_y"],
            "road_y_m": state["road_y"],
            "ray_hit_b": state["ray_b"],
            "hit_y_m": state["hit_y"],
            "seq_pre_n": float(state["seq_pre"]),
            "seq_post_n": float(state["seq_post"]),
            "ent_id_n": float(state["ent_id"]),
            "obs_x_m": state["obs_x"],
            "obs_y_m": state["obs_y"],
            "obs_z_m": state["obs_z"],
            "bbox_min_y_m": state["bbox_min"] if obs_class else 0.0,
            "bbox_max_y_m": state["bbox_max"] if obs_class else 0.0,
            "obs_surf_y_m": state["obs_surf"],
            "pre_count_n": float(state["pre_count"]),
            "post_count_n": float(len(census_post)),
            "tick_ms": state["tick_ms"],
            "frame": float(state["frame0"]),
            "own_ref_n": float(state["own_ref"]),
            "delete_frame_n": float(state["del_frame"]),
            "post_frame_n": float(post_frame),
            "census_ids_b": 1.0,
        }
        if state.get("trace"):
            nums["diag_del_wait_n"] = float(state.get("wait_n", 0))
        strs = {
            "point_id": _clip32(state["point_id"]),
            "decision_id": state["decision"],
            "reject_reason_id": state["reason"],
            "hit_class_id": _clip32(state["hit_cls"]),
            "obs_class_id": _clip32(obs_class),
        }
        if state.get("trace"):
            strs["diag_del_trace_s"] = self._trace_str(state)
        payload = wire.pack_payload(
            scalars_str=strs,
            scalars_num=nums,
            num_cols=["id_n", "ref_n"],
            str_cols=["phase_s"],
            row_dicts=rows,
        )
        return payload


def create_ext(peer, jobs):
    ext = MapFakeExt()
    return ext
