"""Compara el coste del servidor (FPS y CPU) de la misma escena de S-perf en dos partidas.

Uso:
    python alcance_compara.py --a <run_a> --b <run_b> [--cpu-a a.csv] [--cpu-b b.csv] --out <dir>

Escribe ``alcance.json`` y ``alcance.md`` (castellano) en ``--out``.

Que se mide, por paso y por partida (ver docstring de s_perf_eval.py, apartado C):
- La tabla a 1 Hz de cada ventana sale del job ``perf_sampler``: los ``job_read``
  paginados del ``bridge.jsonl`` REAL se funden por ``seq_n`` (los helpers de
  s_perf_eval.py se reutilizan, no se modifican).
- FPS por intervalo = (frame_i - frame_{i-1}) / ((tick_ms_i - tick_ms_{i-1}) / 1000),
  con mediana, p5 y minimo sobre los intervalos validos.
- ms por frame = (dtsum_ms_fin - dtsum_ms_ini) / (frame_fin - frame_ini); su p95 se
  calcula por intervalo (dtsum_i - dtsum_{i-1}) / (frame_i - frame_{i-1}).
- CPU del servidor: solo las muestras del CSV que caen dentro de la ventana del paso.

Hora del host. El reloj del host en los datos es ``t_ms`` de ``samples/bridge.jsonl``
(y ``samples/scenario.jsonl``): milisegundos desde el arranque del arnes, el mismo
reloj que ``h_ms`` en ``step_<paso>_polls.jsonl``. Para llevarlo a UTC se ancla con
``started_utc`` del manifest (``gate_core.utc_now()``, truncado al segundo). El reloj
del juego (``tick_ms`` de las filas, ``now_ms``/``done_ms`` de los resultados) NO
sirve: no es hora del host. Como ``started_utc`` se escribe hasta 1 s antes de que
el bridge fije su ``t_ms = 0``, el mapeo puede adelantar hasta ~1 s; por eso se
descartan los primeros ``MARGEN_ANCLA_MS`` de la ventana y no se usa nunca la media
de toda la partida. Si falta ``started_utc`` o no se puede leer, la CPU sale como no
disponible con el motivo.

Ventana de un paso: desde el resultado (ACK) de ``perf_window_start`` hasta el ultimo
``job_read`` terminal (incluye el warmup del job, que es coste de ese paso). Las
ventanas de sonda (sin warmup, 1 fila: N1a/N1b) se descartan. Si un paso tiene varias
ventanas reales se elige la de mas filas (y, a igualdad, la ultima); el resto queda
listado en ``ventanas_descartadas``.

Codigos de salida: 0 todo comparable; 2 algun paso no comparable; 3 uso incorrecto o
ficheros ilegibles. Nunca se escribe NaN/Infinity en el JSON.
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

_QA_DIR = Path(__file__).resolve().parent
if str(_QA_DIR) not in sys.path:
    sys.path.insert(0, str(_QA_DIR))

import s_perf_eval as S  # noqa: E402

PASOS = ("base", "fixture", "inc1", "inc2")
MIN_FILAS = 55
# El ancla started_utc esta truncada al segundo y se toma antes de que el bridge fije
# t_ms = 0: el mapeo puede adelantar hasta ~1 s. 1200 ms cubre la truncacion y el
# hueco de codigo entre ambas llamadas.
MARGEN_ANCLA_MS = 1200.0
TERMINALES = ("done", "stopped", "failed", "expired")
SCHEMA = "alcance-compara/1"


class _DatoIlegible(Exception):
    """Fichero de entrada ausente, ilegible o con formato inesperado (codigo 3)."""


class _UsoIncorrecto(Exception):
    """Argumentos de linea de comandos invalidos (codigo 3)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse sale con 2; aqui el contrato pide 3
        raise _UsoIncorrecto(message)


# ---------------------------------------------------------------------------
# Lectura de datos
# ---------------------------------------------------------------------------


