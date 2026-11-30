"""Contraejemplos de marea con evaluate() y una parte sintética completa."""

import argparse
import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
from tests import test_s_mapa_offline as fixtures
import s_mapa_eval
import wire


def load_r13():
    source = ROOT / "_encargo" / "r13" / "_new_s_mapa_eval_backup.py"
    mod = types.ModuleType("verif_eval_r13")
    mod.__file__ = s_mapa_eval.__file__
    sys.modules[mod.__name__] = mod
    exec(compile(source.read_bytes(), str(source), "exec"), mod.__dict__)
    return mod


def set_numeric(read, name, value):
    index = read["nk"].index(name)
    if value is None:
        read["nk"].pop(index)
        read["nv"].pop(index)
    else:
        read["nv"][index] = value


def write_case(pdir, base_rows, base_steps, geometry_ids, elapsed, tides, order, overrides):
    offsets = {oid: i for i, oid in enumerate(geometry_ids)}
    clock = {geometry_ids[j]: (i, elapsed[i], tides[i]) for i, j in enumerate(order)}
    shifted = elapsed[-1] + 50.0
    rows = copy.deepcopy(base_rows)
    for row in rows:
        event = row["ev"]
        oid = row["op_ids"][0] if event == "poll" and row["op_ids"] else row.get("op_id")
        if oid not in clock:
            if row["t_ms"] > 12.0:
                row["t_ms"] += shifted
            continue
        i, time, tide = clock[oid]
        bridge_time = 20.0 + time
        frame = 101 + 120 * i
        if event == "enq":
            row["t_ms"] = bridge_time - 1.0
        elif event == "poll":
            row["t_ms"] = bridge_time - 0.5
            row["now_ms"] = row["t_ms"]
            row["tick_s"] = time / 1000.0
            row["frame"] = frame
        elif event == "result":
            row["t_ms"] = bridge_time + 1.0
            result = row["result"]
            result.update(recv_ms=time, done_ms=time + 0.25, frame_recv=frame, frame_done=frame)
            read = result["read"]
            read["frame"] = frame
            read["tick_s"] = time / 1000.0
            set_numeric(read, "frame", frame)
            set_numeric(read, "sea_level_m", tide)
            set_numeric(read, "tick_ms", overrides.get(offsets[oid], time))
            row["body_len"] = len(wire.result_wire_bytes(result))
    rows.sort(key=lambda row: row["t_ms"])
    samples = pdir / "samples"
    fixtures._write_jsonl(samples / "bridge.jsonl", rows)
    steps = copy.deepcopy(base_steps)
    for row in steps:
        if row.get("op_ids") == geometry_ids:
            row["op_ids"] = [geometry_ids[i] for i in order]
    fixtures._write_jsonl(samples / "scenario.jsonl", steps)


