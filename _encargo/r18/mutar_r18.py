"""Mutantes r18: r17 mas M18* y el test que mata a cada uno."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
EV = QA / "s_mapa_eval.py"
FAKE = QA / "fake_ext_map.py"
PROBE = QA / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
COTEJO = ROOT / "_encargo" / "r18" / "cotejo_recert_vs_verif.py"
PY = r"C:\Python314\python.exe"

EVAL_TESTS = [
    "test_r14_04_sea_b_siempre_1",
    "test_r14_05_sea_b_siempre_0",
    "test_r9_02_d_controles",
    "test_r14_06_sonda_vieja_entre_marea_y_1",
    "test_r14_07_marea_fuera_rango",
    "test_r15_01_dt_06s_salto_015_inconclusive",
]
IMPL_CMD = [PY, "-m", "unittest", "qa.tests.test_s_mapa_impl_r3", "-v"]


def run_eval(names: list[str]) -> tuple[int, str]:
    cmd = [PY, "-B", str(ROOT / "_encargo" / "r16" / "run_named_offline.py"), *names]
    r = subprocess.run(cmd, cwd=str(QA), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def run_impl(names: list[str] | None = None) -> tuple[int, str]:
    if not names:
        r = subprocess.run(IMPL_CMD, cwd=str(QA.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout + r.stderr
    chunks = []
    rc_any = 0
    for n in names:
        cmd = [PY, "-m", "unittest", f"qa.tests.test_s_mapa_impl_r3.SMapaImplR3Tests.{n}", "-v"]
        r = subprocess.run(cmd, cwd=str(QA.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        print(f"   variante {n}: rc={r.returncode}")
        chunks.append(out)
        if r.returncode != 0:
            rc_any = r.returncode
    return rc_any, "\n".join(chunks)


def fail_names(out: str) -> list[str]:
    found = []
    for m in re.finditer(r"^FAIL: (\S+)", out, re.M):
        found.append(m.group(1))
    return found


M = [
    (
        "M16a_sea_b_siempre_1",
        EV,
        "    if sea_b == 1.0:\n        return y_m <= float(level)",
        "    if sea_b == 1.0:\n        return True",
        "eval",
        EVAL_TESTS,
        "clasificacion sea_b=1 siempre verdadera",
        False,
    ),
    (
        "M16b_sea_b_siempre_0",
        EV,
        "    if sea_b == 0.0:\n        return y_m > float(level)",
        "    if sea_b == 0.0:\n        return True",
        "eval",
        EVAL_TESTS,
        "clasificacion sea_b=0 siempre verdadera",
        False,
    ),
    (
        "M16c_nivel_fijo_0",
        EV,
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) != 1.0:",
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) not in (0.0, 1.0):",
        "eval",
        EVAL_TESTS,
        "acepta fixture a 0,0",
        False,
    ),
    (
        "M16d_sonda_vieja_clasifica_con_marea",
        EV,
        "            if not _sea_class_exact(yv, sb, sea_level_m):",
        "            if not _sea_class_exact(yv, sb, float(u_read[\"num\"].get(\"sea_level_m\") or 0.0)):",
        "eval",
        EVAL_TESTS + ["test_r14_06b_y080_marea064_clase_cambia_con_mar_fijo"],
        "clasifica con marea viva (parche y malla)",
        True,
        ["test_r14_06b_y080_marea064_clase_cambia_con_mar_fijo"],
    ),
    (
        "M16e_marea_fuera_rango",
        EV,
        "    return TIDE_MIN_M <= tide <= TIDE_MAX_M",
        "    return True",
        "eval",
        EVAL_TESTS,
        "acepta marea fuera de [0,5;1,0]",
        False,
    ),
    (
        "M16f_salto_marea_sin_tope",
        EV,
        "                if not math.isfinite(cap) or abs(tide - prev) > cap:",
        "                if False:",
        "eval",
        EVAL_TESTS,
        "no aplica tope de salto",
        False,
    ),
    (
        "M16g_tope_fijo_005",
        EV,
        "    return max(TIDE_MAX_STEP_M, TIDE_RATE_M_S * float(dt_s))",
        "    return TIDE_MAX_STEP_M",
        "eval",
        ["test_r14_08_tope_unitario", "test_r15_01_dt_06s_salto_015_inconclusive"],
        "tope fijo 0,05 sin normalizar por dt",
        False,
    ),
    (
        "M16h_constante_sonda_0",
        PROBE,
        "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
        "static const float DSBX_QA_SEA_CLASS_M = 0.0;",
        "impl",
        [],
        "constante de la sonda a 0,0",
        False,
    ),
    (
        "M16i_prom_con_marea_locate",
        FAKE,
        "                prom = float(yland) - float(SEA_CLASS_M)",
        "                prom = float(yland) - float(self._tide_m())",
        "impl",
        [],
        "prom con marea en locate del fake",
        False,
    ),
    (
        "M17a_seab_offset",
        PROBE,
        "if (y <= DSBX_QA_SEA_CLASS_M)",
        "if (y <= DSBX_QA_SEA_CLASS_M - 0.5)",
        "impl",
        [],
        "SeaB con constante menos 0,5",
        False,
    ),
    (
        "M17b_prom_alias_seaLevel",
        PROBE,
        "prom = yland - DSBX_QA_SEA_CLASS_M;",
        "float b = seaLevel;\n\t\t\t\tprom = yland - b;",
        "impl",
        [],
        "prom = yland - b con b=seaLevel",
        False,
        ["test_a_parse_seab_and_call_sites", "test_c_e9_legacy_fake_fails_oracle"],
    ),
    (
        "M18a_fake_sea_class_0",
        FAKE,
        "SEA_CLASS_M = 1.0",
        "SEA_CLASS_M = 0.0",
        "impl",
        [],
        "SEA_CLASS_M = 0 en el fake",
        False,
        ["test_b_parity_edges", "test_d_d1_float32_edge"],
    ),
    (
        "M18b_marea_lt",
        EV,
        "    return TIDE_MIN_M <= tide <= TIDE_MAX_M",
        "    return TIDE_MIN_M < tide < TIDE_MAX_M",
        "eval",
        ["test_r19_01_marea_min_inclusive", "test_r14_07_marea_fuera_rango"],
        "limites de marea estrictos <",
        False,
        ["test_r19_01_marea_min_inclusive"],
    ),
    (
        "M18c_marea_un_lado",
        EV,
        "    return TIDE_MIN_M <= tide <= TIDE_MAX_M",
        "    return tide <= TIDE_MAX_M",
        "eval",
        ["test_r19_02_marea_bajo_min", "test_r14_07_marea_fuera_rango"],
        "marea solo tope superior",
        False,
        ["test_r19_02_marea_bajo_min"],
    ),
    (
        "M18d_salto_ge",
        EV,
        "                if not math.isfinite(cap) or abs(tide - prev) > cap:",
        "                if not math.isfinite(cap) or abs(tide - prev) >= cap:",
        "eval",
        ["test_r14_08_tope_unitario", "test_r19_03_salto_igual_al_tope"],
        "> vs >= en tope de salto",
        False,
        ["test_r14_08_tope_unitario", "test_r19_03_salto_igual_al_tope"],
    ),
    (
        "M18e_luma_sin_check",
        EV,
        "    if not (_is_finite_num(cy_min) and _is_finite_num(cy_max)) or not (float(cy_min) < float(cy_max)):\n        return (None, \"invalid_global_luma_range\")\n    if float(cy_max) - float(cy_min) < 1.0:\n        return (None, \"invalid_global_luma_range\")\n",
        "",
        "eval",
        ["test_r17_01_invalid_global_luma_range_eval"],
        "quita las comprobaciones de luma",
        False,
        ["test_r17_01_invalid_global_luma_range_eval"],
    ),
    (
        "M18f_sonda_umbral_120",
        PROBE,
        "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
        "static const float DSBX_QA_SEA_CLASS_M = 1.20;",
        "impl",
        [],
        "umbral 1,20 en la sonda (3b)",
        False,
        ["test_a_parse_seab_and_call_sites", "test_b_parity_edges", "test_c_e9_legacy_fake_fails_oracle"],
    ),
    (
        "M18g_sonda_marea",
        PROBE,
        "if (y <= DSBX_QA_SEA_CLASS_M)",
        "if (y <= seaLevel)",
        "impl",
        [],
        "sonda clasifica con marea (3b)",
        False,
        ["test_a_parse_seab_and_call_sites", "test_b_parity_edges", "test_c_e9_legacy_fake_fails_oracle"],
    ),
    (
        "M18h_quita_proteccion_clase",
        EV,
        "            if not _sea_class_exact(yv, sb, sea_level_m):\n                return _inconclusive(\"invalid_sea_classification\")\n",
        "",
        "eval",
        ["test_r19_04_fake_umbral_120_o_marea_nunca_pasa"],
        "quita la proteccion sea_b vs mar 1,0 (debe matar r19_04)",
        True,
        ["test_r19_04_fake_umbral_120_o_marea_nunca_pasa"],
    ),
    (
        "M20a_runner_pisa_sello_certificadora",
        QA / "s_mapa_run.py",
        "    cert = fixture[\"certifying_capture\"]\n    cert_text = json.dumps(cert, indent=2, sort_keys=True)\n",
        "    gh = gate_core.git_harness(repo_root=REPO_ROOT)[\"git_head\"]\n"
        "    stamp = f03_common.compute_probe_stamp_at_commit(gh, repo_root=REPO_ROOT)\n"
        "    cap = f03_common.read_wire_cap_at_commit(gh, repo_root=REPO_ROOT)\n"
        "    cert = fixture[\"certifying_capture\"]\n"
        "    cert[\"certifying_git_head\"] = gh\n"
        "    cert[\"certifying_probe_stamp\"] = stamp\n"
        "    cert[\"certifying_wire_cap\"] = cap\n"
        "    hello = cert.get(\"certifying_hello\")\n"
        "    if isinstance(hello, dict):\n"
        "        hello[\"probe_ver\"] = \"dsbx-qa1+\" + stamp\n"
        "    cert_text = json.dumps(cert, indent=2, sort_keys=True)\n",
        "eval",
        ["test_r20_01_runner_no_pisa_sello_certificadora"],
        "runner pisa sello/HEAD/hello de la certificadora",
        False,
        ["test_r20_01_runner_no_pisa_sello_certificadora"],
    ),
    (
        "M20b_quita_rev_parse",
        EV,
        "    try:\n        full_head = f03_common.resolve_git_head(git_head, repo_root=root)\n    except f03_common.StampSourceUnavailableError:\n        return _inconclusive(\"stamp_source_unavailable\")\n    if full_head == REJECTED_PART_HEAD_FULL or any(\n        full_head.startswith(pref.lower()) for pref in REJECTED_PART_HEAD_PREFIXES\n    ):\n        return _inconclusive(\"old_probe_unverified\")\n\n    try:\n        expected_stamp = f03_common.compute_probe_stamp_at_commit(full_head, repo_root=root)\n    except f03_common.StampSourceUnavailableError:\n        return _inconclusive(\"stamp_source_unavailable\")\n    stamp_l = expected_stamp.strip().lower() if isinstance(expected_stamp, str) else \"\"\n    if stamp_l in REJECTED_PROBE_STAMPS:\n        return _inconclusive(\"old_probe_unverified\")\n    frozen_for_stamp = _load_frozen_fixture() or {}\n    approved_exec = set()\n    accred_stamps = frozen_for_stamp.get(\"accreditation\") or {}\n    raw_exec = accred_stamps.get(\"approved_execution_probe_stamps\")\n    if isinstance(raw_exec, list):\n        for s in raw_exec:\n            if isinstance(s, str) and HEX_STAMP_RE.match(s):\n                sl = s.lower()\n                if sl not in BANNED_EXECUTION_PROBE_STAMPS:\n                    approved_exec.add(sl)\n    if stamp_l not in approved_exec:\n        return _inconclusive(\"old_probe_unverified\")\n    if not _probe_e9_at_commit(full_head, root):\n        return _inconclusive(\"old_probe_unverified\")\n",
        "    head_l = git_head.strip().lower()\n    for pref in REJECTED_PART_HEAD_PREFIXES:\n        if head_l.startswith(pref.lower()):\n            return _inconclusive(\"old_probe_unverified\")\n    try:\n        expected_stamp = f03_common.compute_probe_stamp_at_commit(git_head, repo_root=root)\n    except f03_common.StampSourceUnavailableError:\n        return _inconclusive(\"stamp_source_unavailable\")\n",
        "eval",
        ["test_r20_02_part_head_279597_short_inconclusive"],
        "quita rev-parse; prefijo corto 279597 no filtra",
        False,
        ["test_r20_02_part_head_279597_short_inconclusive"],
    ),
    (
        "M21a_admite_2ea0556_por_sello_captura",
        EV,
        "    frozen_for_stamp = _load_frozen_fixture() or {}\n    approved_exec = set()\n    accred_stamps = frozen_for_stamp.get(\"accreditation\") or {}\n    raw_exec = accred_stamps.get(\"approved_execution_probe_stamps\")\n    if isinstance(raw_exec, list):\n        for s in raw_exec:\n            if isinstance(s, str) and HEX_STAMP_RE.match(s):\n                sl = s.lower()\n                if sl not in BANNED_EXECUTION_PROBE_STAMPS:\n                    approved_exec.add(sl)\n    if stamp_l not in approved_exec:\n        return _inconclusive(\"old_probe_unverified\")\n    if not _probe_e9_at_commit(full_head, root):\n        return _inconclusive(\"old_probe_unverified\")\n",
        "    frozen_for_stamp = _load_frozen_fixture() or {}\n    approved = set()\n    for blob in (\n        (frozen_for_stamp.get(\"accreditation\") or {}),\n        (frozen_for_stamp.get(\"certifying_capture\") or {}),\n    ):\n        s = blob.get(\"certifying_probe_stamp\")\n        if isinstance(s, str) and HEX_STAMP_RE.match(s):\n            approved.add(s.lower())\n    if stamp_l not in approved and not _probe_e9_at_commit(full_head, root):\n        return _inconclusive(\"old_probe_unverified\")\n",
        "eval",
        ["test_r21_01_part_head_2ea0556_inconclusive"],
        "admite 2ea0556 porque el sello de captura esta en la lista",
        False,
        ["test_r21_01_part_head_2ea0556_inconclusive"],
    ),
    (
        "M21b_cotejo_sin_veredicto_global",
        COTEJO,
        "    if \"veredicto\" not in recert:\n        report[\"ok\"] = False\n        report[\"errores\"].append({\"err\": \"falta_veredicto_global\"})\n    elif recert.get(\"veredicto\") != \"PASA\":\n        report[\"ok\"] = False\n        report[\"errores\"].append({\"err\": \"veredicto_global\", \"got\": recert.get(\"veredicto\")})\n    if \"procedencia_fallos\" not in recert:\n        report[\"ok\"] = False\n        report[\"errores\"].append({\"err\": \"falta_procedencia_fallos\"})\n",
        "    if False:\n        report[\"ok\"] = False\n",
        "eval",
        ["test_r23_m21b_cotejo_inconcluso_con_procedencia_fallos"],
        "cotejo no exige veredicto global ni procedencia_fallos",
        False,
        ["test_r23_m21b_cotejo_inconcluso_con_procedencia_fallos"],
    ),
    (
        "M22a_sonda_umbral_080",
        FAKE,
        "        return 1.0 if yv <= SEA_CLASS_M else 0.0",
        "        return 1.0 if yv <= 0.80 else 0.0",
        "eval",
        ["test_r23_m22a_fake_partida_umbral_080_no_pasa"],
        "sea_b = y <= 0,80 en el fake",
        False,
        ["test_r23_m22a_fake_partida_umbral_080_no_pasa"],
    ),
    (
        "M22b_runner_rango_r7_eval_observado",
        QA / "s_mapa_run.py",
        "def png_luma_range(land, fixture):\n"
        "    \"\"\"Rango del PNG de partida: tierra observada, no el global_luma_range r7.\"\"\"\n"
        "    return s_mapa_eval.relief_luma_range(land)\n",
        "def png_luma_range(land, fixture):\n"
        "    luma_range = (fixture.get(\"certifying_capture\") or {}).get(\"global_luma_range\") or {}\n"
        "    return (float(luma_range[\"y_min_m\"]), float(luma_range[\"y_max_m\"])), None\n",
        "eval",
        ["test_r23_m22b_runner_png_luma_range_observed"],
        "runner usa rango r7; evaluador el observado",
        False,
        ["test_r23_m22b_runner_png_luma_range_observed"],
    ),
    (
        "M22c_eval_rango_r7_runner_observado",
        EV,
        "quantize_luma(yv, sb, y_min_obs, y_max_obs)",
        "quantize_luma(yv, sb, cy_min_f, cy_max_f)",
        "eval",
        ["test_r22_map01_observed_range_not_r7"],
        "evaluador usa rango r7; runner el observado",
        True,
        ["test_r22_map01_observed_range_not_r7"],
    ),
    (
        "M23a_e9_acepta_compuesto",
        EV,
        "    if seab is None or not _seab_body_ok(seab):\n        return False\n",
        "    if seab is None:\n        return False\n",
        "eval",
        ["test_r23_e9_structural_rejects_alt_compound_handles"],
        "E9 acepta condicion compuesta en SeaB",
        False,
        ["test_r23_e9_structural_rejects_alt_compound_handles"],
    ),
    (
        "M23b_eval_redondea_float32",
        EV,
        "            yv, yerr = normalize_height(rdict.get(\"y_m\"))\n"
        "            if yerr == \"height_outside_float32\":\n"
        "                return _inconclusive(\"height_outside_float32\")\n"
        "            if yv is None or not _is_finite_num(rdict.get(\"sea_b\")):\n"
        "                return _inconclusive(\"missing_grid_cell_values\")\n",
        "            yv = _finite_float32(rdict.get(\"y_m\"))\n"
        "            if yv is None or not _is_finite_num(rdict.get(\"sea_b\")):\n"
        "                if _is_finite_num(rdict.get(\"y_m\")):\n"
        "                    return _inconclusive(\"height_outside_float32\")\n"
        "                return _inconclusive(\"missing_grid_cell_values\")\n",
        "eval",
        ["test_r23_map01_roundtrip_non_float32_and_y_just_over_one"],
        "evaluador redondea altura a float32; 1.00000001+sea_b=1 pasa",
        False,
        ["test_r23_map01_roundtrip_non_float32_and_y_just_over_one"],
    ),
    (
        "M23c_acepta_rango_r7_procedencia",
        EV,
        "    elif not _same_num(provenance.get(\"y_min_m\"), y_min_obs, 1e-12) or not _same_num(\n"
        "        provenance.get(\"y_max_m\"), y_max_obs, 1e-12\n"
        "    ):\n"
        "        map01_ok = False\n"
        "        map01_detail = \"provenance_luma_range_mismatch\"\n",
        "    elif False:\n"
        "        map01_ok = False\n"
        "        map01_detail = \"provenance_luma_range_mismatch\"\n",
        "eval",
        ["test_r23_provenance_r7_range_fails_map01"],
        "acepta y_min/y_max r7 en la procedencia",
        False,
        ["test_r23_provenance_r7_range_fails_map01"],
    ),
    (
        "M24a_lista_blanca_admite_fuera",
        EV,
        "    if stamp_l not in approved_exec:\n        return _inconclusive(\"old_probe_unverified\")\n",
        "    if False and stamp_l not in approved_exec:\n        return _inconclusive(\"old_probe_unverified\")\n",
        "eval",
        ["test_r24_m24a_stamp_outside_whitelist"],
        "lista blanca admite un sello fuera de lista",
        False,
        ["test_r24_m24a_stamp_outside_whitelist"],
    ),
]


def main() -> int:
    orig = {p: p.read_bytes() for p in {EV, FAKE, PROBE, QA / "s_mapa_run.py", COTEJO}}
    ok = True
    try:
        for row in M:
            if len(row) == 8:
                mid, path, old, new, kind, names, why, all_occ = row
                expect = None
            else:
                mid, path, old, new, kind, names, why, all_occ, expect = row
            s = orig[path].decode("utf-8")
            n = s.count(old)
            if n < 1:
                print(f"!! {mid}: cadena ausente")
                ok = False
                continue
            if all_occ:
                path.write_bytes(s.replace(old, new).encode("utf-8"))
            else:
                path.write_bytes(s.replace(old, new, 1).encode("utf-8"))
            if kind == "eval":
                rc, out = run_eval(names)
            else:
                rc, out = run_impl(expect or names)
            fn = fail_names(out)
            syntax = "SyntaxError" in out or "ImportError" in out or "ModuleNotFoundError" in out
            kills = rc != 0 and not syntax and bool(fn)
            if expect:
                expect_ok = any(e in (x.split(" ")[0] for x in fn) for e in expect) or any(
                    any(e in x for x in fn) for e in expect
                )
            else:
                expect_ok = True
            print(f"== {mid}: {'MUERE' if kills else 'SOBREVIVE'} rc={rc} n={n} syntax={syntax}")
            print(f"   motivo: {why}")
            print(f"   tests: {fn or ['(rc!=0 sin FAIL parseado)']}")
            print(f"   esperado: {expect}")
            last = [l for l in out.splitlines() if l.startswith(("Ran", "OK", "FAILED"))]
            print(f"   {last}")
            if not kills or (expect and not expect_ok):
                ok = False
            path.write_bytes(orig[path])
    finally:
        for p, b in orig.items():
            p.write_bytes(b)
        print("restaurado", all(p.read_bytes() == orig[p] for p in orig))
    print("RESULTADO:", "TODOS_MUEREN" if ok else "ALGUNO_SOBREVIVE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