def _leer_json(path: Path, que: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise _DatoIlegible(f"{que}: no se puede leer {path}: {exc}") from exc
    except ValueError as exc:
        raise _DatoIlegible(f"{que}: JSON invalido en {path}: {exc}") from exc


def _leer_manifest(run_dir: Path) -> dict[str, Any]:
    if not run_dir.is_dir():
        raise _DatoIlegible(f"la partida {run_dir} no existe o no es un directorio")
    path = run_dir / "manifest.json"
    if not path.is_file():
        raise _DatoIlegible(f"falta {path}")
    man = _leer_json(path, "manifest")
    if not isinstance(man, dict):
        raise _DatoIlegible(f"el manifest {path} no es un objeto JSON")
    return man


def _git_head(man: dict[str, Any]) -> str | None:
    for key in ("harness", "identity"):
        body = man.get(key)
        if isinstance(body, dict) and isinstance(body.get("git_head"), str) and body["git_head"]:
            return body["git_head"]
    return None


def _firma_mods(man: dict[str, Any]) -> str | None:
    """Firma de mods del manifest: sha256 del PBO de QA que cargo la partida."""
    ident = man.get("identity")
    if isinstance(ident, dict):
        for key in ("pbo_sha256", "product_pbo_sha256"):
            val = ident.get(key)
            if isinstance(val, str) and val:
                return val
    return None


def _leer_bridge(run_dir: Path) -> list[Any]:
    path = run_dir / "samples" / "bridge.jsonl"
    if not path.is_file():
        raise _DatoIlegible(f"falta {path}")
    try:
        return S.f03_common.read_jsonl(path)
    except OSError as exc:
        raise _DatoIlegible(f"no se puede leer {path}: {exc}") from exc
    except ValueError as exc:
        raise _DatoIlegible(f"JSONL invalido en {path}: {exc}") from exc


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    val = float(val)
    return val if math.isfinite(val) else None


def _filas_del_job(recs: list[dict[str, Any]], job: str) -> tuple[list[dict[str, Any]], str, float | None]:
    """Funde las paginas de job_read del job por seq_n; devuelve (filas, terminal, fin_ms)."""
    por_seq: dict[int, dict[str, Any]] = {}
    estado = "running"
    fin_ms: float | None = None
    for rec in recs:
        if rec.get("verb") != "job_read":
            continue
        req, err = S._extract_request_payload(rec)
        if err is not None or req["str"].get("job") != job:
            continue
        env, err2 = S._extract_result_envelope(rec)
        if err2 is not None or env is None or env["status"] != "done":
            continue
        p_str = env["payload"]["str"]
        if p_str.get("job") not in (None, job):
            continue
        state = p_str.get("state", "running")
        if state in TERMINALES:
            estado = state
            fin = _num(rec.get("read_ms"))
            if fin is not None and (fin_ms is None or fin > fin_ms):
                fin_ms = fin
        for row in env["payload"]["rows"]:
            seq = S._int_page(row.get("seq_n"))
            if seq is None:
                continue
            por_seq.setdefault(seq, row)
    return [por_seq[k] for k in sorted(por_seq)], estado, fin_ms


def _recoger_ventanas(run_dir: Path) -> dict[str, Any]:
    recs, violaciones = S._merge_core_events(_leer_bridge(run_dir))
    avisos = list(violaciones)
    descartadas: list[dict[str, Any]] = []
    candidatas: dict[str, list[dict[str, Any]]] = {}
    for rec in recs:
        if rec.get("verb") != "perf_window_start":
            continue
        req, err_req = S._extract_request_payload(rec)
        env, err_res = S._extract_result_envelope(rec)
        if err_req is not None or err_res is not None or env is None:
            descartadas.append({"motivo": f"payload invalido: {err_req or err_res}", "op_id": rec.get("op_id")})
            continue
        if env["status"] != "done":
            descartadas.append(
                {"motivo": f"perf_window_start {env['status']} ({env['reason']})", "op_id": rec.get("op_id")}
            )
            continue
        p_str = env["payload"]["str"]
        step = S._normalize_step_id(str(p_str.get("step_id") or req["str"].get("step_id") or ""))
        if step not in PASOS:
            descartadas.append({"motivo": f"paso fuera de la comparacion: {step!r}", "op_id": rec.get("op_id")})
            continue
        if S._start_is_neg_probe({"payload": env["payload"], "req": req, "raw": rec}, step):
            descartadas.append({"motivo": "sonda negativa (sin warmup / 1 fila)", "op_id": rec.get("op_id")})
            continue
        job = p_str.get("job")
        if not isinstance(job, str) or not job:
            descartadas.append({"motivo": "ventana sin job", "op_id": rec.get("op_id")})
            continue
        filas, terminal, fin_ms = _filas_del_job(recs, job)
        inicio = _num(rec.get("read_ms"))
        if inicio is None:
            descartadas.append({"motivo": "ventana sin hora de host en el ACK", "op_id": rec.get("op_id")})
            continue
        candidatas.setdefault(step, []).append(
            {
                "paso": step,
                "job": job,
                "op_id": rec.get("op_id"),
                "issued_ms": _num(rec.get("issued_ms")),
                "inicio_ms": inicio,
                "fin_ms": fin_ms if fin_ms is not None else inicio,
                "terminal": terminal,
                "filas": len(filas),
                "rows": filas,
            }
        )
    elegidas: dict[str, dict[str, Any]] = {}
    for step, lista in candidatas.items():
        # Mas filas y, a igualdad, la ultima ventana arrancada.
        lista.sort(key=lambda w: (w["filas"], w["issued_ms"] or 0.0))
        elegidas[step] = lista[-1]
        for otra in lista[:-1]:
            descartadas.append(
                {"motivo": f"ventana repetida del paso {step} (job {otra['job']})", "op_id": otra.get("op_id")}
            )
    return {"pasos": elegidas, "descartadas": descartadas, "avisos": avisos, "bridge": recs}


# ---------------------------------------------------------------------------
# Metricas
# ---------------------------------------------------------------------------


def _percentil(valores: list[float], q: float) -> float | None:
    if not valores:
        return None
    v = sorted(float(x) for x in valores)
    if len(v) == 1:
        return v[0]
    k = (len(v) - 1) * q
    f = int(math.floor(k))
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def _red(x: float | None, nd: int) -> float | None:
    if x is None or not math.isfinite(float(x)):
        return None
    return round(float(x), nd)


def _metricas_ventana(win: dict[str, Any]) -> dict[str, Any]:
    rows = win["rows"]
    out: dict[str, Any] = {
        "filas": len(rows),
        "filas_validas": 0,
        "fps": {"mediana": None, "p5": None, "min": None},
        "ms_frame": {"medio": None, "p95": None},
        "ventana": {
            "job": win["job"],
            "inicio_ms_host": _red(win["inicio_ms"], 3),
            "fin_ms_host": _red(win["fin_ms"], 3),
            "terminal": win["terminal"],
        },
        "motivos": [],
    }
    fps: list[float] = []
    ratios: list[float] = []
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1], rows[i]
        frame0, frame1 = _num(prev.get("frame")), _num(cur.get("frame"))
        tick0, tick1 = _num(prev.get("tick_ms")), _num(cur.get("tick_ms"))
        if frame0 is None or frame1 is None or tick0 is None or tick1 is None:
            continue
        dt = tick1 - tick0
        df = frame1 - frame0
        if dt <= 0.0 or df < 0.0:
            continue
        fps.append(df / (dt / 1000.0))
        d0, d1 = _num(prev.get("dtsum_ms")), _num(cur.get("dtsum_ms"))
        if d0 is not None and d1 is not None and df > 0.0:
            dd = d1 - d0
            if dd > 0.0:
                ratios.append(dd / df)
    out["filas_validas"] = len(fps)
    if fps:
        out["fps"] = {
            "mediana": _red(statistics.median(fps), 3),
            "p5": _red(_percentil(fps, 0.05), 3),
            "min": _red(min(fps), 3),
        }
    else:
        out["motivos"].append("sin intervalos validos para FPS")
    if len(rows) >= 2:
        f0, f1 = _num(rows[0].get("frame")), _num(rows[-1].get("frame"))
        d0, d1 = _num(rows[0].get("dtsum_ms")), _num(rows[-1].get("dtsum_ms"))
        if f0 is not None and f1 is not None and d0 is not None and d1 is not None and f1 > f0 and d1 > d0:
            out["ms_frame"]["medio"] = _red((d1 - d0) / (f1 - f0), 4)
        else:
            out["motivos"].append("sin delta positivo de dtsum_ms/frame para el tiempo medio por frame")
    if ratios:
        out["ms_frame"]["p95"] = _red(_percentil(ratios, 0.95), 4)
    else:
        out["motivos"].append("sin intervalos validos para el p95 de ms por frame")
    return out