def verdict(module, pdir):
    try:
        v = module.evaluate(pdir, repo_root=ROOT)
    except (TypeError, OverflowError) as exc:
        return {"exception": type(exc).__name__, "message": str(exc)}
    return {key: v[key] for key in ("exit_code", "verdict", "reasons")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caso", help="ID de un caso individual")
    opts = parser.parse_args()
    cls = fixtures.SMapaOracleOfflineTests
    cls.setUpClass()
    try:
        pdir = Path(tempfile.mkdtemp(prefix="parte-marea-", dir=HERE))
        fx = cls()._sea_level_1_fixture()
        fixtures._build_synthetic_part(
            pdir, git_head=cls.real_git_head, probe_stamp=cls.real_probe_stamp,
            custom_fixture=fx, fixture_sea_level_m=1.0, read_sea_level_m=0.75,
        )
        samples = pdir / "samples"
        provenance = json.loads((samples / "map_provenance.json").read_bytes())
        ids = provenance["grid_op_ids"] + provenance["patch_op_ids"]
        rows = fixtures.f03_common.read_jsonl(samples / "bridge.jsonl")
        steps = fixtures.f03_common.read_jsonl(samples / "scenario.jsonl")
        order = list(range(len(ids)))
        count = len(ids)
        elapsed_200 = [200 * i for i in order]
        elapsed_600 = [600 * i for i in order]
        wave = [0.75 + 0.25 * math.sin(2.0 * math.pi * t / 12500) for t in elapsed_600]
        middle_jump = [0.5] + [1.0] * (count - 1)
        low_jump = [0.75] + [0.79] * (count - 1)
        constant = [0.75] * count
        cases = {
            "A0_seno_600ms": (elapsed_600, wave, order, {}, 0, True),
            "A1_seno_600ms_orden_cruzado": (elapsed_600, wave, [1, 0] + order[2:], {}, 2, False),
            "A2_salto_justo_en_tope": ([500 * i for i in order], [0.7] + [0.8] * (count - 1), order, {}, 2, False),
            "B0_salto_05_con_200ms": (elapsed_200, middle_jump, order, {}, 2, True),
            "B1_salto_05_tick_inflado": (elapsed_200, middle_jump, order, {1: 2500}, 0, True),
            "B2_salto_05_con_2500ms": ([0] + [2300 + t for t in elapsed_200[1:]], middle_jump, order, {}, 0, True),
            "B3_salto_05_entre_malla_y_parche": (elapsed_200, [0.5] * 128 + [1.0] * 192, order, {}, 2, False),
            "C0_mismo_tick_misma_marea": (elapsed_200, constant, order, {1: 0}, 0, False),
            "C1_mismo_tick_salto_004": (elapsed_200, low_jump, order, {1: 0}, 0, False),
            "C2_retroceso_1ms_salto_004": (elapsed_200, low_jump, order, {1: -1}, 0, False),
            "C3_retroceso_inflando_tope_siguiente": (elapsed_200, [0.5, 0.54] + [1.0] * (count - 2), order,
                                                     {0: 10000, 1: 7500, 2: 10200}, 0, True),
            "C4_mismo_tick_salto_008": (elapsed_200, [0.64] + [0.72] * (count - 1), order, {1: 0}, 2, False),
            "C5_tick_ausente_segunda": (elapsed_200, constant, order, {1: None}, 2, False),
            "C6_tick_ausente_primer_parche": (elapsed_200, constant, order, {128: None}, 2, False),
            "C7_tick_ausente_primera": (elapsed_200, constant, order, {0: None}, 2, False),
            "C8_primera_1_en_tick_0": (elapsed_200, [1.0] * count, order, {}, 0, False),
            "C9_primera_fuera_del_rango": (elapsed_200, [0.0] + constant[1:], order, {}, 2, False),
            "C10_tick_inconvertible": (elapsed_200, constant, order, {0: 10 ** 400}, "OverflowError", True),
        }
        # Mantener los ticks plausibles después de la pareja o terna manipulada.
        times, vals, idxs, edits, code, compare = cases["B1_salto_05_tick_inflado"]
        edits.update({i: 2300 + t for i, t in enumerate(times) if i >= 2})
        times, vals, idxs, edits, code, compare = cases["C3_retroceso_inflando_tope_siguiente"]
        edits.update({i: 9800 + t for i, t in enumerate(times) if i >= 3})

        if opts.caso and opts.caso not in cases:
            parser.error(f"Caso desconocido. Opciones: {', '.join(cases)}")
        r13 = load_r13()
        print("parte_sintetica", pdir.relative_to(ROOT).as_posix(), flush=True)
        with patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=fx), patch.object(
            r13, "_load_frozen_fixture", return_value=fx
        ):
            for name, (times, vals, idxs, edits, expected, compare) in cases.items():
                if opts.caso and name != opts.caso:
                    continue
                write_case(pdir, rows, steps, ids, times, vals, idxs, edits)
                now = verdict(s_mapa_eval, pdir)
                result = {"caso": name, "r14": now}
                if compare:
                    result["r13"] = verdict(r13, pdir)
                print(json.dumps(result, ensure_ascii=True), flush=True)
                assert now.get("exit_code", now.get("exception")) == expected, result

        if opts.caso is None:
            cap = s_mapa_eval._tide_step_cap_m
            ok = s_mapa_eval._sea_tide_sequence_ok
            print("delta_binario", repr(0.8 - 0.7), "tope", repr(cap(0.5)))
            print("sin_lista_ticks", ok([0.64, 0.72], 1.0), "lista_con_None", ok([0.64, 0.72], 1.0, [0, None]))
            try:
                cap(None)
            except TypeError as exc:
                print("cap_None", type(exc).__name__, str(exc))
    finally:
        cls.doClassCleanups()


if __name__ == "__main__":
    main()