# ---------------------------------------------------------------------------
# CPU del servidor
# ---------------------------------------------------------------------------


def _iso_utc(ms: float) -> str:
    return (
        _dt.datetime.fromtimestamp(ms / 1000.0, _dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _leer_cpu_csv(path: Path) -> list[dict[str, float]]:
    if not path.is_file():
        raise _DatoIlegible(f"CSV de CPU inexistente: {path}")
    muestras: list[dict[str, float]] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            campos = set(reader.fieldnames or [])
            faltan = [c for c in ("epoch_ms", "cpu_pct") if c not in campos]
            if faltan:
                raise _DatoIlegible(f"CSV de CPU {path} sin columnas {faltan!r} (cabecera: {sorted(campos)!r})")
            for fila in reader:
                epoch = _num(_float_o_none(fila.get("epoch_ms")))
                pct = _num(_float_o_none(fila.get("cpu_pct")))
                if epoch is None or pct is None:
                    continue
                muestras.append({"epoch_ms": epoch, "cpu_pct": pct})
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        raise _DatoIlegible(f"no se puede leer {path}: {exc}") from exc
    muestras.sort(key=lambda m: m["epoch_ms"])
    return muestras


def _float_o_none(val: Any) -> float | None:
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return None


def _ancla_host_utc(man: dict[str, Any]) -> tuple[int | None, str | None]:
    raw = man.get("started_utc")
    if not isinstance(raw, str) or not raw.strip():
        return None, "manifest sin started_utc: no se puede alinear la CPU en hora del host"
    try:
        dt = _dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None, f"started_utc no parseable ({raw!r}): CPU no disponible"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return int(round(dt.timestamp() * 1000.0)), None


def _cpu_de_paso(
    muestras: list[dict[str, float]] | None,
    man: dict[str, Any],
    win: dict[str, Any] | None,
    csv_path: Path | None,
) -> dict[str, Any]:
    base = {"disponible": False, "motivo": "", "muestras": 0, "media": None, "p95": None, "desde_utc": None, "hasta_utc": None}
    if win is None:
        base["motivo"] = "sin ventana del paso: no se puede acotar la CPU"
        return base
    if csv_path is None or muestras is None:
        base["motivo"] = "sin CSV de CPU para esta partida"
        return base
    h0, motivo = _ancla_host_utc(man)
    if h0 is None:
        base["motivo"] = motivo or "sin ancla de hora del host"
        return base
    desde = h0 + float(win["inicio_ms"]) + MARGEN_ANCLA_MS
    hasta = h0 + float(win["fin_ms"])
    dentro = [m["cpu_pct"] for m in muestras if desde <= m["epoch_ms"] <= hasta]
    base["desde_utc"] = _iso_utc(desde)
    base["hasta_utc"] = _iso_utc(hasta)
    if not dentro:
        base["motivo"] = f"sin muestras de CPU dentro de la ventana [{base['desde_utc']}, {base['hasta_utc']}]"
        return base
    base["disponible"] = True
    base["muestras"] = len(dentro)
    base["media"] = _red(statistics.fmean(dentro), 2)
    base["p95"] = _red(_percentil(dentro, 0.95), 2)
    return base


# ---------------------------------------------------------------------------
# Comparacion
# ---------------------------------------------------------------------------


def _diferencia(a: float | None, b: float | None, nd: int) -> dict[str, float | None]:
    if a is None or b is None:
        return {"abs": None, "pct": None}
    delta = float(b) - float(a)
    pct = None if float(a) == 0.0 else (delta / float(a)) * 100.0
    return {"abs": _red(delta, nd), "pct": _red(pct, 2)}


def _metricas_por_paso(run_dir: Path, man: dict[str, Any], csv_path: Path | None,
                       muestras: list[dict[str, float]] | None) -> dict[str, Any]:
    ventanas = _recoger_ventanas(run_dir)
    pasos: dict[str, Any] = {}
    for step in PASOS:
        win = ventanas["pasos"].get(step)
        if win is None:
            pasos[step] = None
            continue
        met = _metricas_ventana(win)
        met["cpu"] = _cpu_de_paso(muestras, man, win, csv_path)
        pasos[step] = met
    return {"pasos": pasos, "descartadas": ventanas["descartadas"], "avisos": ventanas["avisos"]}


def _motivos_no_comparable(step: str, a_met: dict[str, Any] | None, b_met: dict[str, Any] | None,
                           man_a: dict[str, Any], man_b: dict[str, Any]) -> list[str]:
    motivos: list[str] = []
    if a_met is None:
        motivos.append(f"falta el paso {step!r} en A")
    if b_met is None:
        motivos.append(f"falta el paso {step!r} en B")
    for etiqueta, met in (("A", a_met), ("B", b_met)):
        if met is None:
            continue
        if met["ventana"]["terminal"] != "done":
            motivos.append(f"ventana no terminada en {etiqueta} (terminal={met['ventana']['terminal']})")
        if met["filas"] < MIN_FILAS:
            motivos.append(f"ventana de {etiqueta} con {met['filas']} filas < {MIN_FILAS}")
    gh_a, gh_b = _git_head(man_a), _git_head(man_b)
    if not gh_a or not gh_b:
        motivos.append("git_head no verificable en algun manifest")
    elif gh_a != gh_b:
        motivos.append(f"git_head distinto (A={gh_a[:12]}, B={gh_b[:12]})")
    firma_a, firma_b = _firma_mods(man_a), _firma_mods(man_b)
    if not firma_a or not firma_b:
        motivos.append("firma de mods no verificable en algun manifest")
    elif firma_a != firma_b:
        motivos.append(f"firma de mods distinta (A={firma_a[:12]}, B={firma_b[:12]})")
    return motivos


def _comparar(a_met: dict[str, Any] | None, b_met: dict[str, Any] | None, motivos: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"estado": "comparable" if not motivos else "no_comparable", "motivo": "; ".join(motivos)}
    campos = (
        ("fps_mediana", 3),
        ("fps_p5", 3),
        ("fps_min", 3),
        ("ms_frame_medio", 4),
        ("ms_frame_p95", 4),
        ("cpu_media", 2),
        ("cpu_p95", 2),
    )
    dif: dict[str, Any] = {}
    for nombre, nd in campos:
        if nombre.startswith("cpu_"):
            av = a_met["cpu"].get("media" if nombre == "cpu_media" else "p95") if a_met else None
            bv = b_met["cpu"].get("media" if nombre == "cpu_media" else "p95") if b_met else None
        elif nombre.startswith("fps_"):
            av = a_met["fps"].get(nombre[4:]) if a_met else None
            bv = b_met["fps"].get(nombre[4:]) if b_met else None
        else:
            clave = nombre[len("ms_frame_"):]
            av = a_met["ms_frame"].get(clave) if a_met else None
            bv = b_met["ms_frame"].get(clave) if b_met else None
        dif[nombre] = _diferencia(av, bv, nd)
    out["diferencia"] = dif
    return out


# ---------------------------------------------------------------------------
# Salidas
# ---------------------------------------------------------------------------


def _fmt(val: Any, nd: int) -> str:
    if val is None:
        return "no disponible"
    return f"{float(val):.{nd}f}"


def _md(resultado: dict[str, Any]) -> str:
    a, b = resultado["a"], resultado["b"]
    lineas = [
        "# Coste del servidor: comparacion de dos partidas de S-perf",
        "",
        f"- A: `{a['ruta']}`",
        f"- B: `{b['ruta']}`",
        f"- git_head A: `{a['git_head']}` / B: `{b['git_head']}`",
        f"- Firma de mods A: `{a['firma_mods']}` / B: `{b['firma_mods']}`",
        f"- Ventana temporal A: {a['started_utc']} .. {a['ended_utc']}",
        f"- Ventana temporal B: {b['started_utc']} .. {b['ended_utc']}",
        "",
        "Hora del host: campo `t_ms` de `samples/bridge.jsonl` (ms desde el arranque del arnes, "
        "el mismo reloj que `h_ms` de los polls), anclado a UTC con `started_utc` del manifest. "
        f"La CPU solo cuenta muestras dentro de la ventana del paso con {int(MARGEN_ANCLA_MS)} ms de "
        "margen al inicio por la truncacion al segundo del ancla.",
        "",
        "FPS por intervalo = (frame - frame anterior) / ((tick_ms - tick_ms anterior) / 1000). "
        "ms por frame medio = (dtsum_ms final - inicial) / (frame final - inicial); su p95 es por intervalo.",
        "",
    ]
    for step in PASOS:
        comp = resultado["comparacion"][step]
        lineas.append(f"## Paso {step}")
        lineas.append("")
        if comp["estado"] != "comparable":
            lineas.append(f"ESTADO: no comparable. Motivo: {comp['motivo']}")
            lineas.append("")
        am = a["pasos"].get(step)
        bm = b["pasos"].get(step)
        if am is None or bm is None:
            lineas.append("No hay metricas de los dos lados para este paso.")
            lineas.append("")
            continue

        def celda_cpu(met: dict[str, Any], clave: str) -> str:
            cpu = met["cpu"]
            if not cpu["disponible"]:
                return f"no disponible ({cpu['motivo']})"
            return _fmt(cpu[clave], 2)

        filas = [
            ("Filas de la ventana", f"{am['filas']}", f"{bm['filas']}", "", ""),
            ("Intervalos validos", f"{am['filas_validas']}", f"{bm['filas_validas']}", "", ""),
            ("FPS mediana", _fmt(am["fps"]["mediana"], 3), _fmt(bm["fps"]["mediana"], 3),
             _fmt(comp["diferencia"]["fps_mediana"]["abs"], 3), _fmt(comp["diferencia"]["fps_mediana"]["pct"], 2)),
            ("FPS p5", _fmt(am["fps"]["p5"], 3), _fmt(bm["fps"]["p5"], 3),
             _fmt(comp["diferencia"]["fps_p5"]["abs"], 3), _fmt(comp["diferencia"]["fps_p5"]["pct"], 2)),
            ("FPS minimo", _fmt(am["fps"]["min"], 3), _fmt(bm["fps"]["min"], 3),
             _fmt(comp["diferencia"]["fps_min"]["abs"], 3), _fmt(comp["diferencia"]["fps_min"]["pct"], 2)),
            ("ms por frame medio", _fmt(am["ms_frame"]["medio"], 4), _fmt(bm["ms_frame"]["medio"], 4),
             _fmt(comp["diferencia"]["ms_frame_medio"]["abs"], 4), _fmt(comp["diferencia"]["ms_frame_medio"]["pct"], 2)),
            ("ms por frame p95", _fmt(am["ms_frame"]["p95"], 4), _fmt(bm["ms_frame"]["p95"], 4),
             _fmt(comp["diferencia"]["ms_frame_p95"]["abs"], 4), _fmt(comp["diferencia"]["ms_frame_p95"]["pct"], 2)),
            ("CPU media %", celda_cpu(am, "media"), celda_cpu(bm, "media"),
             _fmt(comp["diferencia"]["cpu_media"]["abs"], 2), _fmt(comp["diferencia"]["cpu_media"]["pct"], 2)),
            ("CPU p95 %", celda_cpu(am, "p95"), celda_cpu(bm, "p95"),
             _fmt(comp["diferencia"]["cpu_p95"]["abs"], 2), _fmt(comp["diferencia"]["cpu_p95"]["pct"], 2)),
        ]
        lineas.append("| Metrica | A | B | B - A | B - A % |")
        lineas.append("| --- | --- | --- | --- | --- |")
        for fila in filas:
            lineas.append("| " + " | ".join(fila) + " |")
        cpus = [am["cpu"], bm["cpu"]]
        notas = [f"{etq}: {cpu['motivo']}" for etq, cpu in zip(("CPU A", "CPU B"), cpus) if not cpu["disponible"] and cpu["motivo"]]
        if notas:
            lineas.append("")
            lineas.append("Notas de CPU: " + "; ".join(notas) + ".")
        lineas.append("")
    descartadas = [d for d in resultado["descartadas"] if d.get("motivo")]
    if descartadas:
        lineas.append("## Ventanas descartadas")
        lineas.append("")
        for d in descartadas:
            lineas.append(f"- {d['motivo']}")
        lineas.append("")
    if resultado["avisos"]:
        lineas.append("## Avisos del bridge")
        lineas.append("")
        for aviso in resultado["avisos"][:20]:
            lineas.append(f"- {aviso}")
        lineas.append("")
    return "\n".join(lineas) + "\n"


def _sanitizar(obj: Any) -> Any:
    """Deja solo valores JSON finitos; cualquier float no finito se convierte en None."""
    if isinstance(obj, dict):
        return {str(k): _sanitizar(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitizar(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


# ---------------------------------------------------------------------------
# Entrada
# ---------------------------------------------------------------------------


def _construir_parser() -> _Parser:
    p = _Parser(prog="alcance_compara.py", description="Compara FPS y CPU del servidor entre dos partidas de S-perf.")
    p.add_argument("--a", required=True, help="directorio de la partida A (con manifest.json y samples/)")
    p.add_argument("--b", required=True, help="directorio de la partida B")
    p.add_argument("--cpu-a", default=None, help="CSV de CPU del servidor de A (utc_iso,epoch_ms,cpu_s,cpu_pct,mem_mb)")
    p.add_argument("--cpu-b", default=None, help="CSV de CPU del servidor de B")
    p.add_argument("--out", required=True, help="directorio donde escribir alcance.json y alcance.md")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = _construir_parser().parse_args(argv)
    except _UsoIncorrecto as exc:
        print(f"error de uso: {exc}", file=sys.stderr)
        return 3
    except SystemExit as exc:  # --help
        return int(exc.code or 0)

    run_a, run_b = Path(args.a), Path(args.b)
    out_dir = Path(args.out)
    try:
        man_a = _leer_manifest(run_a)
        man_b = _leer_manifest(run_b)
        cpu_a_path = Path(args.cpu_a) if args.cpu_a else None
        cpu_b_path = Path(args.cpu_b) if args.cpu_b else None
        muestras_a = _leer_cpu_csv(cpu_a_path) if cpu_a_path else None
        muestras_b = _leer_cpu_csv(cpu_b_path) if cpu_b_path else None
        lado_a = _metricas_por_paso(run_a, man_a, cpu_a_path, muestras_a)
        lado_b = _metricas_por_paso(run_b, man_b, cpu_b_path, muestras_b)
    except _DatoIlegible as exc:
        print(f"error de datos: {exc}", file=sys.stderr)
        return 3

    comparacion: dict[str, Any] = {}
    algun_no_comparable = False
    for step in PASOS:
        a_met, b_met = lado_a["pasos"].get(step), lado_b["pasos"].get(step)
        motivos = _motivos_no_comparable(step, a_met, b_met, man_a, man_b)
        comp = _comparar(a_met, b_met, motivos)
        if comp["estado"] != "comparable":
            algun_no_comparable = True
        comparacion[step] = comp

    resultado = {
        "schema": SCHEMA,
        "pasos": list(PASOS),
        "a": {
            "ruta": str(run_a),
            "git_head": _git_head(man_a),
            "firma_mods": _firma_mods(man_a),
            "started_utc": man_a.get("started_utc"),
            "ended_utc": man_a.get("ended_utc"),
            "pasos": lado_a["pasos"],
        },
        "b": {
            "ruta": str(run_b),
            "git_head": _git_head(man_b),
            "firma_mods": _firma_mods(man_b),
            "started_utc": man_b.get("started_utc"),
            "ended_utc": man_b.get("ended_utc"),
            "pasos": lado_b["pasos"],
        },
        "comparacion": comparacion,
        "descartadas": lado_a["descartadas"] + lado_b["descartadas"],
        "avisos": lado_a["avisos"] + lado_b["avisos"],
        "exit_code": 2 if algun_no_comparable else 0,
    }

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        texto_json = json.dumps(_sanitizar(resultado), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        (out_dir / "alcance.json").write_text(texto_json, encoding="utf-8")
        (out_dir / "alcance.md").write_text(_md(resultado), encoding="utf-8")
    except OSError as exc:
        print(f"error de escritura: {exc}", file=sys.stderr)
        return 3

    resumen = "comparable" if not algun_no_comparable else "hay pasos no comparables"
    print(f"alcance: {resumen}; escrito {out_dir / 'alcance.json'} y {out_dir / 'alcance.md'}")
    return 2 if algun_no_comparable else 0


if __name__ == "__main__":
    raise SystemExit(main())
