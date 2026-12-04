"""Evaluador puro y ciego de S-tiempo (brief §5, F0.3-0 §5.2, §6.1(12), Arbitraje N21-N22).

Contrato de orden y solicitudes que las rondas 4 a 9 hacen explicito (el runner y la sonda lo tienen que cumplir):

- Cada ``env_set`` de escenario se encola con la solicitud del brief: ``baseline_init``, ``preset_a`` (dos veces),
  ``preset_b`` y ``partial_fog`` de la fixture (§7), y las seis de S4 (§4 S4a-S4c). Se comparan en forma efectiva: si
  faltan, ``interp_s`` y ``min_dur_s`` valen 0.0 y ``ft_min_s``/``ft_max_s`` 60.0/120.0; ``time_mult``, la fecha y los
  fenomenos no tienen defecto. La receta que publica ENV-02 sale de la solicitud de ``preset_a_set``.
- Desde ``s0_set``, todo ``env_set`` encolado al server tiene su fila ``backend_gate`` aceptada (brief §4: todas las
  solicitudes de la corrida pasan por ``submit_env_set``); antes de S0 se admite (el gancho de ensuciado de los e2e).
- Las lecturas que tienen que converger son la lectura de cierre de ``poll_env_converged``: la primera con
  ``conv_b == 1.0`` o la primera sin converger con ``tick_ms - set_tick_ms >= 1000.0``. No converger es fail. La
  lectura de divergencia de S4 es la primera de su ventana; si declara ``conv_b == 1.0`` es fail (Ronda 5, C5).
- ``s1_end_read`` se encola despues de un ``job_read`` que ya ve terminal el trabajo de ``env_watch_start``.
- Ancla del contador: en ``retail``/``diag`` el runner toma una ``env_read`` antes de ``s0_set`` en toda parte, porque
  el servidor es el mismo para todas las partes y ``env_set_count_n`` llega de las anteriores. Es contrato desde la
  enmienda del orquestador del 2026-11-17: brief §4 S0, «Ancla del contador (enmienda del orquestador, 2026-11-17)», y
  su seccion final, «Enmienda del orquestador (2026-11-17): ancla del contador antes de S0». Sin ella ENV-04 sale
  missing (``env_set_count_unanchored_before_s0``, INCONCLUSO), nunca fail por faltar. En ``offline`` no hace falta.
- Convergencia (Ronda 5, C1, C2 y S1 de Sol): una observacion sin converger en el frame F (un resultado
  ``env_set``/``env_read`` con ``conv_b == 0.0``, o una fila INIT o EVENT anterior a CONV) obliga a que toda
  convergencia declarada en la misma ventana (``conv_frame``/``conv_tick_ms`` de un resultado, o la fila CONV) caiga en
  un frame estrictamente posterior a F y en un ``tick_ms`` no anterior al de la observacion, en cualquier orden: el
  nucleo corre el ``OnTick`` de las extensiones antes de las ordenes del frame (``DSBX_QA_Probe.c:1062``, ``:1076-1081``
  y ``:1124``; ``fake_peer.py:663-667``) y la convergencia se detecta en el frame del ``env_set`` o en los posteriores
  (brief §3.2(6)). Un ``env_set`` que declara convergencia la declara en su propio frame. La fila ``seq_n == 0`` es la
  observacion de ``preset_a_set`` (brief §3.2 watch(2)): CONV si y solo si el resultado publica ``conv_b == 1.0``, su
  frame, su tick, ``dtsum_ms == 0.0`` y sus lecturas. Las filas no retroceden en ``frame``, ``tick_ms`` ni ``dtsum_ms``.
  La excepcion es una fila EVENT del frame de CONV con sus mismas lecturas, que no es una observacion sin converger.
- Convergencia (Ronda 6): toda declaracion de convergencia cumple el predicado de §3.2(6) (brief:88) con las lecturas
  del frame que la declara: el ``env_set`` con ``conv_b == 1.0``, la ``env_read`` con ``conv_frame == frame`` y la fila
  CONV tienen ``|X_actual - X_forecast| <= 0.01`` en los tres fenomenos (actual frente a forecast, sin sustituir uno por
  otro), ``weather_frozen_b == 1.0`` y ``mission_weather_b == 0.0`` (Sol 1 = Claude 2). Una vez observada, los sellos
  ``conv_tick_ms``, ``conv_dtsum_ms`` y ``conv_frame`` son los mismos en todo resultado hasta el siguiente ``env_set``
  aplicado (Sol 2). ``conv_b``, ``weather_frozen_b`` y ``mission_weather_b`` valen 0.0 o 1.0 en todo resultado, y los
  ``_b`` de las filas tambien; todo ``conv_b`` distinto de 1.0 es una observacion sin converger (Claude 3).
- Cobertura frente al contador independiente (Ronda 5, C3; arbitraje N21): el avance de ``frame`` de las filas entre
  CONV y FINAL va al menos a la mitad del ritmo del contador entre ``preset_a_set`` y ``s1_end_read``; si no, missing.
  En ``retail``/``diag`` cada ``job_read`` hecho con el trabajo en ``running`` ancla las filas a su ``frame_done``: las
  ``rows_total_n`` que ve son de frames ``<= frame_done``, la siguiente de un frame posterior, y no cambian despues.
  Ronda 6 (Claude 1): esos ``job_read`` son obligatorios en partida (brief §4 S1, :110, la pagina 0 cada 5000 ms
  mientras el trabajo corre): cada rodaja, de CONV al primer corte y entre cortes consecutivos, tiene al menos uno por
  el ``frame_done`` de su sobre; si falta, ENV-02 sale missing, nunca pass. ``sim_run_ms`` y ``sim_dt_ms`` son solo de
  ``offline`` (brief §3.1). Ronda 7 (Sol BLOQ 1 = MEN de Claude, atk31): la cadencia es de reloj, no por rodaja. El
  runner encola la consulta cada 5000 ms por plazo fijo (no 5000 ms despues de recibir la anterior), en su reloj, que
  es el del bridge. Ronda 8 (Sol 1, Sol 2 y N1): la cadencia se mide donde la fija el runner, en los ``t_ms`` de los
  encolados (_watch_job_read_cadence), no en el tick ni en los frames del peer. Desde el resultado de
  ``env_watch_start``, pasando por cada consulta en running, hasta la primera que ve el trabajo terminado, ningun hueco
  entre encolados pasa de 5000 ms y una tolerancia fija de encolado (1000 ms); si no, falta una consulta y ENV-02 sale
  missing, nunca pass. Una rodaja sin consulta dentro solo queda cubierta si la consulta anterior a ella y la siguiente
  de esa secuencia (la terminal, para la rodaja que acaba en FINAL) cumplen ese hueco. Ronda 9 (Sol 3 y Sol 4): solo
  cuentan las consultas de la pagina 0 (pedida y publicada); cada vencimiento, a 5000 ms de la primera consulta en
  running, que llega en el primer vencimiento desde el resultado de env_watch_start, tiene su consulta encolada a 1000
  ms o menos (la tolerancia va por vencimiento y no se acumula, _cadence_deadline_detail); y si ninguna consulta se
  proceso antes de una rodaja, su extremo inicial es ese resultado de env_watch_start.
- Identidad de cada respuesta de ``job_read`` (Ronda 8, Sol 3 y Sol 6): una respuesta, en running o terminal, solo
  acredita si su ``read.str.job`` es el trabajo que pidio la orden (``DSBX_QA_Probe.c:1571-1576``). Ausente o ajena, no
  cuenta como consulta de la cadencia ni como la consulta que ve el trabajo terminado antes de ``s1_end_read``, y con
  una respuesta asi ENV-02 (y ENV-01, si es una pagina terminal) sale missing, nunca pass. Sus filas siguen pudiendo
  contradecir las del trabajo: fail. Ronda 9 (Sol 2): el trabajo es el que crea la orden de ``env_watch_start``, con su
  ``op_id`` (brief :90, ``StartJob(this, op.op_id, ...)``); si el resultado del arranque publica otro ``job`` o ninguno,
  ENV-01 y ENV-02 salen missing (``watch_job_not_its_op_id``), aunque todo lo demas sea coherente con ese otro job.
- Paginas terminales (Ronda 9, MEN 6 de Sol): en partida, cada pagina terminal que acredita se procesa en el frame de
  FINAL o despues y, si publica ``end_tick_ms``, publica el mismo que las demas y el de FINAL (50 ms de holgura).
- Cobertura y fallos (Ronda 6, punto 6): en ENV-01 y ENV-02 una falta de cobertura (missing) no tapa un fail posterior;
  se anota y se siguen mirando las reglas de fail, y solo si no hay ninguna sale missing. Ronda 7 (punto 2): en ENV-04
  tambien, con cualquier falta (lecturas de S2, ordenes de escenario sin op_id o sin resultado, el ancla del contador).
  Ronda 8 (Sol 5): una lectura de S2 a medias (sin resultado, solo etiqueta) solo salta las reglas que la usan; su
  encolado y la otra lectura siguen acotando los rechazos y las ordenes de S2 (cada limite con su propia evidencia).
- Trazas cortadas (Ronda 8, Sol 4; E1 y el contrato de transporte): una corrida que acaba en un ``lost`` o en un corte
  del peer o del runner deja un prefijo de la traza. Lo que no llego a ocurrir es missing, nunca fail por su ausencia:
  los recuentos de rechazos de S2 solo se exigen completos si la traza paso de S2 (post encolado u otro env_set tras
  ``a_clean_set``); el de aceptaciones, si se encolo la ultima orden de S4; y una aceptacion sin su encolado es fail
  solo si despues hay mas filas de la compuerta o mas encolados al server (si no, es el corte: ``issue_one`` lanza
  ``peer slot busy`` entre la compuerta y el encolado). Uno de mas es fail siempre. Ronda 9 (Sol 1): tambien en S1, un
  ``env_watch_start`` sin resultado y un prefijo de paginas terminales con la corrida cortada en el drenaje son missing
  (``_collect_watch_pages``); un drenaje incompleto tras el que el escenario siguio sigue siendo fail. Ronda 9 (MEN 5 de
  Sol): con una sola lectura de S2 encolada antes de los rechazos (pre, sin post), su resultado sigue acotando los
  rechazos por abajo y un ``env_set`` encolado o entregado antes de un rechazo posterior es una orden durante S2.
- S3 (Ronda 6, MEN 3 de Sol): el avance antes de ``partial_fog`` se mide desde ``b_set`` (``partial_read.tick_ms -
  b_set.set_tick_ms >= 120000`` y fecha ``>= 14:32``, brief §4 S3 y §5 ENV-03(c)), no desde ``b_read``.
- Sobre del nucleo (Ronda 5, C4): en ``retail``/``diag`` todo resultado ``env_set``/``env_read`` publica ``tick_ms`` a
  50 ms o menos de ``done_ms`` y ``frame == frame_done``: el nucleo los toma en el mismo frame (``DSBX_QA_Probe.c:356-358``
  y ``:1758-1759``) y ``frame`` es el ``m_Frame`` de la sonda (F0.3-0 §2.1). En ``offline`` no se comparan (D3).
- En ``offline`` el reloj del mundo del payload avanza tambien con el ``on_tick`` real que ``fake_peer`` llama en cada
  frame (``fake_peer.py:663-667``), no solo con ``sim_run_ms``/``sim_dt_ms``: ENV-04 exige ``pre.tick_ms < post.tick_ms``
  y ``pre.dtsum_ms < post.dtsum_ms`` entre las lecturas de S2 (Ronda 5, C7).

Esquema exacto de las evidencias en ``part_dir / "samples"`` que la implementacion debe producir:

1. ``samples/bridge.jsonl`` (eventos JSONL emitidos por ``QABridge``):
   - ``hello`` (HTTP 200): ``peer`` en ``{"server", "client"}``, ``proto == "qa0"``,
     ``build == manifest["build"]``, ``probe_ver == "dsbx-qa1+" + expected_stamp``.
   - ``enq``, ``poll``, ``deliver``, ``result`` (HTTP 200 con ``body_len <= wire.WIRE_CAP``),
     ``lost``, ``expire`` y ``wire_cap_exceeded``.
   - Resultados de ``env_set`` y ``env_read`` (instantaneos en ``server``, ``status == "done"``,
     ``read.has == ["payload"]``, ``rows == 0``, ``sk == []``, ``ncol == []``, ``scol == []``):
     devuelven siempre las **24 claves escalares numericas** exactas en ``read.nk`` / ``read.nv``:
       * ``year_n``, ``month_n``, ``day_n``, ``hour_n``, ``minute_n`` (float entero exacto,
         unidad conteo ``_n``): fecha y hora del mundo leidas en ese frame con
         ``g_Game.GetWorld().GetDate(y, mo, d, h, mi)`` tras aplicar ``world.SetDate(...)``.
       * ``applied_time_mult`` (float, factor ``(0.0, 64.0]``): ultimo factor aplicado por la
         extension mediante ``g_Game.GetWorld().SetTimeMultiplier(time_mult)`` (``0.0`` antes
         del primero).
       * ``overcast_actual``, ``fog_actual``, ``rain_actual`` (float en ``[0.0, 1.0]``, fraccion):
         lecturas crudas de ``g_Game.GetWeather().GetOvercast().GetActual()``,
         ``GetFog().GetActual()`` y ``GetRain().GetActual()``.
       * ``overcast_forecast``, ``fog_forecast``, ``rain_forecast`` (float en ``[0.0, 1.0]``,
         fraccion): lecturas crudas de ``GetOvercast().GetForecast()``, ``GetFog().GetForecast()``
         y ``GetRain().GetForecast()``.
       * ``weather_frozen_b``, ``mission_weather_b`` (float booleano ``_b`` en ``{0.0, 1.0}``):
         lecturas de ``weather.GetWeatherUpdateFrozen()`` (tras ``SetWeatherUpdateFreeze(true)``)
         y ``weather.GetMissionWeather()`` (tras ``MissionWeather(false)``).
       * ``env_set_count_n`` (float entero exacto, conteo ``_n``): contador acumulado de ordenes
         ``env_set`` validas aplicadas en el servidor. Ronda 3 (R1.6): cada ``env_set`` aplicado lo sube
         en exactamente 1 y cada ``env_read`` publica el del ultimo aplicado, con su ``set_tick_ms``; en
         ``offline`` parte de 0 con los peers de cada parte y en partida se ancla en la primera lectura.
       * ``tick_ms``, ``dtsum_ms``, ``frame`` (float, ``_ms`` y conteo de frame): reloj de pared
         del peer ``g_Game.GetTickTime() * 1000.0``, integracion ``Sigma(timeslice) * 1000.0`` de
         la sonda y contador ``m_Frame`` del motor en la sonda.
       * ``set_tick_ms``, ``date_set_tick_ms`` (float, ``_ms``): ``tick_ms`` del ultimo ``env_set``
         valido y del ultimo ``env_set`` que incluyo las 5 claves de fecha (``-1.0`` si no hubo;
         las actualizaciones parciales sin fecha conservan ``date_set_tick_ms``).
       * ``conv_b``, ``conv_tick_ms``, ``conv_dtsum_ms``, ``conv_frame`` (float): indicador
         booleano ``_b`` en ``{0.0, 1.0}`` y sellos del primer frame desde el ultimo ``env_set``
         en que ``OnTick(float timeslice)`` observo los 3 ``|GetActual() - GetForecast()| <= 0.01``
         con ``weather_frozen_b == 1.0`` y ``mission_weather_b == 0.0`` (``-1.0`` en los 3 sellos
         mientras ``conv_b == 0.0``). Ronda 3 (R1.6): nunca posteriores al ``tick_ms``, al ``frame`` ni
         a la integracion de la lectura que los publica, ni anteriores al frame del ``env_set``.

   - Trabajo ``env_watch_start`` (``resource = "env"``, ``page_size = 4``, ``max_rows = 4096``,
     ``max_duration_ms = 900000.0``, ``deadman = "stop"``) y sus paginas ``job_read``:
     ``scol = []`` y las **35 columnas numericas** exactas en ``read.ncol`` / ``read.ncell``:
       * ``seq_n`` (float entero ``0, 1, ...``): indice secuencial de fila en el trabajo.
       * ``row_kind_n`` (float entero en ``{0.0..5.0}``): fase de la fila (``0.0`` = ``INIT``,
         ``1.0`` = ``CONV``, ``2.0`` = ``CONV_TIMEOUT``, ``3.0`` = ``PERIODIC``, ``4.0`` = ``EVENT``,
         ``5.0`` = ``FINAL``).
       * ``frame``, ``tick_ms``, ``dtsum_ms`` (float): contador ``m_Frame``, ``GetTickTime()*1000``
         y ``m_LastSetDtSumMs`` acumulados en ``OnTick(float timeslice)`` en el frame de emision.
       * ``year_n``, ``month_n``, ``day_n``, ``hour_n``, ``minute_n`` (float entero): lectura
         puntual de ``world.GetDate`` en el frame de emision de la fila.
       * ``overcast_actual``, ``fog_actual``, ``rain_actual`` (float en ``[0.0, 1.0]``): lectura
         puntual de ``GetActual()`` de los 3 fenomenos en el frame de emision.
       * ``overcast_forecast``, ``fog_forecast``, ``rain_forecast`` (float en ``[0.0, 1.0]``):
         lectura puntual de ``GetForecast()`` de los 3 fenomenos en el frame de emision.
       * ``weather_frozen_b``, ``mission_weather_b`` (float en ``{0.0, 1.0}``): lectura puntual de
         ``GetWeatherUpdateFrozen()`` y ``GetMissionWeather()`` en el frame de emision.
       * ``slice_frames_n``, ``slice_dur_dtsum_ms``, ``slice_max_dt_ms`` (float): numero de frames
         integrados en la rodaja ``p_*`` desde el corte periodico anterior (desde ``CONV`` para el
         primero, sin reiniciarse por ``EVENT``; igual a ``frame - prev_cut_frame`` en cada fila
         ``PERIODIC``/``FINAL``), duracion ``Sigma(dt)`` en ms de la rodaja y maximo ``dt_ms`` de
         frame en la rodaja.
       * ``ov_min``, ``ov_max``, ``fog_min``, ``fog_max``, ``rain_min``, ``rain_max`` (float en
         ``[0.0, 1.0]``): minimos y maximos crudos por frame de ``GetActual()`` observados en
         ``OnTick`` durante la rodaja post-convergencia.
       * ``frozen_min_b``, ``mission_max_b`` (float en ``{0.0, 1.0}``): minimo de
         ``weather_frozen_b`` y maximo de ``mission_weather_b`` en todos los frames de la rodaja.
       * ``worst_date_tick_ms``, ``worst_year_n``, ``worst_month_n``, ``worst_day_n``,
         ``worst_hour_n``, ``worst_minute_n`` (float): ``tick_ms`` y lectura cruda ``world.GetDate``
         del frame con mayor error absoluto de fecha dentro de la rodaja. Ronda 3 (R1.4): en una fila
         ``EVENT`` (un unico frame) el testigo es ese mismo frame: mismo ``tick_ms`` y misma fecha.

2. ``samples/scenario.jsonl`` (eventos JSONL registrados por el runner):
   - Eventos de compuerta del backend emitidos por ``submit_env_set`` en ``S0..S4``:
     ``{"ev": "backend_gate", "step": "S0|S1|S2|S3|S4", "case_id": "<str>",
     "decision": "accepted|rejected", "reason": "ok|out_of_range|bad_date|bad_args",
     "request": <dict>, "h_ms": <float>}`` (y opcionalmente ``"op_id": "<str>"`` cuando se acepta).
     ``h_ms`` es ``PartContext.now_h_ms()``, el mismo reloj que sella ``bridge.jsonl``. Ronda 3: la
     decision se registra antes de encolar (brief §4). Un ``accepted`` lleva la solicitud numerica
     completa de su ``env_set`` encolado, el ``step`` de su escenario y un ``h_ms`` entre el resultado
     de la orden anterior al server y el encolado de la suya (R1.3). Los rechazos de S2 caen entre el
     resultado de ``pre`` y el encolado de ``post`` (R1.2).
   - Registros opcionales de pasos/lecturas (``pre_op_id``, ``post_op_id``, evaluaciones de
     ``check_env_ready``).

3. ``samples/probe_log.jsonl`` (opcional):
   - Lineas ``[DSBX_QA] callback_budget_exhausted`` extraidas de los logs de los peers.
"""

import calendar
from datetime import datetime, timezone
import math
from pathlib import Path

import f03_common
import gate_core
import wire

SPIKE_ID = "S-tiempo"
CHECK_IDS = ("ENV-00", "ENV-01", "ENV-02", "ENV-03", "ENV-04", "ENV-05")

DATE_KEYS = ("year_n", "month_n", "day_n", "hour_n", "minute_n")
PHENOMENA_KEYS = ("overcast", "fog", "rain")
OPTIONAL_TIMING_KEYS = ("interp_s", "min_dur_s", "ft_min_s", "ft_max_s")
ALLOWED_REQUEST_KEYS = frozenset(DATE_KEYS + PHENOMENA_KEYS + ("time_mult",) + OPTIONAL_TIMING_KEYS)

ENV_SCALAR_KEYS = (
    "year_n",
    "month_n",
    "day_n",
    "hour_n",
    "minute_n",
    "applied_time_mult",
    "overcast_actual",
    "fog_actual",
    "rain_actual",
    "overcast_forecast",
    "fog_forecast",
    "rain_forecast",
    "weather_frozen_b",
    "mission_weather_b",
    "env_set_count_n",
    "tick_ms",
    "dtsum_ms",
    "frame",
    "set_tick_ms",
    "date_set_tick_ms",
    "conv_b",
    "conv_tick_ms",
    "conv_dtsum_ms",
    "conv_frame",
)
ENV_SCALAR_KEYS_SET = frozenset(ENV_SCALAR_KEYS)

ENV_WATCH_COLS = (
    "seq_n",
    "row_kind_n",
    "frame",
    "tick_ms",
    "dtsum_ms",
    "year_n",
    "month_n",
    "day_n",
    "hour_n",
    "minute_n",
    "overcast_actual",
    "fog_actual",
    "rain_actual",
    "overcast_forecast",
    "fog_forecast",
    "rain_forecast",
    "weather_frozen_b",
    "mission_weather_b",
    "slice_frames_n",
    "slice_dur_dtsum_ms",
    "slice_max_dt_ms",
    "ov_min",
    "ov_max",
    "fog_min",
    "fog_max",
    "rain_min",
    "rain_max",
    "frozen_min_b",
    "mission_max_b",
    "worst_date_tick_ms",
    "worst_year_n",
    "worst_month_n",
    "worst_day_n",
    "worst_hour_n",
    "worst_minute_n",
)
ENV_WATCH_COLS_SET = frozenset(ENV_WATCH_COLS)

ROW_KIND_INIT = 0.0
ROW_KIND_CONV = 1.0
ROW_KIND_CONV_TIMEOUT = 2.0
ROW_KIND_PERIODIC = 3.0
ROW_KIND_EVENT = 4.0
ROW_KIND_FINAL = 5.0
VALID_ROW_KINDS = frozenset(
    {
        ROW_KIND_INIT,
        ROW_KIND_CONV,
        ROW_KIND_CONV_TIMEOUT,
        ROW_KIND_PERIODIC,
        ROW_KIND_EVENT,
        ROW_KIND_FINAL,
    }
)

PHENOMENON_ACTUAL_GETTERS = {
    "overcast": "overcast_actual",
    "fog": "fog_actual",
    "rain": "rain_actual",
}

# Receta que exige el brief (§2(1), §3.2(5), Premisa). Ronda 4 (S1/C1): ENV-02 ya no la publica como constante; publica la
# que sale de la solicitud observada de preset_a_set, y solo pasa si esa solicitud es la del brief, asi que en un PASA
# las dos coinciden. limits y rain_thresholds no viajan en la orden: los fija la extension (brief §3.2(5)).
CERTIFIED_WEATHER_RECIPE = {
    "forecast_time_limits_s": [60.0, 120.0],
    "limits": [0.0, 1.0],
    "mission_weather": False,
    "rain_thresholds": [0.0, 1.0, 30.0],
    "set_interp_s": 0.0,
    "set_min_dur_s": 0.0,
    "weather_update_freeze": True,
}

# Defectos de env_set (brief §3.1 y §3.2(2)): interp_s y min_dur_s 0.0, ft_min_s y ft_max_s 60.0 y 120.0. time_mult, la
# fecha y los fenomenos no tienen defecto: si faltan, no se tocan. Una solicitud se compara con la del brief en esta forma
# efectiva (Ronda 4, S1/C1).
_ENV_SET_DEFAULTS = {"interp_s": 0.0, "min_dur_s": 0.0, "ft_min_s": 60.0, "ft_max_s": 120.0}

# Solicitudes de S4 que fija el brief (§4 S4a, S4b y S4c, literal): divergencias con interp_s = min_dur_s = 600.0 y
# restauraciones con interp_s = 0.0, sin fecha ni time_mult. Las de S0, S1 y S3 salen de la fixture (§7).
_S4_BRIEF_REQUESTS = {
    "ov_div_set_op_id": {"overcast": 0.85, "interp_s": 600.0, "min_dur_s": 600.0},
    "ov_rest_set_op_id": {"overcast": 0.85, "interp_s": 0.0},
    "fog_div_set_op_id": {"fog": 0.90, "interp_s": 600.0, "min_dur_s": 600.0},
    "fog_rest_set_op_id": {"fog": 0.40, "interp_s": 0.0},
    "rain_div_set_op_id": {"rain": 0.75, "interp_s": 600.0, "min_dur_s": 600.0},
    "rain_rest_set_op_id": {"rain": 0.0, "interp_s": 0.0},
}
_FIXTURE_SET_CASES = {
    "s0_set_op_id": "baseline_init",
    "preset_a_set_op_id": "preset_a",
    "a_clean_set_op_id": "preset_a",
    "b_set_op_id": "preset_b",
    "partial_set_op_id": "partial_fog",
}

CASES_PATH = Path(__file__).resolve().parent / "fixtures" / "s_tiempo_cases.json"


def _chk(cid: str, status: str, detail: str = "") -> dict:
    return {"detail": detail, "id": cid, "status": status}


def load_cases(cases_path: Path | None = None) -> dict:
    path = Path(cases_path) if cases_path is not None else CASES_PATH
    return gate_core.read_json(path)


def _is_finite_number(val) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val))


def _is_exact_int_number(val) -> bool:
    if not _is_finite_number(val):
        return False
    fval = float(val)
    return fval == math.floor(fval)


def _f32_ulp(val: float) -> float:
    """Paso entre dos float32 consecutivos alrededor de |val|.

    La sonda guarda tick_ms, dtsum_ms y los acumuladores de rodaja en float32 y los escribe completos en el cable
    (F0.3-0 D11: «La sonda escribe los float32 con todos sus decimales»), asi que la unica holgura numerica legitima
    entre dos magnitudes del cable es el redondeo de float32. Las tolerancias de la ronda 3 (R1.5, R1.6) se derivan de
    aqui y no de porcentajes.
    """
    aval = abs(float(val))
    if not math.isfinite(aval):
        return math.inf
    if aval < 2.0**-126:
        return 2.0**-149
    return 2.0 ** (math.frexp(aval)[1] - 24)


def _conv_after_observed(read_num: dict, set_num: dict) -> bool:
    """R1.6: True si la convergencia que declara una lectura es posterior a lo que esa misma lectura ya observo.

    El primer frame convergido desde el ultimo env_set no puede caer despues del instante (tick_ms), del frame ni de la
    integracion (dtsum_ms) de la lectura que lo publica, ni antes del frame del env_set. La integracion se compara con
    lo integrado desde el env_set (dtsum de la lectura menos dtsum del env_set), que vale tanto si dtsum_ms cuenta desde
    el ultimo env_set (el env_set publica 0.0) como si es la integracion global de la sonda; la holgura es el redondeo
    de float32 acumulado en los frames transcurridos.
    """
    conv_tick = float(read_num["conv_tick_ms"])
    conv_dtsum = float(read_num["conv_dtsum_ms"])
    conv_frame = float(read_num["conv_frame"])
    read_frame = float(read_num["frame"])
    set_frame = float(set_num["frame"])
    if conv_tick > float(read_num["tick_ms"]):
        return True
    if conv_frame > read_frame or conv_frame < set_frame:
        return True
    read_dtsum = float(read_num["dtsum_ms"])
    set_dtsum = float(set_num["dtsum_ms"])
    # Una integracion global no decrece; si la lectura publica menos que el env_set, su dtsum_ms cuenta desde el env_set.
    integrated_since_set = read_dtsum - set_dtsum if read_dtsum >= set_dtsum else read_dtsum
    frames_since_set = max(0.0, read_frame - set_frame)
    tol = (frames_since_set + 1.0) * _f32_ulp(max(abs(read_dtsum), abs(set_dtsum), abs(conv_dtsum)))
    return conv_dtsum > integrated_since_set + tol


def validate_env_request(request_dict: dict) -> tuple[bool, str]:
    """Valida una solicitud de env_set segun las reglas del backend (§3.2, §4, §5 ENV-04)."""
    if not isinstance(request_dict, dict) or not request_dict:
        return False, "bad_args"

    for key, val in request_dict.items():
        if not isinstance(key, str) or key not in ALLOWED_REQUEST_KEYS:
            return False, "bad_args"
        if not _is_finite_number(val):
            return False, "bad_args"

    present_date_keys = [k for k in DATE_KEYS if k in request_dict]
    if present_date_keys:
        if len(present_date_keys) != len(DATE_KEYS):
            return False, "bad_date"
        for k in DATE_KEYS:
            if not _is_exact_int_number(request_dict[k]):
                return False, "bad_date"
        year = int(float(request_dict["year_n"]))
        month = int(float(request_dict["month_n"]))
        day = int(float(request_dict["day_n"]))
        hour = int(float(request_dict["hour_n"]))
        minute = int(float(request_dict["minute_n"]))
        if not (1970 <= year <= 2100):
            return False, "bad_date"
        if not (1 <= month <= 12):
            return False, "bad_date"
        max_day = calendar.monthrange(year, month)[1]
        if not (1 <= day <= max_day):
            return False, "bad_date"
        if not (0 <= hour <= 23):
            return False, "bad_date"
        if not (0 <= minute <= 59):
            return False, "bad_date"

    for p in PHENOMENA_KEYS:
        if p in request_dict:
            pval = float(request_dict[p])
            if not (0.0 <= pval <= 1.0):
                return False, "out_of_range"

    if "time_mult" in request_dict:
        tm = float(request_dict["time_mult"])
        if not (0.0 < tm <= 64.0):
            return False, "out_of_range"

    for tkey in ("interp_s", "min_dur_s"):
        if tkey in request_dict:
            tval = float(request_dict[tkey])
            if not (0.0 <= tval <= 3600.0):
                return False, "out_of_range"

    if "ft_min_s" in request_dict or "ft_max_s" in request_dict:
        ft_min = float(request_dict.get("ft_min_s", 60.0))
        ft_max = float(request_dict.get("ft_max_s", 120.0))
        if not (10.0 <= ft_min <= ft_max <= 3600.0):
            return False, "out_of_range"

    has_date = len(present_date_keys) == len(DATE_KEYS)
    has_time_mult = "time_mult" in request_dict
    has_phenom = any(p in request_dict for p in PHENOMENA_KEYS)
    if not (has_date or has_time_mult or has_phenom):
        return False, "bad_args"

    return True, "ok"


def parse_date_minutes(num: dict, prefix: str = "") -> float:
    """Convierte (year_n..minute_n) en minutos UTC desde epoch, validando finitud e integralidad (§5)."""
    if not isinstance(num, dict):
        raise ValueError("num must be a dict")
    if f"{prefix}year_n" not in num and isinstance(num.get("payload"), dict):
        payload_num = num["payload"].get("num")
        if isinstance(payload_num, dict):
            num = payload_num
    elif f"{prefix}year_n" not in num and isinstance(num.get("num"), dict):
        num = num["num"]

    ints: list[int] = []
    for base_key in DATE_KEYS:
        key = f"{prefix}{base_key}"
        if key not in num:
            raise ValueError(f"missing date key {key!r}")
        val = num[key]
        if not _is_exact_int_number(val):
            raise ValueError(f"date key {key!r} must be finite exact integer, got {val!r}")
        ints.append(int(float(val)))

    iv_y, iv_mo, iv_d, iv_h, iv_mi = ints
    if not (1970 <= iv_y <= 2100):
        raise ValueError(f"year out of range: {iv_y}")
    dt = datetime(iv_y, iv_mo, iv_d, iv_h, iv_mi, tzinfo=timezone.utc)
    return dt.timestamp() / 60.0


def _date_minute_mismatch(read_min: float, expected_min: float) -> bool:
    """Ronda 13 (enmienda del orquestador del 2026-11-24 en el brief): la hora leida de GetDate frente a la esperada, en
    minutos enteros. True si el minuto leido (entero, de parse_date_minutes) se aparta mas de un minuto entero del
    esperado truncado (math.floor). La sonda de motor run_20261123T220611Z midio que GetDate cambia de minuto entre
    -6,969 y +2,008 ms del multiplo de 60000 ms de tick, y una lectura correcta dentro de ese retraso se aparta hasta
    1,000033 min del esperado fraccionario: con la cota de 1,0 min de antes era un FALLA falso. Con un esperado no
    finito (math.floor lanza), devuelve lo mismo que la comparacion de antes y no lanza."""
    expected = float(expected_min)
    if not math.isfinite(expected):
        return abs(read_min - expected) > 1.0
    return abs(read_min - math.floor(expected)) > 1


def shift_from_actual_in_range(actual_val: float, delta: float = 0.015) -> float:
    """Construye un valor objetivo a distancia ``delta`` del actual leido dentro de [0.0, 1.0] (N22)."""
    fval = float(actual_val)
    dval = abs(float(delta))
    cand_up = round(fval + dval, 6)
    if cand_up <= 1.0:
        return cand_up
    return round(fval - dval, 6)


def _get_phenomenon_actual(read_num: dict, phenomenon: str) -> float:
    getter_key = PHENOMENON_ACTUAL_GETTERS.get(phenomenon, f"{phenomenon}_actual")
    return float(read_num[getter_key])


def _extract_outcome_parts(outcome) -> tuple[str, int, float, float, dict, str, str] | None:
    """Normaliza OpOutcome, evento result de bridge.jsonl o dict sintetico."""
    if outcome is None:
        return None
    if hasattr(outcome, "status") and hasattr(outcome, "payload"):
        status = str(getattr(outcome, "status", ""))
        frame_done = int(getattr(outcome, "frame_done", 0))
        recv_ms = float(getattr(outcome, "recv_ms", 0.0))
        done_ms = float(getattr(outcome, "done_ms", 0.0))
        verb = str(getattr(outcome, "verb", ""))
        op_id = str(getattr(outcome, "op_id", ""))
        payload = getattr(outcome, "payload", None)
        num = payload.get("num") if isinstance(payload, dict) and isinstance(payload.get("num"), dict) else {}
        return status, frame_done, recv_ms, done_ms, dict(num), verb, op_id

    if not isinstance(outcome, dict):
        return None

    if "result" in outcome and isinstance(outcome["result"], dict):
        res = outcome["result"]
        status = str(res.get("status") or "")
        frame_done = int(res.get("frame_done") or 0)
        recv_ms = float(res.get("recv_ms") or 0.0)
        done_ms = float(res.get("done_ms") or 0.0)
        verb = str(outcome.get("verb") or res.get("verb") or "")
        op_id = str(outcome.get("op_id") or res.get("op_id") or "")
        raw_read = res.get("read") if isinstance(res.get("read"), dict) else {}
        if status == "done" and raw_read.get("has") == ["payload"]:
            try:
                unp = wire.unpack_payload(raw_read)
                num = unp["num"]
            except ValueError:
                num = {}
        else:
            num = {}
        return status, frame_done, recv_ms, done_ms, dict(num), verb, op_id

    if "status" in outcome and ("payload" in outcome or "read" in outcome or "num" in outcome):
        status = str(outcome.get("status") or "")
        frame_done = int(outcome.get("frame_done", 0))
        recv_ms = float(outcome.get("recv_ms", 0.0))
        done_ms = float(outcome.get("done_ms", 0.0))
        verb = str(outcome.get("verb") or "")
        op_id = str(outcome.get("op_id") or "")
        if isinstance(outcome.get("payload"), dict) and isinstance(outcome["payload"].get("num"), dict):
            num = dict(outcome["payload"]["num"])
        elif isinstance(outcome.get("num"), dict):
            num = dict(outcome["num"])
        elif isinstance(outcome.get("read"), dict) and outcome["read"].get("has") == ["payload"]:
            try:
                num = dict(wire.unpack_payload(outcome["read"])["num"])
            except ValueError:
                num = {}
        else:
            num = {}
        return status, frame_done, recv_ms, done_ms, num, verb, op_id

    if any(k in outcome for k in ENV_SCALAR_KEYS):
        num = dict(outcome)
        frame_val = int(float(num.get("frame", 0.0))) if _is_finite_number(num.get("frame")) else 0
        done_val = float(num.get("tick_ms", 0.0)) if _is_finite_number(num.get("tick_ms")) else 0.0
        return "done", frame_val, done_val, done_val, num, "", ""

    return None


def _has_exact_24_scalars(num: dict) -> bool:
    if not isinstance(num, dict) or set(num.keys()) != ENV_SCALAR_KEYS_SET:
        return False
    return all(_is_finite_number(num[k]) for k in ENV_SCALAR_KEYS)


def _is_label_only_num(num: dict) -> bool:
    """Detecta un payload que solo trae una etiqueta de sonda (ej. time_set_ok=1) sin lecturas crudas del motor."""
    if not isinstance(num, dict) or not num:
        return False
    raw_core = {"year_n", "month_n", "day_n", "hour_n", "minute_n", "overcast_actual", "fog_actual", "rain_actual", "tick_ms"}
    return raw_core.isdisjoint(num.keys())


def check_env_ready(
    target: dict,
    read_outcome,
    last_set_outcome,
    last_date_set_outcome=None,
) -> tuple[bool, str]:
    """Predicado de preparacion de ambiente con el orden estricto de §5 (cierra N3, N11, N14, N16, N17, N20)."""
    # 1. Validacion del objetivo
    ok_target, _ = validate_env_request(target)
    if not ok_target:
        return False, "invalid_target"

    # 2. Estado y presencia de las 24 claves
    r_parts = _extract_outcome_parts(read_outcome)
    s_parts = _extract_outcome_parts(last_set_outcome)
    if r_parts is None or s_parts is None:
        return False, "read_failed"
    r_status, r_frame_done, _r_recv_ms, r_done_ms, read_num, r_verb, r_op_id = r_parts
    s_status, s_frame_done, _s_recv_ms, s_done_ms, set_num, _s_verb, s_op_id = s_parts

    if r_status != "done" or s_status != "done":
        return False, "read_failed"
    if r_verb == "env_set" or (r_op_id and s_op_id and r_op_id == s_op_id):
        return False, "read_failed"
    if not _has_exact_24_scalars(read_num) or not _has_exact_24_scalars(set_num):
        return False, "read_failed"

    date_set_num = None
    if last_date_set_outcome is not None:
        ds_parts = _extract_outcome_parts(last_date_set_outcome)
        if ds_parts is None or ds_parts[0] != "done" or not _has_exact_24_scalars(ds_parts[4]):
            return False, "read_failed"
        date_set_num = ds_parts[4]

    # 3. Barrera de edad respecto al ultimo env_set
    if (
        r_frame_done < s_frame_done
        or r_done_ms < s_done_ms
        or float(read_num["env_set_count_n"]) != float(set_num["env_set_count_n"])
        or float(read_num["tick_ms"]) < float(set_num["tick_ms"])
        or float(read_num["set_tick_ms"]) != float(set_num["set_tick_ms"])
    ):
        return False, "stale_env_read"

    # 4. Clima congelado y sin weather de mision
    if float(read_num["weather_frozen_b"]) != 1.0 or float(read_num["mission_weather_b"]) != 0.0:
        return False, "unfrozen_weather"

    # 5. Coherencia de fecha respecto al origen de fecha
    if all(k in target for k in DATE_KEYS):
        date_origin_ms = (
            float(date_set_num["set_tick_ms"])
            if date_set_num is not None
            else float(set_num["date_set_tick_ms"])
        )
        if (
            date_origin_ms < 0.0
            or float(read_num["date_set_tick_ms"]) != date_origin_ms
            or float(read_num["tick_ms"]) < date_origin_ms
        ):
            return False, "date_mismatch"
        try:
            actual_min = parse_date_minutes(read_num)
            target_min = parse_date_minutes(target)
        except ValueError:
            return False, "date_mismatch"
        expected_min = target_min + ((float(read_num["tick_ms"]) - date_origin_ms) / 60000.0) * 1.0
        if _date_minute_mismatch(actual_min, expected_min):
            return False, "date_mismatch"

    # 6. Comparacion de *_actual (nunca *_forecast) ANTES de la guarda de convergencia (N20)
    for p in PHENOMENA_KEYS:
        if p in target:
            actual_val = _get_phenomenon_actual(read_num, p)
            if abs(actual_val - float(target[p])) > 0.01:
                return False, "actual_mismatch"

    # 7. Guarda de convergencia local en plazo <= 1000.0 ms (N14, N20) y, desde la ronda 3 (R1.6), nunca posterior a
    #    lo que la propia lectura ya observo (instante, frame e integracion)
    conv_dt_tick = float(read_num["conv_tick_ms"]) - float(read_num["set_tick_ms"])
    conv_dtsum = float(read_num["conv_dtsum_ms"])
    if (
        float(read_num["conv_b"]) != 1.0
        or not (0.0 <= conv_dt_tick <= 1000.0)
        or not (0.0 <= conv_dtsum <= 1000.0)
        or _conv_after_observed(read_num, set_num)
    ):
        return False, "not_converged"

    # 8. Todo verificado
    return True, "ok"


def _clone_outcome_with_num(base_outcome, num_updates: dict) -> dict:
    parts = _extract_outcome_parts(base_outcome)
    assert parts is not None
    status, frame_done, recv_ms, done_ms, read_num, verb, op_id = parts
    merged_num = dict(read_num)
    merged_num.update(num_updates)
    return {
        "done_ms": done_ms,
        "frame_done": frame_done,
        "op_id": op_id,
        "payload": {"num": merged_num, "rows": [], "str": {}},
        "recv_ms": recv_ms,
        "status": status,
        "verb": verb,
    }


def _index_bridge(bridge_rows: list[dict]) -> dict:
    enq_list: list[dict] = []
    enq_by_op: dict[str, dict] = {}
    deliver_by_op: dict[str, list[dict]] = {}
    polls_by_op: dict[str, list[dict]] = {}
    results_by_op: dict[str, list[dict]] = {}
    terminal_err_by_op: dict[str, str] = {}

    for pos, ev in enumerate(bridge_rows):
        kind = ev.get("ev")
        oid = ev.get("op_id")
        if kind == "enq" and isinstance(oid, str) and oid not in enq_by_op:
            entry = dict(ev)
            entry["_bridge_pos"] = pos
            enq_by_op[oid] = entry
            enq_list.append(entry)
        elif kind == "deliver" and isinstance(oid, str):
            deliver_by_op.setdefault(oid, []).append(ev)
        elif kind == "poll" and ev.get("http") == 200:
            for pid in ev.get("op_ids") or []:
                polls_by_op.setdefault(pid, []).append(ev)
        elif kind == "result" and ev.get("http") == 200 and isinstance(oid, str):
            results_by_op.setdefault(oid, []).append(ev)
        elif kind == "lost" and isinstance(oid, str):
            terminal_err_by_op.setdefault(oid, "result_lost")
        elif kind == "expire" and isinstance(oid, str):
            terminal_err_by_op.setdefault(oid, "result_timeout")

    return {
        "deliver_by_op": deliver_by_op,
        "enq_by_op": enq_by_op,
        "enq_list": enq_list,
        "polls_by_op": polls_by_op,
        "results_by_op": results_by_op,
        "terminal_err_by_op": terminal_err_by_op,
    }


def _unpack_enq_args(enq_ev: dict) -> tuple[dict[str, str], dict[str, float]]:
    args = enq_ev.get("args") if isinstance(enq_ev.get("args"), dict) else {}
    sk = args.get("sk") if isinstance(args.get("sk"), list) else []
    sv = args.get("sv") if isinstance(args.get("sv"), list) else []
    nk = args.get("nk") if isinstance(args.get("nk"), list) else []
    nv = args.get("nv") if isinstance(args.get("nv"), list) else []
    s_map = {str(k): str(v) for k, v in zip(sk, sv)}
    n_map = {str(k): float(v) for k, v in zip(nk, nv) if _is_finite_number(v)}
    return s_map, n_map


def _resolve_op(idx: dict, op_id: str | None) -> tuple[dict | None, str]:
    if not isinstance(op_id, str) or not op_id:
        return None, "missing_op"
    res_list = idx["results_by_op"].get(op_id) or []
    if res_list:
        res_ev = res_list[0]
        enq_ev = idx["enq_by_op"].get(op_id) or {}
        res_body = res_ev.get("result") if isinstance(res_ev.get("result"), dict) else {}
        status = str(res_body.get("status") or "")
        reason = str(res_body.get("reason") or "")
        raw_read = res_body.get("read") if isinstance(res_body.get("read"), dict) else {}
        unp = {"ncol": [], "num": {}, "rows": [], "scol": [], "str": {}}
        payload_valid = True
        if status == "done" and raw_read.get("has") == ["payload"]:
            try:
                unp = wire.unpack_payload(raw_read)
            except ValueError:
                payload_valid = False
        return (
            {
                "body_len": int(res_ev.get("body_len", -1)),
                "bridge_pos": int(enq_ev.get("_bridge_pos", -1)),
                "done_ms": float(res_body.get("done_ms") or 0.0),
                "dup": bool(res_body.get("dup", False)),
                "enq_ev": enq_ev,
                "enq_t_ms": float(enq_ev.get("t_ms", 0.0)),
                "frame_done": int(res_body.get("frame_done") or 0),
                "frame_recv": int(res_body.get("frame_recv") or 0),
                "op_id": op_id,
                "payload": unp,
                "payload_valid": payload_valid,
                "raw_read": raw_read,
                "reason": reason,
                "recv_ms": float(res_body.get("recv_ms") or 0.0),
                "res_ev": res_ev,
                "res_t_ms": float(res_ev.get("t_ms", 0.0)),
                "status": status,
                "verb": str(enq_ev.get("verb") or ""),
            },
            "",
        )
    err = idx["terminal_err_by_op"].get(op_id)
    if err:
        return None, err
    if op_id in idx["enq_by_op"]:
        return None, "result_timeout"
    return None, "missing_op"


def _effective_env_request(request: dict) -> dict[str, float]:
    """Forma efectiva de una solicitud env_set: sus claves con los defectos del brief anadidos (_ENV_SET_DEFAULTS)."""
    eff = {str(k): float(v) for k, v in request.items()}
    for key, default in _ENV_SET_DEFAULTS.items():
        eff.setdefault(key, default)
    return eff


def _brief_request(set_key: str, cases: dict) -> dict:
    """Solicitud que el brief prescribe para un env_set de escenario (fixture §7 o §4 S4)."""
    if set_key in _FIXTURE_SET_CASES:
        return dict(cases[_FIXTURE_SET_CASES[set_key]])
    return dict(_S4_BRIEF_REQUESTS[set_key])


def _set_request_is_brief(idx: dict, ops: dict, set_key: str, cases: dict) -> bool:
    """Ronda 4 (S1/C1): el env_set de escenario se encolo con la solicitud del brief, comparada en forma efectiva.

    Mira los argumentos numericos del enq (lo que de verdad salio hacia el peer), no la fila de la compuerta: min_dur_s,
    ft_min_s, ft_max_s, interp_s, time_mult, la fecha y los fenomenos, sin claves de mas ni de menos."""
    enq_ev = idx["enq_by_op"].get(str(ops.get(set_key)))
    if not enq_ev:
        return False
    _s_map, n_map = _unpack_enq_args(enq_ev)
    return _effective_env_request(n_map) == _effective_env_request(_brief_request(set_key, cases))


def _locate_scenario_ops(idx: dict, scen_rows: list[dict], cases: dict) -> dict:
    """Identifica las operaciones de S0..S4 reconstruyendolas SOLO desde bridge.jsonl
    (verbos, argumentos y orden). No se fia de los op_id de scenario.jsonl (BLOQ 1).

    Ronda 3 (R1.1):
    - un env_set de escenario tiene que ser una solicitud valida (validate_env_request);
    - cada lectura de un escenario se busca solo entre su env_set y el env_set siguiente encolado al server (el cambio
      siguiente), nunca hasta el final de la traza; s1_end_read, entre env_watch_start y el cambio siguiente a
      preset_a_set; pre y post (S2), entre a_clean_read y b_set;
    - esas ventanas no se solapan, asi que cada escenario tiene lecturas propias y ninguna lectura acredita dos.
    Las marcas y los contadores de cada lectura se contrastan con las operaciones aplicadas en
    _env_state_sequence_violation (ENV-04).

    Ronda 4:
    - los env_set de escenario se reconocen por su identidad: la hora y los fenomenos (S0, S1 y S3), el fog sin fecha ni
      otros fenomenos (partial_fog) y, en S4, el fenomeno con su valor y el umbral de interp_s (>= 100 la divergencia,
      == 0 la restauracion). El resto de la solicitud lo juzga contra el brief el check que acredita el escenario
      (S1/C1), asi que un desvio en esas otras claves es fail. Ronda 5 (C9): un desvio en las claves de identidad no es
      fail por si mismo: deja la orden sin localizar (missing) o hace que se localice otra, que se juzga por su propia
      regla (un desvio dentro de la tolerancia del localizador, 1e-5, lo caza la comparacion exacta con el brief);
    - las lecturas que tienen que converger (s0, a_clean, b, partial y las tres restauraciones) son la lectura de cierre
      de poll_env_converged, convergida o sin converger pasado el plazo (C3, C4), sin predicado de valores.

    Ronda 5 (C5): la lectura de divergencia de S4 es la primera de su ventana, sin filtrar por conv_b; si declara
    convergencia, ENV-05 es fail."""
    srv_enqs = [e for e in idx["enq_list"] if e.get("peer") == "server"]
    n_srv = len(srv_enqs)
    set_positions = [i for i, e in enumerate(srv_enqs) if e.get("verb") == "env_set"]
    pos_by_op = {str(e.get("op_id")): i for i, e in enumerate(srv_enqs)}
    baseline_init = cases["baseline_init"]
    partial_fog = cases["partial_fog"]

    def _find_env_set_from(start_idx: int, pred) -> tuple[int, str | None]:
        for i in range(max(0, start_idx), n_srv):
            ev = srv_enqs[i]
            if ev.get("verb") != "env_set":
                continue
            _s, n_map = _unpack_enq_args(ev)
            if validate_env_request(n_map)[0] and pred(n_map):
                return i, str(ev["op_id"])
        return n_srv, None

    def _next_change(set_idx: int) -> int:
        for i in set_positions:
            if i > set_idx:
                return i
        return n_srv

    def _resolve_op_num(op_id: str) -> dict | None:
        ro, _ = _resolve_op(idx, op_id)
        if ro is not None and ro["status"] == "done" and ro["payload_valid"]:
            return ro["payload"]["num"]
        return None

    def _num(num: dict | None, key: str, default: float) -> float:
        if not isinstance(num, dict) or not _is_finite_number(num.get(key)):
            return default
        return float(num[key])

    def _reads_between(lo_idx: int, hi_idx: int) -> list[dict]:
        lo = max(0, lo_idx)
        hi = min(n_srv, hi_idx)
        return [srv_enqs[i] for i in range(lo, hi) if srv_enqs[i].get("verb") == "env_read"]

    def _first_read_after_set(set_id: str | None, set_idx: int, pred) -> str | None:
        """Primera lectura entre el env_set y el cambio siguiente con la marca de ese env_set y que cumple pred."""
        if not set_id:
            return None
        set_mark = _num(_resolve_op_num(set_id), "set_tick_ms", math.nan)
        if not math.isfinite(set_mark):
            return None
        for rev in _reads_between(set_idx + 1, _next_change(set_idx)):
            r_num = _resolve_op_num(str(rev["op_id"]))
            if r_num and _num(r_num, "set_tick_ms", math.nan) == set_mark and pred(r_num):
                return str(rev["op_id"])
        return None

    def _closing_read_after_set(set_id: str | None, set_idx: int) -> str | None:
        """Ronda 4 (C3, C4): la lectura de cierre de poll_env_converged (brief §4) en la ventana del env_set.

        Es la primera lectura con la marca del env_set y conv_b == 1.0 o, si antes aparece una sin converger con
        tick_ms - set_tick_ms >= 1000.0 ms (plazo agotado), esa. Las lecturas sin converger dentro del plazo son el
        sondeo intermedio. Sin predicado de valores: el check que acredita el escenario juzga la lectura y un desvio,
        tambien no converger, es fail. None (missing) solo si la ventana no tiene ninguna de las dos."""
        if not set_id:
            return None
        set_mark = _num(_resolve_op_num(set_id), "set_tick_ms", math.nan)
        if not math.isfinite(set_mark):
            return None
        for rev in _reads_between(set_idx + 1, _next_change(set_idx)):
            r_num = _resolve_op_num(str(rev["op_id"]))
            if not r_num or _num(r_num, "set_tick_ms", math.nan) != set_mark:
                continue
            if _num(r_num, "conv_b", 0.0) == 1.0 or _num(r_num, "tick_ms", -math.inf) - set_mark >= 1000.0:
                return str(rev["op_id"])
        return None

    def _is_preset_a(nm: dict) -> bool:
        return (
            nm.get("hour_n") == 12.0
            and math.isclose(nm.get("overcast", -1.0), 0.85, abs_tol=1e-5)
            and math.isclose(nm.get("fog", -1.0), 0.25, abs_tol=1e-5)
            and math.isclose(nm.get("rain", -1.0), 0.60, abs_tol=1e-5)
        )

    # --- S0: baseline_init (hour=8, overcast=0.1, fog=0.05, rain=0.0) ---
    # Ronda 4 (S1/C1): se reconoce por la hora y los fenomenos; el resto de la solicitud lo juzga ENV-00 contra el brief
    # (un desvio es fail, no una orden sin localizar).
    s0_idx, s0_set_id = _find_env_set_from(
        0,
        lambda nm: (
            nm.get("hour_n") == float(baseline_init["hour_n"])
            and all(
                math.isclose(nm.get(p, -1.0), float(baseline_init[p]), abs_tol=1e-5) for p in PHENOMENA_KEYS
            )
        ),
    )
    # S0 read: la lectura de cierre de poll_env_converged; si no la hay, la ultima de la ventana (N19: ENV-00 distingue
    # missing, antes del plazo, de fail)
    s0_read_id = _closing_read_after_set(s0_set_id, s0_idx)
    if s0_read_id is None and s0_set_id:
        s0_reads = _reads_between(s0_idx + 1, _next_change(s0_idx))
        s0_read_id = str(s0_reads[-1]["op_id"]) if s0_reads else None

    # --- S1: preset_a (hour=12, overcast=0.85, fog=0.25, rain=0.60) ---
    pa_idx, preset_a_set_id = _find_env_set_from((s0_idx + 1) if s0_set_id else 0, _is_preset_a)
    pa_change = _next_change(pa_idx) if preset_a_set_id else n_srv

    # env_watch_start: primer trabajo env_watch_start despues de preset_a_set y antes del cambio siguiente
    watch_idx = n_srv
    watch_op_id = None
    if preset_a_set_id:
        for i in range(pa_idx + 1, pa_change):
            if srv_enqs[i].get("verb") == "env_watch_start":
                watch_idx = i
                watch_op_id = str(srv_enqs[i]["op_id"])
                break

    # s1_end_read: ultima lectura entre env_watch_start (o preset_a_set si no hay watch) y el cambio siguiente
    s1_end_reads = (
        _reads_between((watch_idx + 1) if watch_op_id else (pa_idx + 1), pa_change) if preset_a_set_id else []
    )
    s1_end_read_id = str(s1_end_reads[-1]["op_id"]) if s1_end_reads else None

    # a_clean_set: otro env_set con preset_a despues de env_watch_start (o de preset_a_set si no hay watch)
    # Ronda 8 (Sol 4): sin preset_a_set, despues de s0_set y no desde el principio. Todo lo de S1 a S4 va detras de S0 en
    # el orden del brief; buscarlo desde el principio tomaba s0_set (rain = 0.0, interp_s = 0.0) por rain_rest_set en una
    # traza cortada en S0, y la regla de esa orden daba fail por lo que nunca llego a encolarse.
    ac_search_start = (
        (watch_idx + 1) if watch_op_id else ((pa_idx + 1) if preset_a_set_id else ((s0_idx + 1) if s0_set_id else 0))
    )
    ac_idx, a_clean_set_id = _find_env_set_from(ac_search_start, _is_preset_a)
    a_clean_read_id = _closing_read_after_set(a_clean_set_id, ac_idx)

    # --- S3: preset_b (hour=14:30, overcast=0.15, fog=0.0, rain=0.0) ---
    b_search_start = (ac_idx + 1) if a_clean_set_id else ac_search_start
    b_idx, b_set_id = _find_env_set_from(
        b_search_start,
        lambda nm: (
            nm.get("hour_n") == 14.0
            and nm.get("minute_n") == 30.0
            and math.isclose(nm.get("overcast", -1.0), 0.15, abs_tol=1e-5)
            and math.isclose(nm.get("fog", -1.0), 0.0, abs_tol=1e-5)
            and math.isclose(nm.get("rain", -1.0), 0.0, abs_tol=1e-5)
        ),
    )

    # --- S2: pre_op_id y post_op_id, lecturas propias entre a_clean_read y b_set ---
    pre_op_id = None
    post_op_id = None
    if a_clean_read_id:
        s2_reads = _reads_between(pos_by_op[a_clean_read_id] + 1, b_idx)
        if s2_reads:
            pre_op_id = str(s2_reads[0]["op_id"])
            post_op_id = str(s2_reads[-1]["op_id"])

    part_search_start = (b_idx + 1) if b_set_id else b_search_start
    part_idx, partial_set_id = _find_env_set_from(
        part_search_start,
        lambda nm: (
            math.isclose(nm.get("fog", -1.0), float(partial_fog["fog"]), abs_tol=1e-5)
            and not any(k in nm for k in DATE_KEYS)
            and "overcast" not in nm
            and "rain" not in nm
        ),
    )
    b_read_id = _closing_read_after_set(b_set_id, b_idx)
    partial_read_id = _closing_read_after_set(partial_set_id, part_idx)

    # --- S4: divergencias y restauraciones aisladas por fenomeno (cada lectura antes del cambio siguiente) ---
    s4_start = (part_idx + 1) if partial_set_id else part_search_start

    def _is_div_read(_r: dict) -> bool:
        # Ronda 5 (C5): la primera lectura de la ventana, converja o no; ENV-05 juzga su conv_b.
        return True

    ov_div_idx, ov_div_set_id = _find_env_set_from(
        s4_start,
        lambda nm: math.isclose(nm.get("overcast", -1.0), 0.85, abs_tol=1e-5) and nm.get("interp_s", 0.0) >= 100.0,
    )
    ov_div_read_id = _first_read_after_set(ov_div_set_id, ov_div_idx, _is_div_read)
    ov_rest_idx, ov_rest_set_id = _find_env_set_from(
        (ov_div_idx + 1) if ov_div_set_id else s4_start,
        lambda nm: math.isclose(nm.get("overcast", -1.0), 0.85, abs_tol=1e-5) and nm.get("interp_s", 0.0) == 0.0,
    )
    ov_restored_read_id = _closing_read_after_set(ov_rest_set_id, ov_rest_idx)

    fog_div_idx, fog_div_set_id = _find_env_set_from(
        (ov_rest_idx + 1) if ov_rest_set_id else s4_start,
        lambda nm: math.isclose(nm.get("fog", -1.0), 0.90, abs_tol=1e-5) and nm.get("interp_s", 0.0) >= 100.0,
    )
    fog_div_read_id = _first_read_after_set(fog_div_set_id, fog_div_idx, _is_div_read)
    fog_rest_idx, fog_rest_set_id = _find_env_set_from(
        (fog_div_idx + 1) if fog_div_set_id else s4_start,
        lambda nm: math.isclose(nm.get("fog", -1.0), 0.40, abs_tol=1e-5) and nm.get("interp_s", 0.0) == 0.0,
    )
    fog_restored_read_id = _closing_read_after_set(fog_rest_set_id, fog_rest_idx)

    rain_div_idx, rain_div_set_id = _find_env_set_from(
        (fog_rest_idx + 1) if fog_rest_set_id else s4_start,
        lambda nm: math.isclose(nm.get("rain", -1.0), 0.75, abs_tol=1e-5) and nm.get("interp_s", 0.0) >= 100.0,
    )
    rain_div_read_id = _first_read_after_set(rain_div_set_id, rain_div_idx, _is_div_read)
    rain_rest_idx, rain_rest_set_id = _find_env_set_from(
        (rain_div_idx + 1) if rain_div_set_id else s4_start,
        lambda nm: math.isclose(nm.get("rain", -1.0), 0.0, abs_tol=1e-5) and nm.get("interp_s", 0.0) == 0.0,
    )
    rain_restored_read_id = _closing_read_after_set(rain_rest_set_id, rain_rest_idx)

    ops = {
        "a_clean_read_op_id": a_clean_read_id,
        "a_clean_set_op_id": a_clean_set_id,
        "b_read_op_id": b_read_id,
        "b_set_op_id": b_set_id,
        "fog_div_read_op_id": fog_div_read_id,
        "fog_div_set_op_id": fog_div_set_id,
        "fog_rest_set_op_id": fog_rest_set_id,
        "fog_restored_read_op_id": fog_restored_read_id,
        "ov_div_read_op_id": ov_div_read_id,
        "ov_div_set_op_id": ov_div_set_id,
        "ov_rest_set_op_id": ov_rest_set_id,
        "ov_restored_read_op_id": ov_restored_read_id,
        "partial_read_op_id": partial_read_id,
        "partial_set_op_id": partial_set_id,
        "post_op_id": post_op_id,
        "pre_op_id": pre_op_id,
        "preset_a_set_op_id": preset_a_set_id,
        "rain_div_read_op_id": rain_div_read_id,
        "rain_div_set_op_id": rain_div_set_id,
        "rain_rest_set_op_id": rain_rest_set_id,
        "rain_restored_read_op_id": rain_restored_read_id,
        "s0_read_op_id": s0_read_id,
        "s0_set_op_id": s0_set_id,
        "s1_end_read_op_id": s1_end_read_id,
        "watch_op_id": watch_op_id,
    }
    return ops


# Ronda 8 (Sol 3 y Sol 6, ancla de identidad): detalle de la falta cuando en la parte hay respuestas de job_read pedidas
# para el trabajo que no se identifican con el.
_JOB_READ_NOT_FOR_WATCH_JOB = "job_read_response_not_for_watch_job"


def _job_read_response_is_for(jr: dict, job_id: str) -> bool:
    """Ronda 8 (Sol 3 y Sol 6, ancla de identidad): la respuesta de un job_read, en running o terminal, solo acredita si
    su read.str.job es el trabajo que pidio la orden (el job del encolado, que el llamante ya filtro). La sonda lo
    publica en toda respuesta done de job_read (DSBX_QA_Probe.c:1571-1576: sk "job" con job.m_JobId). Ausente o ajeno, no
    acredita: no cuenta como consulta en running de la cadencia ni como la primera consulta que ve el trabajo terminado,
    y con una respuesta asi ENV-02 (y ENV-01, si es una pagina terminal) no pueden dar pass: missing. No se usa como
    evidencia positiva, pero sus filas siguen pudiendo contradecir las del trabajo pedido (fail): las paginas terminales
    entran en las reglas de las filas y las consultas en running en el ancla de la r5."""
    job = jr["payload"]["str"].get("job")
    return isinstance(job, str) and job == job_id


# Ronda 9 (Sol 2, ancla de identidad desde el arranque): detalle de la falta cuando el resultado de env_watch_start no
# publica como trabajo el op_id de su orden.
_WATCH_JOB_NOT_ITS_OP_ID = "watch_job_not_its_op_id"


def _watch_job_is_its_op_id(idx: dict, watch_op_id: str | None) -> bool:
    """Ronda 9 (Sol 2): el trabajo de env_watch_start es el que crea su orden. El brief lo arranca con
    StartJob(this, op.op_id, "env", ...) (brief §3.2 watch(1), :90) y el nucleo publica ese mismo job_id en el resultado
    del arranque (FillStartRead, DSBX_QA_Jobs.c:261-270; el mismo patron en DSBX_QA_X_Base.c:443 y :464). El trabajo
    esperado se deriva del op_id, no de lo que diga la respuesta: si el resultado no trae job o trae otro, nada de lo que
    se lea de ese trabajo queda acreditado como el de la orden, aunque las consultas y sus respuestas sean coherentes
    entre si (el ancla de la r8 solo las ata al job que publico el arranque). ENV-01 y ENV-02 no pueden dar pass:
    missing. No se usa para quitar evidencia: las paginas se siguen tomando por el job que publico el arranque y sus
    filas pueden dar fail."""
    if not isinstance(watch_op_id, str) or not watch_op_id:
        return False
    w_res, _w_err = _resolve_op(idx, watch_op_id)
    if w_res is None or w_res["status"] != "done" or not w_res["payload_valid"]:
        return False
    job = w_res["payload"]["str"].get("job")
    return isinstance(job, str) and job == watch_op_id


def _trace_ends_in_job_reads(idx: dict, job_id: str) -> bool:
    """Ronda 9 (Sol 1): la corrida acaba en el drenaje de las paginas del trabajo. El runner pide las paginas en serie
    (read_job_pages, f03_common.py:1130-1175: la pagina 0 y luego cada una tras el resultado de la anterior, con una sola
    orden en vuelo por peer, F0.3-0 §5.3) y, ya drenadas, libera el trabajo y toma s1_end_read (brief §4 S1, :111). Si
    despues del encolado del ultimo job_read del trabajo no hay ningun otro encolado, a ningun peer, la traza es un
    prefijo cortado ahi (caida del runner, del bridge o del peer): las paginas que faltan no llegaron a pedirse. Si lo
    hay, el escenario siguio sin drenarlas."""
    last_pos = -1
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") != "job_read":
            continue
        s_map, _n_map = _unpack_enq_args(enq_ev)
        if s_map.get("job") == job_id:
            last_pos = max(last_pos, int(enq_ev.get("_bridge_pos", -1)))
    if last_pos < 0:
        return False
    return not any(int(e.get("_bridge_pos", -1)) > last_pos for e in idx["enq_list"])


def _collect_watch_pages(idx: dict, watch_op_id: str | None) -> tuple[dict | None, list[dict], str]:
    """Recupera las paginas terminales de job_read para env_watch_start.

    Ronda 8 (Sol 6): las paginas se siguen tomando por el job de su encolado, tambien las que no se identifican con el
    trabajo pedido, para que sus filas puedan contradecir (fail). Esas no acreditan: ENV-01 y ENV-02 no pueden dar pass
    con una pagina asi (_watch_job_read_cadence, unaccredited_terminal y unaccredited; missing).

    Ronda 9 (Sol 1; E1 y el contrato de transporte, como la r8 en S2-S4): lo que no llego a ocurrir por un corte del
    transporte es missing, nunca fail por su ausencia. Los errores con el prefijo "tech:" son esas faltas:
    - env_watch_start sin resultado (perdido, caducado o entregado sin respuesta cuando la traza se corta);
    - un job_read del trabajo sin resultado (ya en la r8);
    - las paginas terminales recibidas forman un prefijo 0..k-1 de las pages_n y la corrida acaba en ese drenaje
      (_trace_ends_in_job_reads): las demas no llegaron a pedirse.
    Un drenaje incompleto tras el que el escenario siguio (otro encolado despues), o con un hueco en medio, sigue
    siendo fail (incomplete_job_pages); y un env_watch_start rechazado o con error, tambien (es un resultado observado)."""
    if not isinstance(watch_op_id, str) or not watch_op_id:
        return None, [], "missing_watch_op"
    w_res, w_err = _resolve_op(idx, watch_op_id)
    if w_res is None:
        return None, [], f"tech:{w_err or 'missing_watch_result'}"
    if w_res["status"] != "done" or not w_res["payload_valid"]:
        return None, [], f"watch_start_failed:{w_res['status']}/{w_res['reason']}"

    job_id = str(w_res["payload"]["str"].get("job") or watch_op_id)
    if w_res["payload"]["str"].get("resource") != "env":
        return None, [], "bad_watch_resource"

    # Buscar todos los job_read para este job_id
    terminal_pages: dict[int, dict] = {}
    terminal_meta: dict | None = None
    saw_any_read = False

    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") != "job_read":
            continue
        s_map, n_map = _unpack_enq_args(enq_ev)
        if s_map.get("job") != job_id:
            continue
        saw_any_read = True
        jr_res, jr_err = _resolve_op(idx, str(enq_ev["op_id"]))
        if jr_res is None:
            return None, [], f"tech:{jr_err}"
        if jr_res["status"] != "done" or not jr_res["payload_valid"]:
            return None, [], "job_read_not_done"
        unp = jr_res["payload"]
        state = str(unp["str"].get("state") or "")
        if state in f03_common.TERMINAL_JOB_STATES:
            pno = int(unp["num"].get("page_n", int(n_map.get("page_n", 0.0))))
            terminal_pages[pno] = unp
            if pno == 0 or terminal_meta is None:
                terminal_meta = unp

    if not saw_any_read or terminal_meta is None:
        return None, [], "missing_terminal_job_read"

    term_state = str(terminal_meta["str"].get("state") or "")
    term_reason = str(terminal_meta["str"].get("reason") or "")
    if term_state in ("failed", "expired"):
        return terminal_meta, [], f"job_{term_state}:{term_reason}"

    rows_total_n = int(terminal_meta["num"].get("rows_total_n", -1))
    pages_n = int(terminal_meta["num"].get("pages_n", -1))
    if rows_total_n < 0 or pages_n < 0:
        return terminal_meta, [], "bad_job_page_meta"
    if rows_total_n == 0:
        return terminal_meta, [], "empty_watch_rows"

    if sorted(terminal_pages.keys()) != list(range(pages_n)):
        got = sorted(terminal_pages.keys())
        # Ronda 9 (Sol 1): un prefijo de paginas con la corrida cortada en el drenaje es una falta, no un fail.
        if got == list(range(len(got))) and len(got) < pages_n and _trace_ends_in_job_reads(idx, job_id):
            return terminal_meta, [], f"tech:job_pages_cut_at_trace_end:{len(got)}/{pages_n}"
        return terminal_meta, [], "incomplete_job_pages"

    all_rows: list[dict] = []
    for pno in range(pages_n):
        page_unp = terminal_pages[pno]
        if str(page_unp["str"].get("state") or "") != term_state:
            return terminal_meta, [], "page_state_changed"
        if int(page_unp["num"].get("rows_total_n", -1)) != rows_total_n:
            return terminal_meta, [], "page_rows_total_changed"
        if list(page_unp["ncol"]) != list(ENV_WATCH_COLS) or page_unp["scol"] != []:
            return terminal_meta, [], "bad_watch_columns"
        all_rows.extend(page_unp["rows"])

    if len(all_rows) != rows_total_n:
        return terminal_meta, [], "watch_row_count_mismatch"

    return terminal_meta, all_rows, ""


# Faltas de _collect_watch_pages que son missing (falta evidencia); el resto de sus errores son fail.
_WATCH_ERR_MISSING = ("missing_watch_op", "missing_watch_result", "missing_terminal_job_read", "empty_watch_rows")


def _check_envelope_clock(op_info: dict, build: str) -> tuple[bool, str]:
    """Verifica la coherencia entre el reloj del transporte y el del mundo por build (§5 ENV-01, D3)."""
    num = op_info["payload"]["num"]
    tick_ms = float(num["tick_ms"])
    recv_ms = float(op_info["recv_ms"])
    done_ms = float(op_info["done_ms"])
    if build in ("retail", "diag"):
        if abs(tick_ms - done_ms) > 50.0:
            return False, "tick_done_drift_exceeded"
    else:
        if done_ms < recv_ms or (done_ms - recv_ms) > 1000.0:
            return False, "offline_envelope_latency_invalid"
    return True, "ok"


def _eval_env_00(idx: dict, ops: dict, cases: dict) -> dict:
    s0_set_id = ops.get("s0_set_op_id")
    if not s0_set_id:
        return _chk("ENV-00", "missing", "missing_s0_set")
    s0_set, err_set = _resolve_op(idx, s0_set_id)
    if s0_set is None:
        return _chk("ENV-00", "missing", err_set)
    if s0_set["status"] != "done" or not s0_set["payload_valid"]:
        return _chk("ENV-00", "fail", f"s0_set_not_done:{s0_set['status']}/{s0_set['reason']}")

    set_num = s0_set["payload"]["num"]
    if _is_label_only_num(set_num):
        return _chk("ENV-00", "missing", "label_only_s0_set")
    if not _has_exact_24_scalars(set_num) or s0_set["payload"]["str"] != {} or s0_set["payload"]["rows"] != []:
        return _chk("ENV-00", "fail", "bad_s0_set_24_keys")

    set_tick_ms = float(set_num["set_tick_ms"])
    if (
        set_tick_ms < 0.0
        or float(set_num["date_set_tick_ms"]) != set_tick_ms
        or float(set_num["applied_time_mult"]) != 1.0
        or float(set_num["conv_b"]) not in (0.0, 1.0)
    ):
        return _chk("ENV-00", "fail", "bad_s0_set_fields")
    # Ronda 4 (C2, E9): la marca de s0_set no puede ser posterior a la lectura de reloj que publica ese mismo resultado
    # (el brief la fija en el frame del env_set, §3.2(5)); el plazo de convergencia se mide desde ella.
    if set_tick_ms > float(set_num["tick_ms"]):
        return _chk("ENV-00", "fail", "s0_set_mark_after_own_tick")
    # Ronda 4 (S1/C1): s0_set lleva la solicitud del brief (baseline_init, §7), en forma efectiva.
    if not _set_request_is_brief(idx, ops, "s0_set_op_id", cases):
        return _chk("ENV-00", "fail", "s0_set_request_not_brief")

    s0_read_id = ops.get("s0_read_op_id")
    if not s0_read_id:
        return _chk("ENV-00", "missing", "missing_s0_read")
    s0_read, err_read = _resolve_op(idx, s0_read_id)
    if s0_read is None:
        return _chk("ENV-00", "missing", err_read)
    if s0_read["verb"] != "env_read" or s0_read["op_id"] == s0_set["op_id"]:
        return _chk("ENV-00", "missing", "missing_independent_s0_read")
    if s0_read["status"] != "done" or not s0_read["payload_valid"]:
        return _chk("ENV-00", "fail", f"s0_read_not_done:{s0_read['status']}/{s0_read['reason']}")

    read_num = s0_read["payload"]["num"]
    if _is_label_only_num(read_num):
        return _chk("ENV-00", "missing", "label_only_s0_read")
    if not _has_exact_24_scalars(read_num) or s0_read["payload"]["str"] != {} or s0_read["payload"]["rows"] != []:
        return _chk("ENV-00", "fail", "bad_s0_read_24_keys")

    # N19: si s0_read tiene conv_b == 0.0 con tick_ms - set_tick_ms < 1000.0 ms -> missing
    elapsed_tick = float(read_num["tick_ms"]) - set_tick_ms
    if float(read_num["conv_b"]) == 0.0 and 0.0 <= elapsed_tick < 1000.0:
        return _chk("ENV-00", "missing", "s0_read_before_convergence_budget")

    if float(read_num["set_tick_ms"]) != set_tick_ms:
        return _chk("ENV-00", "fail", "s0_read_set_tick_mismatch")
    if float(read_num["conv_b"]) != 1.0:
        return _chk("ENV-00", "fail", "s0_read_not_converged")
    conv_dt = float(read_num["conv_tick_ms"]) - set_tick_ms
    if not (0.0 <= conv_dt <= 1000.0) or not (0.0 <= float(read_num["conv_dtsum_ms"]) <= 1000.0):
        return _chk("ENV-00", "fail", "s0_read_conv_budget_exceeded")
    # R1.6: la convergencia que declara s0_read tiene que caer dentro de lo que s0_read ya observo
    if _conv_after_observed(read_num, set_num):
        return _chk("ENV-00", "fail", "s0_read_conv_outside_observed_interval")

    baseline_init = cases["baseline_init"]
    try:
        read_min = parse_date_minutes(read_num)
        base_min = parse_date_minutes(baseline_init)
    except ValueError:
        return _chk("ENV-00", "fail", "s0_read_bad_date")
    expected_min = base_min + ((float(read_num["tick_ms"]) - set_tick_ms) / 60000.0) * 1.0
    if _date_minute_mismatch(read_min, expected_min):
        return _chk("ENV-00", "fail", "s0_read_date_mismatch")

    if (
        abs(float(read_num["overcast_actual"]) - 0.10) > 0.01
        or abs(float(read_num["fog_actual"]) - 0.05) > 0.01
        or abs(float(read_num["rain_actual"]) - 0.0) > 0.01
    ):
        return _chk("ENV-00", "fail", "s0_read_actual_mismatch")

    ready, reason = check_env_ready(baseline_init, s0_read, s0_set, s0_set)
    if (ready, reason) != (True, "ok"):
        return _chk("ENV-00", "fail", f"s0_check_env_ready:{reason}")

    return _chk("ENV-00", "pass", "ok")


def _eval_env_01(idx: dict, ops: dict, cases: dict, build: str) -> dict:
    pa_id = ops.get("preset_a_set_op_id")
    if not pa_id:
        return _chk("ENV-01", "missing", "missing_preset_a_set")
    pa_set, err_pa = _resolve_op(idx, pa_id)
    if pa_set is None:
        return _chk("ENV-01", "missing", err_pa)
    if pa_set["status"] != "done" or not pa_set["payload_valid"]:
        return _chk("ENV-01", "fail", f"preset_a_set_not_done:{pa_set['status']}/{pa_set['reason']}")

    pa_num = pa_set["payload"]["num"]
    if _is_label_only_num(pa_num):
        return _chk("ENV-01", "missing", "label_only_preset_a_set")
    if not _has_exact_24_scalars(pa_num):
        return _chk("ENV-01", "fail", "bad_preset_a_set_24_keys")

    set_tick_ms = float(pa_num["set_tick_ms"])
    if (
        set_tick_ms < 0.0
        or float(pa_num["date_set_tick_ms"]) != set_tick_ms
        or float(pa_num["applied_time_mult"]) != 1.0
    ):
        return _chk("ENV-01", "fail", "bad_preset_a_set_fields")
    # Ronda 4 (C2, E9): la fecha esperada se mide desde la marca de preset_a_set, que no puede ser posterior a la lectura
    # de reloj de su propio resultado.
    if set_tick_ms > float(pa_num["tick_ms"]):
        return _chk("ENV-01", "fail", "preset_a_set_mark_after_own_tick")

    ok_env, env_reason = _check_envelope_clock(pa_set, build)
    if not ok_env:
        return _chk("ENV-01", "fail", env_reason)

    preset_a = cases["preset_a"]
    target_a_min = parse_date_minutes(preset_a)

    def _expected_min(t_ms: float) -> float:
        return target_a_min + ((float(t_ms) - set_tick_ms) / 60000.0) * 1.0

    watch_meta, watch_rows, watch_err = _collect_watch_pages(idx, ops.get("watch_op_id"))
    if watch_err:
        if watch_err.startswith("tech:"):
            return _chk("ENV-01", "missing", watch_err.split(":", 1)[1])
        if watch_err in _WATCH_ERR_MISSING:
            return _chk("ENV-01", "missing", watch_err)
        return _chk("ENV-01", "fail", watch_err)
    assert watch_meta is not None

    # (a) Validacion de fecha y testigo worst_* exclusivamente en las filas de 35 columnas de env_watch_start (N18)
    # BLOQ 4: worst_* testigos acotados a su propia rodaja (desde corte periodico anterior o CONV)
    # Encontrar fila CONV para iniciar la primera rodaja
    conv_rows = [r for r in watch_rows if float(r["row_kind_n"]) == ROW_KIND_CONV]
    if conv_rows:
        slice_start_tick = float(conv_rows[0]["tick_ms"])
        slice_start_dtsum = float(conv_rows[0]["dtsum_ms"])
    else:
        # Sin CONV (ej. mutantes forecast_only): la primera rodaja empieza en el primer INIT o CONV_TIMEOUT
        first_post_init = next((r for r in watch_rows if float(r["row_kind_n"]) in (ROW_KIND_INIT, ROW_KIND_CONV_TIMEOUT)), watch_rows[0] if watch_rows else None)
        slice_start_tick = float(first_post_init["tick_ms"]) if first_post_init else set_tick_ms
        slice_start_dtsum = float(first_post_init["dtsum_ms"]) if first_post_init else 0.0
    
    for idx_r, row in enumerate(watch_rows):
        if _is_label_only_num(row):
            return _chk("ENV-01", "missing", "label_only_watch_row")
        if set(row.keys()) != ENV_WATCH_COLS_SET or not all(_is_finite_number(row[c]) for c in ENV_WATCH_COLS):
            return _chk("ENV-01", "fail", "bad_watch_row_35_cols")
        if not _is_exact_int_number(row["seq_n"]) or int(float(row["seq_n"])) != idx_r:
            return _chk("ENV-01", "fail", "watch_seq_mismatch")

        row_tick = float(row["tick_ms"])
        worst_tick = float(row["worst_date_tick_ms"])
        if not (set_tick_ms <= worst_tick <= row_tick):
            return _chk("ENV-01", "fail", "worst_date_tick_out_of_bounds")

        # BLOQ 4: Verificar que worst_date_tick_ms esta dentro de la rodaja actual
        # Para filas PERIODIC/FINAL: entre slice_start_tick (corte anterior) y row_tick. La cota izquierda no es
        # estricta (enmienda del orquestador, 26-nov): tick_ms tiene resolucion de 1 ms y el servidor da ~4,8 frames
        # por ms, asi que el primer frame tras el corte puede compartir el ms del corte (partida diag, zip 2e1b8398...).
        # Para filas EVENT: en el frame observado (worst_tick == row_tick)
        row_kind = float(row["row_kind_n"])
        if row_kind in (ROW_KIND_PERIODIC, ROW_KIND_FINAL):
            if not (slice_start_tick <= worst_tick <= row_tick):
                return _chk("ENV-01", "fail", f"worst_witness_out_of_slice_at_seq_{idx_r}")
            # Actualizar inicio de rodaja para la siguiente
            slice_start_tick = row_tick
            slice_start_dtsum = float(row["dtsum_ms"])
        elif row_kind == ROW_KIND_EVENT:
            # R1.4: una fila EVENT es un unico frame (brief §3.2(3): «extremos/testigo de ese unico frame»), asi que su
            # testigo es ese mismo frame: mismo tick_ms y misma fecha que la fila
            if worst_tick != row_tick or any(float(row[f"worst_{k}"]) != float(row[k]) for k in DATE_KEYS):
                return _chk("ENV-01", "fail", f"event_witness_not_own_frame_at_seq_{idx_r}")
            # EVENT no reinicia la rodaja (N15)

        try:
            row_min = parse_date_minutes(row)
            worst_min = parse_date_minutes(row, prefix="worst_")
        except ValueError:
            return _chk("ENV-01", "fail", "watch_row_invalid_date")

        if idx_r == 0 and abs(row_min - target_a_min) > 1.0:
            return _chk("ENV-01", "fail", "seq0_date_mismatch")
        if _date_minute_mismatch(row_min, _expected_min(row_tick)):
            return _chk("ENV-01", "fail", f"row_date_drift_at_seq_{idx_r}")
        if _date_minute_mismatch(worst_min, _expected_min(worst_tick)):
            return _chk("ENV-01", "fail", f"worst_date_blip_at_seq_{idx_r}")

    # (b) Validacion de s1_end_read (24 escalares exactos, sin worst_*, N18)
    end_id = ops.get("s1_end_read_op_id")
    if not end_id:
        return _chk("ENV-01", "missing", "missing_s1_end_read")
    s1_end, err_end = _resolve_op(idx, end_id)
    if s1_end is None:
        return _chk("ENV-01", "missing", err_end)
    if s1_end["verb"] != "env_read" or s1_end["op_id"] == pa_set["op_id"]:
        return _chk("ENV-01", "missing", "missing_independent_s1_end_read")
    if s1_end["status"] != "done" or not s1_end["payload_valid"]:
        return _chk("ENV-01", "fail", f"s1_end_read_not_done:{s1_end['status']}/{s1_end['reason']}")

    end_num = s1_end["payload"]["num"]
    if _is_label_only_num(end_num):
        return _chk("ENV-01", "missing", "label_only_s1_end_read")
    if not _has_exact_24_scalars(end_num) or s1_end["payload"]["str"] != {} or s1_end["payload"]["rows"] != []:
        return _chk("ENV-01", "fail", "bad_s1_end_read_24_keys")

    if (
        float(end_num["applied_time_mult"]) != 1.0
        or float(end_num["set_tick_ms"]) != set_tick_ms
        or float(end_num["date_set_tick_ms"]) != set_tick_ms
    ):
        return _chk("ENV-01", "fail", "bad_s1_end_read_metadata")

    try:
        end_min = parse_date_minutes(end_num)
    except ValueError:
        return _chk("ENV-01", "fail", "s1_end_read_invalid_date")

    end_tick = float(end_num["tick_ms"])
    if _date_minute_mismatch(end_min, _expected_min(end_tick)):
        return _chk("ENV-01", "fail", "s1_end_read_date_drift")

    ok_end_env, end_env_reason = _check_envelope_clock(s1_end, build)
    if not ok_end_env:
        return _chk("ENV-01", "fail", end_env_reason)

    # Anti-fabricacion: el reloj (tick_ms, dtsum_ms, frame) no puede quedarse constante ni retroceder
    if end_tick <= float(pa_num["tick_ms"]) or float(end_num["frame"]) <= float(pa_num["frame"]):
        return _chk("ENV-01", "fail", "s1_clock_did_not_advance")

    # Ronda 6 (punto 6, MENOR de Claude): las faltas de cobertura no cortan la evaluacion. Se anota la primera (el mismo
    # detalle que antes) y se siguen mirando las reglas de fail posteriores; un fail gana (brief §5 ENV-01: missing solo
    # «si no hay violacion»).
    pending_missing = ""
    conv_rows = [r for r in watch_rows if float(r["row_kind_n"]) == ROW_KIND_CONV]
    if not conv_rows:
        pending_missing = "missing_conv_row"
    else:
        conv_row = conv_rows[0]
        conv_tick_ms = float(conv_row["tick_ms"])
        conv_dtsum_ms = float(conv_row["dtsum_ms"])

        periodic_final = [
            r
            for r in watch_rows
            if float(r["row_kind_n"]) in (ROW_KIND_PERIODIC, ROW_KIND_FINAL) and float(r["tick_ms"]) >= conv_tick_ms
        ]
        prev_p_tick = conv_tick_ms
        prev_p_dtsum = conv_dtsum_ms
        prev_p_frame = float(conv_row["frame"])
        max_step_ms = 0.0
        for pr in periodic_final:
            cur_tick = float(pr["tick_ms"])
            cur_dtsum = float(pr["dtsum_ms"])
            cur_frame = float(pr["frame"])
            if cur_tick <= prev_p_tick or cur_dtsum <= prev_p_dtsum or cur_frame <= prev_p_frame:
                return _chk("ENV-01", "fail", "constant_or_non_increasing_clock")
            step_dt = max(cur_tick - prev_p_tick, cur_dtsum - prev_p_dtsum)
            if step_dt > max_step_ms:
                max_step_ms = step_dt
            prev_p_tick = cur_tick
            prev_p_dtsum = cur_dtsum
            prev_p_frame = cur_frame

        # Cobertura de ventana en ENV-01 (sin violacion, cualquier falta de cobertura -> missing)
        last_row = watch_rows[-1]
        delta_tick_ms = float(last_row["tick_ms"]) - conv_tick_ms
        delta_dtsum_ms = float(last_row["dtsum_ms"]) - conv_dtsum_ms
        if len(periodic_final) < 20:
            pending_missing = "fewer_than_20_periodic_rows"
        elif max_step_ms > 20000.0:
            pending_missing = "periodic_step_exceeded"
        elif delta_tick_ms < 300000.0 or delta_dtsum_ms < 300000.0:
            pending_missing = "window_shorter_than_300s"
        elif abs(delta_dtsum_ms - delta_tick_ms) / delta_tick_ms > 0.05:
            pending_missing = "dtsum_tick_drift_exceeded"
        elif build in ("retail", "diag"):
            delta_h_ms = float(s1_end["res_t_ms"]) - float(pa_set["enq_t_ms"])
            # Ronda 12 (Sol, LAST_sol_s_tiempo_conf10b.md): el 5 % en enteros, sin division en coma flotante. Delta h
            # sale de los dos sellos del puente en us (_cadence_us_diff, su resolucion); Delta tick, dos tick_ms
            # float32 restados, con su valor binario exacto (as_integer_ratio), sin redondearlo al us. Asi un empate
            # exacto (315000 ms frente a 300000) no pasa del 5 % por la aproximacion binaria de los sellos, que en
            # float daba un cociente de 0,0500000000000002. Con un sello o Delta tick no finito, la cuenta de
            # 6cdccdc, en float. El minimo de 295000 ms sigue en float.
            delta_h_us = _cadence_us_diff(s1_end["res_t_ms"], pa_set["enq_t_ms"])
            if isinstance(delta_h_us, int) and math.isfinite(delta_tick_ms):
                num, den = delta_tick_ms.as_integer_ratio()
                harness_drift = abs(delta_h_us * den - 1000 * num) * 20 > 1000 * num
            else:
                harness_drift = abs(delta_h_ms - delta_tick_ms) / delta_tick_ms > 0.05
            if delta_h_ms < 295000.0 or harness_drift:
                pending_missing = "harness_clock_mismatch"

    # BLOQ 6: Verificar que la convergencia declarada queda dentro del intervalo ya observado
    # conv_tick_ms no puede ser mayor al tick_ms de la lectura que la declara
    end_num = s1_end["payload"]["num"]
    declared_conv_tick = float(end_num.get("conv_tick_ms", -1.0))
    declared_conv_dtsum = float(end_num.get("conv_dtsum_ms", -1.0))
    if declared_conv_tick > 0.0 and declared_conv_tick > float(end_num["tick_ms"]):
        return _chk("ENV-01", "fail", "conv_tick_exceeds_read_tick")
    if declared_conv_dtsum > 0.0 and declared_conv_dtsum > float(end_num["dtsum_ms"]):
        return _chk("ENV-01", "fail", "conv_dtsum_exceeds_read_dtsum")
    
    # BLOQ 6 y Ronda 4 (C5): s1_end_read es la lectura de cierre de la ventana, tomada con el trabajo ya terminal (brief §4
    # S1: recupera las paginas, libera y luego lee). Su instante y su frame no pueden ser anteriores a la ultima fila del
    # trabajo, sin tolerancia, y se encola despues de un job_read que ya ve el trabajo terminal.
    last_watch_row = watch_rows[-1]
    if float(end_num["tick_ms"]) < float(last_watch_row["tick_ms"]) or float(end_num["frame"]) < float(
        last_watch_row["frame"]
    ):
        return _chk("ENV-01", "fail", "s1_end_read_before_final_row")
    terminal_pos = _first_terminal_job_read_pos(idx, ops.get("watch_op_id"))
    if terminal_pos is None or int(s1_end["bridge_pos"]) < terminal_pos:
        return _chk("ENV-01", "fail", "s1_end_read_before_terminal_job_read")
    # Ronda 8 (Sol 3 y Sol 6): una pagina terminal que no se identifica con el trabajo pedido no acredita las filas, y el
    # orden solo queda acreditado por una respuesta que si lo hace. Si falta eso, falta evidencia (missing), no hay
    # contradiccion: las filas de esas paginas ya se han mirado arriba y pueden dar fail.
    # Ronda 9 (Sol 2): antes que eso, el trabajo tiene que ser el de la orden de env_watch_start (su op_id).
    if not _watch_job_is_its_op_id(idx, ops.get("watch_op_id")):
        pending_missing = pending_missing or _WATCH_JOB_NOT_ITS_OP_ID
    accredited_terminal_pos = _first_terminal_job_read_pos(idx, ops.get("watch_op_id"), accredited_only=True)
    if (
        _watch_job_read_cadence(idx, ops.get("watch_op_id"))["unaccredited_terminal"]
        or accredited_terminal_pos is None
        or int(s1_end["bridge_pos"]) < accredited_terminal_pos
    ):
        pending_missing = pending_missing or _JOB_READ_NOT_FOR_WATCH_JOB

    # Ronda 4 (S1/C1): todo resultado env_set/env_read del server desde s0_set publica applied_time_mult == 1.0; la fecha
    # de S0 a S4 se mide con factor 1.0 (brief §2(2), D1).
    time_mult_detail = _applied_time_mult_violation(idx, ops)
    if time_mult_detail:
        return _chk("ENV-01", "fail", time_mult_detail)

    # Ronda 5 (C4): en partida, el sobre del nucleo contrasta el reloj y el frame de TODO resultado env_set/env_read, no
    # solo los de preset_a_set y s1_end_read.
    envelope_detail = _envelope_clock_violation(idx, ops, build)
    if envelope_detail:
        return _chk("ENV-01", "fail", envelope_detail)

    if pending_missing:
        return _chk("ENV-01", "missing", pending_missing)
    return _chk("ENV-01", "pass", "ok")


def _env_op_labels(idx: dict, ops: dict) -> dict[str, str]:
    """Etiqueta de cada orden env_set/env_read al server: su clave de escenario o «<verbo>_<ordinal>», con el ordinal
    contado sobre las ordenes env_set/env_read al server en orden del bridge (el mismo que usa ENV-04)."""
    named = {
        str(v): (k[: -len("_op_id")] if k.endswith("_op_id") else k) for k, v in ops.items() if isinstance(v, str) and v
    }
    out: dict[str, str] = {}
    ordinal = 0
    for enq_ev in idx["enq_list"]:
        verb = enq_ev.get("verb")
        if enq_ev.get("peer") != "server" or verb not in ("env_set", "env_read"):
            continue
        ordinal += 1
        op_id = str(enq_ev.get("op_id"))
        out[op_id] = named.get(op_id, f"{verb}_{ordinal}")
    return out


def _envelope_clock_violation(idx: dict, ops: dict, build: str) -> str:
    """Ronda 5 (C4): en retail/diag, primer resultado env_set/env_read del server cuyo reloj o frame no casa con el sobre.

    El nucleo cierra la orden de una extension en el frame en que la procesa, con done_ms = NowMs() = GetTickTime() *
    1000 y frame_done = m_Frame (DSBX_QA_Probe.c:356-358 y :1758-1759), y el payload publica tick_ms = GetTickTime() *
    1000 y frame = m_Frame de la sonda (F0.3-0 §2.1). Asi que |tick_ms - done_ms| <= 50 ms (la tolerancia de ENV-01) y
    frame == frame_done. En offline el reloj del mundo es simulado y no se comparan (D3)."""
    if build not in ("retail", "diag"):
        return ""
    labels = _env_op_labels(idx, ops)
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") not in ("env_set", "env_read"):
            continue
        op_id = str(enq_ev.get("op_id"))
        ro, _err = _resolve_op(idx, op_id)
        if ro is None or ro["status"] != "done" or not ro["payload_valid"]:
            continue
        num = ro["payload"]["num"]
        if not _has_exact_24_scalars(num):
            continue
        if abs(float(num["tick_ms"]) - float(ro["done_ms"])) > 50.0:
            return f"tick_done_drift_exceeded_at_{labels[op_id]}"
        if float(num["frame"]) != float(ro["frame_done"]):
            return f"frame_not_frame_done_at_{labels[op_id]}"
    return ""


def _first_terminal_job_read_pos(idx: dict, watch_op_id: str | None, *, accredited_only: bool = False) -> int | None:
    """Posicion en bridge.jsonl del primer job_read del trabajo de env_watch_start que lo ve en estado terminal.

    Ronda 8 (Sol 3 y Sol 6): con accredited_only, solo cuenta una respuesta que se identifica con el trabajo pedido
    (_job_read_response_is_for)."""
    if not isinstance(watch_op_id, str) or not watch_op_id:
        return None
    w_res, _w_err = _resolve_op(idx, watch_op_id)
    if w_res is None or w_res["status"] != "done" or not w_res["payload_valid"]:
        return None
    job_id = str(w_res["payload"]["str"].get("job") or watch_op_id)
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") != "job_read":
            continue
        s_map, _n_map = _unpack_enq_args(enq_ev)
        if s_map.get("job") != job_id:
            continue
        jr, _jr_err = _resolve_op(idx, str(enq_ev.get("op_id")))
        if jr is None or jr["status"] != "done" or not jr["payload_valid"]:
            continue
        if accredited_only and not _job_read_response_is_for(jr, job_id):
            continue
        if str(jr["payload"]["str"].get("state") or "") in f03_common.TERMINAL_JOB_STATES:
            return int(enq_ev.get("_bridge_pos", -1))
    return None


def _applied_time_mult_violation(idx: dict, ops: dict) -> str:
    """Ronda 4 (S1/C1): primer resultado env_set/env_read del server, desde s0_set, con applied_time_mult != 1.0."""
    s0_id = ops.get("s0_set_op_id")
    if not s0_id:
        return ""
    labels = {
        str(v): (k[: -len("_op_id")] if k.endswith("_op_id") else k) for k, v in ops.items() if isinstance(v, str) and v
    }
    started = False
    ordinal = 0
    for enq_ev in idx["enq_list"]:
        verb = enq_ev.get("verb")
        if enq_ev.get("peer") != "server" or verb not in ("env_set", "env_read"):
            continue
        ordinal += 1
        op_id = str(enq_ev.get("op_id"))
        if op_id == s0_id:
            started = True
        if not started:
            continue
        ro, _err = _resolve_op(idx, op_id)
        if ro is None or ro["status"] != "done" or not ro["payload_valid"]:
            continue
        num = ro["payload"]["num"]
        if not _has_exact_24_scalars(num):
            continue
        if float(num["applied_time_mult"]) != 1.0:
            return f"applied_time_mult_not_1_at_{labels.get(op_id, f'{verb}_{ordinal}')}"
    return ""


_OBSERVATION_KEYS = DATE_KEYS + (
    "overcast_actual",
    "fog_actual",
    "rain_actual",
    "overcast_forecast",
    "fog_forecast",
    "rain_forecast",
    "weather_frozen_b",
    "mission_weather_b",
)


def _same_observation(a: dict, b: dict) -> bool:
    """Ronda 5: dos observaciones del mismo frame (fila y resultado, o dos filas) publican las mismas lecturas: fecha,
    los tres actual, los tres forecast, weather_frozen_b y mission_weather_b. Los fenomenos admiten el redondeo de
    float32 (1e-6); la fecha y los booleanos, exactos."""
    for key in _OBSERVATION_KEYS:
        av = float(a[key])
        bv = float(b[key])
        if key in DATE_KEYS or key.endswith("_b"):
            if av != bv:
                return False
        elif abs(av - bv) > 1e-6:
            return False
    return True


# Ronda 6 (Sol 1 = Claude 2): umbral del predicado de convergencia de §3.2(6) (brief:88), 0.01, con la unica holgura del
# redondeo de float32 de dos lecturas en [0, 1] (2 ulp de 1.0).
_CONV_PRED_TOL = 0.01 + 2.0 * 2.0**-23
# Ronda 6 (Claude 3): booleanos del brief §3.1, en {0.0, 1.0}, en cada resultado env_set/env_read y en cada fila.
_RESULT_BOOL_KEYS = ("conv_b", "weather_frozen_b", "mission_weather_b")
_ROW_BOOL_KEYS = ("weather_frozen_b", "mission_weather_b", "frozen_min_b", "mission_max_b")


def _conv_predicate_holds(obs: dict) -> bool:
    """Ronda 6 (Sol 1 = Claude 2): el predicado de convergencia de §3.2(6) con las lecturas de una observacion de un frame
    (resultado o fila): |X_actual - X_forecast| <= 0.01 en los tres fenomenos, weather_frozen_b == 1.0 y
    mission_weather_b == 0.0. Compara el actual y el forecast publicados, sin sustituir uno por otro."""
    for p in PHENOMENA_KEYS:
        if abs(float(obs[f"{p}_actual"]) - float(obs[f"{p}_forecast"])) > _CONV_PRED_TOL:
            return False
    return float(obs["weather_frozen_b"]) == 1.0 and float(obs["mission_weather_b"]) == 0.0


# Ronda 7 (Sol BLOQ 1 = MEN de Claude, atk31): cadencia de los job_read en running (brief §4 S1, :110: la pagina 0 cada
# 5000 ms mientras el trabajo corre). El runner la fija por plazo fijo, en su reloj (docstring del modulo).
_RUNNING_READ_CADENCE_MS = 5000.0
# Ronda 8 (Sol 1, Sol 2 y N1): tolerancia fija de encolado de esa cadencia, en el reloj del bridge (t_ms de los enq, el
# mismo que h_ms). Ver _watch_job_read_cadence.
_RUNNING_READ_ENQUEUE_TOL_MS = 1000.0


def _job_read_is_page_0(n_map: dict, jr: dict) -> bool:
    """Ronda 9 (Sol 3): la consulta pide la pagina 0 (page_n de su encolado) y su respuesta publica la pagina 0 (page_n
    de la cabecera, que la sonda publica siempre, DSBX_QA_Probe.c:1580 y :1588; si falta, cuenta lo pedido). Sin page_n
    en el encolado vale 0, el mismo defecto que _collect_watch_pages."""
    asked = n_map.get("page_n", 0.0)
    got = jr["payload"]["num"].get("page_n", asked)
    return _is_finite_number(got) and float(asked) == 0.0 and float(got) == 0.0


def _watch_job_read_cadence(idx: dict, watch_op_id: str | None) -> dict:
    """Ronda 8 (Sol 1, Sol 2 y N1): las consultas del trabajo de env_watch_start, medidas donde el runner fija la cadencia.

    El runner encola un job_read de la pagina 0 cada 5000 ms por plazo fijo mientras el trabajo corre (brief §4 S1,
    :110; contrato de la r7 en el docstring del modulo), y el que ve el trabajo terminado es el de su plazo. El plazo
    vive en el reloj del runner, que es el del bridge: PartContext.now_h_ms() devuelve bridge.now_ms() y el bridge sella
    cada evento con ese reloj (el mismo argumento que R1.2 en ENV-04). Por eso la cadencia se mide en los t_ms de los
    encolados y no en el tick ni en los frames del peer: no depende del retraso con que el nucleo procese cada consulta
    (N1 A), ni del ritmo del tick frente al reloj del runner (N1 B; ENV-01 admite hasta un 5 %), ni de cuanto avance el
    tick el frame que cierra la ultima rodaja (Sol 1). La r7 la media en el tick, con un frame de holgura, y ninguna de
    esas tres causas cabe en un frame.

    Devuelve un dict:
    - "running": (frame_done, done_ms, enq_t_ms) de cada job_read en running que acredita (pedido y respuesta del
      trabajo, _job_read_response_is_for) encolado antes de la primera consulta terminal que acredita, ordenados por el
      t_ms de su encolado (a igualdad, por su posicion en el bridge): la cadencia es del reloj del runner, no del orden
      de las lineas del fichero, que en una traza real es el mismo;
    - "terminal_enq_t_ms": t_ms del encolado de esa primera consulta terminal, la de encolado mas temprano (None si no
      la hay), y "terminal": su frame_done, su done_ms y su cabecera (num);
    - "start_t_ms": t_ms del resultado de env_watch_start, desde el que el runner puede consultar (necesita el job);
    - "unaccredited": hay alguna respuesta done de job_read pedida para el trabajo que no se identifica con el, y
      "unaccredited_terminal": alguna de esas ve un estado terminal (una pagina terminal que no acredita);
    - Ronda 9: "running" y "terminal" son solo de la pagina 0 (Sol 3, _job_read_is_page_0), y "terminal_pages" trae el
      frame_done, el done_ms y la cabecera de cada pagina terminal que acredita, de cualquier pagina (MEN 6).

    La regla (ENV-02 en partida) mira la secuencia inicio, consultas en running, primera terminal:
    - ningun hueco entre encolados consecutivos pasa de 5000 ms y la tolerancia fija de encolado; si no, falta una
      consulta y ENV-02 sale missing, nunca pass;
    - una rodaja sin consulta en running dentro (por frame_done) queda cubierta si la consulta anterior a la rodaja y la
      siguiente de la secuencia (la terminal, para la rodaja que acaba en FINAL) cumplen ese hueco.

    La tolerancia (_RUNNING_READ_ENQUEUE_TOL_MS) es fija y no sale de los frames. Una consulta omitida deja un hueco de dos
    periodos (unos 10000 ms), asi que cualquier tolerancia por debajo de un periodo la caza (Sol 2). La de 1000 ms es la
    cota de un frame que el brief ya usa (slice_max_dt_ms <= 1000, ENV-02(c)); cubre el retraso con que el runner
    despierta y encola (planificador, GIL, los dos peers en la misma maquina) y las trazas honestas de la suite, cuyo
    constructor encola la consulta terminal en FINAL + 10 ms, hasta 810 ms despues de su plazo
    (r7_final_5500ms_with_1000ms_final_frame). Deja las anclas a menos de 6 s en el reloj del runner, frente a los ~30 s
    que admitia la regla de la r6 entre dos rodajas largas. Una consulta procesada con retraso no rompe la cadencia; el
    hueco sin anclas en el tick queda por debajo de dos periodos, como en la r7."""
    out = {
        "running": [],
        "start_t_ms": None,
        "terminal_enq_t_ms": None,
        "terminal": None,
        "terminal_pages": [],
        "unaccredited": False,
        "unaccredited_terminal": False,
    }
    if not isinstance(watch_op_id, str) or not watch_op_id:
        return out
    w_res, _w_err = _resolve_op(idx, watch_op_id)
    if w_res is None or w_res["status"] != "done" or not w_res["payload_valid"]:
        return out
    out["start_t_ms"] = float(w_res["res_t_ms"])
    job_id = str(w_res["payload"]["str"].get("job") or watch_op_id)
    running: list[tuple[float, int, float, float]] = []
    terminals: list[tuple[float, int, float, float, dict]] = []
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") != "job_read":
            continue
        s_map, n_map = _unpack_enq_args(enq_ev)
        if s_map.get("job") != job_id:
            continue
        jr, _jr_err = _resolve_op(idx, str(enq_ev.get("op_id")))
        if jr is None or jr["status"] != "done" or not jr["payload_valid"]:
            continue
        state = str(jr["payload"]["str"].get("state") or "")
        if not _job_read_response_is_for(jr, job_id):
            out["unaccredited"] = True
            if state in f03_common.TERMINAL_JOB_STATES:
                out["unaccredited_terminal"] = True
            continue
        key = (float(jr["enq_t_ms"]), int(enq_ev.get("_bridge_pos", -1)))
        if state in f03_common.TERMINAL_JOB_STATES:
            # Ronda 9 (MEN 6 de Sol): todas las paginas terminales que acreditan, para contrastar cada una con FINAL.
            out["terminal_pages"].append(
                {"frame_done": float(jr["frame_done"]), "done_ms": float(jr["done_ms"]), "num": jr["payload"]["num"]}
            )
        # Ronda 9 (Sol 3): la cadencia es la de la pagina 0 (brief §4 S1, :110). Una consulta de otra pagina no ocupa el
        # lugar de un sondeo, aunque sea del trabajo y en running; sus filas siguen pasando por el ancla de la r5.
        if not _job_read_is_page_0(n_map, jr):
            continue
        if state == "running":
            running.append(key + (float(jr["frame_done"]), float(jr["done_ms"])))
        elif state in f03_common.TERMINAL_JOB_STATES:
            terminals.append(key + (float(jr["frame_done"]), float(jr["done_ms"]), jr["payload"]["num"]))
    if terminals:
        first = min(terminals, key=lambda t: (t[0], t[1]))
        out["terminal_enq_t_ms"] = first[0]
        out["terminal"] = {"enq_t_ms": first[0], "frame_done": first[2], "done_ms": first[3], "num": first[4]}
        running = [r for r in running if (r[0], r[1]) < (first[0], first[1])]
    out["running"] = [(frame_done, done_ms, enq_t_ms) for enq_t_ms, _pos, frame_done, done_ms in sorted(running)]
    return out


# Ronda 8 (punto 5): holgura entre el done_ms de un sobre (o el end_tick_ms de la cabecera de job_read) y el tick_ms de
# una fila del mismo frame: la de ENV-01 entre el tick_ms del payload y el done_ms del sobre (Ronda 5, C4).
_TERMINAL_CLOCK_TOL_MS = 50.0


def _terminal_job_read_final_violation(cad: dict, last_row: dict) -> str:
    """Ronda 8 (punto 5 del encargo, F1 de la pasada conf6): en partida, la primera consulta que ve el trabajo terminado
    (la de _watch_job_read_cadence, que acredita) no es anterior a la fila FINAL.

    La sonda emite FINAL y llama a EndJob en el mismo OnTick (brief §3.2 watch(3), :96), y EndJob fija el estado
    terminal y end_tick_ms = NowMs() en ese frame (DSBX_QA_Jobs.c:379-397). Un job_read corre en ProcessStep, despues del
    OnTick de su frame (el ancla de la r5), asi que el que ve el trabajo terminado se procesa en el frame de FINAL o
    despues: frame_done >= frame de FINAL y done_ms (NowMs() de ese frame) >= tick_ms de FINAL. Si la cabecera publica
    end_tick_ms (0.0 en running y > 0 en un trabajo terminal, plans/2026-11-14-m1-f0.3-0-brief.md:161 y :178; la sonda
    lo publica, DSBX_QA_Probe.c:1584 y :1592), tampoco es anterior al tick_ms de FINAL, y eso no depende de cuando llegue
    la consulta. Una sonda que cierra el trabajo antes y escribe en FINAL el frame o el tick que tocarian (por ejemplo,
    origin + duration como tick al cumplirse solo la integracion) lo incumple: fail. Los relojes se comparan con la
    holgura del sobre de ENV-01 (50 ms, C4); los frames, exactos."""
    term = cad.get("terminal")
    if term is None or float(last_row["row_kind_n"]) != ROW_KIND_FINAL:
        return ""
    final_frame = float(last_row["frame"])
    final_tick = float(last_row["tick_ms"])
    # Ronda 9 (MEN 6 de Sol): cada pagina terminal que acredita, no solo la primera consulta terminal. Todas se procesan
    # con el trabajo ya terminado (sobre en el frame de FINAL o despues) y todas publican el end_tick_ms que EndJob fija
    # una sola vez (DSBX_QA_Jobs.c:381 y :397) y la sonda copia en cada pagina (DSBX_QA_Probe.c:1584 y :1592): el mismo
    # en todas, y el de FINAL, porque EndJob corre en el OnTick que emite FINAL (brief :96) y los dos son
    # GetTickTime() * 1000 de ese frame (NowMs, DSBX_QA_Probe.c:356-358; tick_ms de la fila, brief §3.1). Con la holgura
    # del sobre (50 ms) a los dos lados. Una pagina que no publica end_tick_ms no se compara (la r8 tampoco lo exigia).
    pages = [term] + list(cad.get("terminal_pages") or [])
    for page in pages:
        if page["frame_done"] < final_frame or page["done_ms"] < final_tick - _TERMINAL_CLOCK_TOL_MS:
            return "terminal_job_read_before_final_row"
    end_ticks: list[float] = []
    for page in pages:
        end_tick = page["num"].get("end_tick_ms")
        if not _is_finite_number(end_tick) or float(end_tick) <= 0.0:
            continue
        if float(end_tick) < final_tick - _TERMINAL_CLOCK_TOL_MS:
            return "job_end_tick_before_final_row"
        if float(end_tick) > final_tick + _TERMINAL_CLOCK_TOL_MS:
            return "job_end_tick_after_final_row"
        end_ticks.append(float(end_tick))
    if len(set(end_ticks)) > 1:
        return "job_end_tick_differs_between_pages"
    return ""


def _cadence_sequence(cad: dict) -> list[float]:
    """Ronda 8: t_ms de los encolados de la secuencia de la cadencia: las consultas en running que acreditan, en el orden
    de sus encolados, y la primera terminal que acredita."""
    seq = [m[2] for m in cad["running"]]
    if cad["terminal_enq_t_ms"] is not None:
        seq.append(float(cad["terminal_enq_t_ms"]))
    return seq


def _cadence_us(t_ms) -> int | float:
    """Ronda 11 (hallazgo 1 de Sol sobre 1b3c34c, LAST_sol_s_tiempo_conf9.md): un t_ms de la cadencia en microsegundos
    enteros, la resolucion del puente, que sella round((monotonic_ns - t0) / 1e6, 3) (bridge_qa.py:329). Un sello mas
    fino se redondea al microsegundo. Asi dos limites que coinciden en microsegundos son iguales, sin el error de la
    aproximacion binaria del float. Un valor no finito se devuelve tal cual, como float: sus comparaciones con enteros
    dan lo mismo que antes en float."""
    x = float(t_ms)
    if not math.isfinite(x):
        return x
    us = x * 1000.0
    return round(us) if math.isfinite(us) else round(x) * 1000


def _cadence_us_diff(t_ms, t0_ms) -> int | float:
    """Ronda 12: t_ms - t0_ms en microsegundos enteros (_cadence_us de cada sello). Si alguno no es finito, la resta
    en float de los dos, que no es finita y compara con un entero como antes en float: asi un sello enorme junto a
    uno no finito no lanza OverflowError al mezclar un entero sin cota con un float."""
    a, b = _cadence_us(t_ms), _cadence_us(t0_ms)
    if isinstance(a, int) and isinstance(b, int):
        return a - b
    return float(t_ms) - float(t0_ms)


def _cadence_gap_detail(cad: dict) -> str:
    """Ronda 8 (Sol 2: una consulta que falta da missing, nunca pass): primer hueco de la secuencia inicio (resultado de
    env_watch_start), consultas en running, primera terminal que pasa de 5000 ms y la tolerancia de encolado. El detalle
    dice cuantas consultas acreditadas van antes del hueco (0: desde el arranque del trabajo). Ronda 11: los t_ms se
    comparan en microsegundos enteros (_cadence_us), asi que un hueco de 6000 ms justos no pasa del limite."""
    limit = _cadence_us(_RUNNING_READ_CADENCE_MS) + _cadence_us(_RUNNING_READ_ENQUEUE_TOL_MS)
    seq = _cadence_sequence(cad)
    if cad["terminal_enq_t_ms"] is None:
        return f"running_job_read_cadence_gap_after_{len(cad['running'])}"
    points = [_cadence_us(t) for t in ([cad["start_t_ms"]] if cad["start_t_ms"] is not None else []) + seq]
    offset = 0 if cad["start_t_ms"] is not None else 1
    for i in range(1, len(points)):
        if points[i] - points[i - 1] > limit:
            return f"running_job_read_cadence_gap_after_{i - 1 + offset}"
    return ""


def _cadence_deadline_detail(cad: dict) -> str:
    """Ronda 9 (Sol 3, cambio 4 de Sol) y ronda 10 (hallazgo 1 de Sol sobre 7573d0d, la fase de los vencimientos): cada
    vencimiento de una misma serie de 5000 ms tiene su consulta de la pagina 0, con la tolerancia aplicada a cada
    vencimiento y no a cada hueco, para que no se acumule, y la fase de la serie es libre dentro del primer periodo.

    El brief fija el periodo de los sondeos (5000 ms, §4 S1, :110) y el runner lo cumple por plazo fijo en su reloj, el
    del bridge (contrato de la r7). La fase no la fija: el runner empieza a sondear cuando tiene el job, desde el
    resultado de env_watch_start (S). Regla de la r10: existe una fase comun phi tal que
    - S <= phi <= S + 5000 ms + la tolerancia: el primer vencimiento cae en el primer periodo desde el arranque, con la
      cota que la r9 daba a la primera consulta. La primera consulta en running, e_1, sigue acotada como en la r9 y en
      el hueco de la r8: si e_1 - S pasa de 5000 ms y la tolerancia, falta la primera
      (running_job_read_cadence_gap_after_0);
    - cada vencimiento D_k = phi + 5000 k (k >= 0) cuya ventana se cerro antes de que se encolara la primera consulta
      terminal (D_k + tolerancia < su encolado: el criterio de fin de la r9) tiene una consulta de la pagina 0 en
      running, del trabajo y con su respuesta acreditada (_watch_job_read_cadence), encolada en [D_k - tolerancia, D_k +
      tolerancia]. Cada vencimiento tiene la suya: con la tolerancia por debajo de medio periodo, las ventanas de una
      misma phi no se solapan, asi que una consulta no sirve a dos vencimientos.
    Si no existe ninguna phi, falta: missing running_job_read_cadence_gap_after_N, nunca pass. N se cuenta como en la
    r9: las consultas encoladas antes de la ventana del primer vencimiento sin consulta de la serie que sale de la
    primera consulta (phi = e_1). Esa serie es una de las candidatas, asi que, si no vale ninguna phi, tampoco vale
    ella.

    Por que (Sol, conf8 sobre 7573d0d, hallazgo 1 y «Fase de los vencimientos»): la r9 anclaba la fase en la primera
    consulta (D_k = e_1 + 5000 k), y una primera que llega tarde dentro de su tolerancia arrastra todos los
    vencimientos. En diag, con plazos S + 5000 k, la primera desplazada +900 ms y la tercera -500 ms (S + 5900, 10000,
    14500, 20000...), con los resultados en orden y una sola orden en vuelo, la r9 esperaba la tercera en S + 15900 y
    daba missing(running_job_read_cadence_gap_after_3): un INCONCLUSO falso sobre evidencia valida, porque con phi en
    [S + 4900, S + 5500] cada vencimiento tiene su consulta a 1000 ms o menos. Una fase libre dentro del primer periodo
    es compatible con el brief (:110, :143) si existe una fase comun compatible con todas las ventanas. La lectura
    literal, S + 5000 k (phi = S), daria INCONCLUSO en trazas honestas que sondean con otra fase dentro del periodo
    (_encargo/r9/cual_rompe_s_salida.txt).

    Lo que la r9 aceptaba se sigue aceptando: primero se mira la serie de la r9 (phi = e_1, con su mismo calculo), y si
    cubre cada vencimiento no hace falta buscar; es una fase comun (si e_1 < S, tambien lo es e_1 mas los periodos
    enteros que la lleven a [S, S + 5000]). Si no la cubre, se busca phi de forma exacta, sin barrido. Para una
    asignacion de consultas a vencimientos, las phi validas son la interseccion de los intervalos [e - 5000 k - tol,
    e - 5000 k + tol] con [S, S + 5000 + tol] y con el tramo en que el numero de vencimientos exigidos no cambia (cambia
    en phi = encolado terminal - tol - 5000 k). Si esa interseccion no es vacia, contiene su extremo inferior, que es S
    o uno de esos puntos. Basta, pues, con probar cada extremo que cae en [S, S + 5000 + tol], con aritmetica exacta en
    microsegundos enteros.

    Ronda 11 (hallazgo 1 de Sol sobre 1b3c34c, LAST_sol_s_tiempo_conf9.md): toda la cadencia (la cota de la primera
    consulta, la serie de la r9, la busqueda de phi y el criterio de fin) compara los t_ms en microsegundos enteros, la
    resolucion del puente (bridge_qa.py:329, round(..., 3)); un sello mas fino se redondea al microsegundo
    (_cadence_us). La r10 los pasaba a Fraction desde el float, que conserva la aproximacion binaria y separa dos
    limites que coinciden en microsegundos: en diag, con el primer plazo en S + 4900, la consulta 30 a +1050 ms y +0,002
    ms en todos los t_ms del puente, la 3 (15957.002) y la 30 (152957.002) fijan la misma phi, 6957.002, en el borde de
    sus ventanas, y daba missing (running_job_read_cadence_gap_after_3): un INCONCLUSO falso. Los operadores no cambian
    de sentido: un empate exacto en microsegundos se trata como uno de sellos enteros (las ventanas y el primer periodo
    son cerrados, y no se exige el vencimiento cuya ventana se cierra justo en el encolado terminal).

    La tolerancia es la de la r8 (_RUNNING_READ_ENQUEUE_TOL_MS, 1000 ms: la cota de un frame del brief, slice_max_dt_ms
    <= 1000, ENV-02(c), :143), por vencimiento. Cubre el retraso con que el runner despierta y encola, y que las ayudas
    sinteticas sellen el encolado en el tick del frame que procesa la consulta. Con un periodo de 5900 ms hay menos
    consultas que vencimientos y no vale ninguna phi; la r8, que aplicaba la tolerancia a cada hueco, la acumulaba
    durante los cinco minutos. Una consulta de otra pagina no cuenta (_job_read_is_page_0). La regla del hueco de la r8
    (_cadence_gap_detail) se sigue aplicando."""
    start = cad.get("start_t_ms")
    term = cad.get("terminal_enq_t_ms")
    enqs = [_cadence_us(m[2]) for m in cad["running"]]
    if start is None or term is None or not enqs or not math.isfinite(float(term)):
        return ""
    # Ronda 11: todo en microsegundos enteros (_cadence_us), los t_ms y las dos constantes.
    tol = _cadence_us(_RUNNING_READ_ENQUEUE_TOL_MS)
    period = _cadence_us(_RUNNING_READ_CADENCE_MS)
    start_us, end = _cadence_us(start), _cadence_us(term)
    first = enqs[0]
    if first - start_us > period + tol:
        return "running_job_read_cadence_gap_after_0"
    # La serie de la r9 (phi = e_1), con su mismo calculo: si cubre cada vencimiento, pass; si no, da el detalle.
    detail = ""
    k = 1
    while True:
        due = first + period * k
        if due + tol >= end:
            break
        if not any(due - tol <= e <= due + tol for e in enqs):
            detail = f"running_job_read_cadence_gap_after_{sum(1 for e in enqs if e < due - tol)}"
            break
        k += 1
    if not detail or not math.isfinite(start_us) or not all(math.isfinite(e) for e in enqs):
        return detail
    # Ronda 10: otra fase comun en [S, S + 5000 + tol], probada en los extremos de los intervalos, sin redondeo. Ronda
    # 11: con enteros; a // b es el suelo exacto de a / b, y -((-a) // b), el techo.
    q = sorted(enqs)
    lo = start_us
    hi = lo + period + tol

    def every_deadline_has_its_read(phi: int) -> bool:
        i = 0
        n = 0
        while phi + period * n + tol < end:
            due_n = phi + period * n
            while i < len(q) and q[i] < due_n - tol:
                i += 1
            if i == len(q) or q[i] > due_n + tol:
                return False
            i += 1  # la consulta de este vencimiento no sirve a otro
            n += 1
        return True

    cands = {lo, hi}
    for e in q:
        for n in range(max(0, -((hi - e + tol) // period)), (e + tol - lo) // period + 1):
            cands.update(c for c in (e - period * n - tol, e - period * n + tol) if lo <= c <= hi)
    for n in range(max(0, -((hi - end + tol) // period)), (end - tol - lo) // period + 1):
        c = end - tol - period * n
        if lo <= c <= hi:
            cands.add(c)
    if any(every_deadline_has_its_read(phi) for phi in sorted(cands)):
        return ""
    return detail


def _window_result_nums(idx: dict, set_op_id: str | None) -> list[dict]:
    """Ronda 5: payloads de los resultados env_set/env_read del server en la ventana de un env_set (el propio env_set y
    las ordenes hasta el env_set siguiente encolado al server), en orden del bridge, con status done y 24 escalares."""
    if not isinstance(set_op_id, str) or not set_op_id:
        return []
    srv = [
        e for e in idx["enq_list"] if e.get("peer") == "server" and e.get("verb") in ("env_set", "env_read")
    ]
    out: list[dict] = []
    started = False
    for enq_ev in srv:
        op_id = str(enq_ev.get("op_id"))
        if op_id == set_op_id:
            started = True
        elif started and enq_ev.get("verb") == "env_set":
            break
        if not started:
            continue
        ro, _err = _resolve_op(idx, op_id)
        if ro is None or ro["status"] != "done" or not ro["payload_valid"]:
            continue
        num = ro["payload"]["num"]
        if _has_exact_24_scalars(num):
            out.append(num)
    return out


def _running_job_read_anchor_violation(idx: dict, watch_op_id: str | None, watch_rows: list[dict]) -> str:
    """Ronda 5 (C3): en partida, las filas casan con los job_read del trabajo hechos en running.

    Un job_read del frame F (frame_done = m_Frame, DSBX_QA_Probe.c:1272) corre en ProcessStep, despues del OnTick de F
    (:1076-1081 y :1124), asi que ve todas las filas emitidas hasta F y ninguna de un frame posterior: sus rows_total_n
    filas son de frames <= F y la siguiente, de un frame > F. Las filas que devolvio no cambian despues (mismo seq_n,
    mismos valores en la pagina terminal)."""
    if not isinstance(watch_op_id, str) or not watch_op_id:
        return ""
    w_res, _w_err = _resolve_op(idx, watch_op_id)
    if w_res is None or w_res["status"] != "done" or not w_res["payload_valid"]:
        return ""
    job_id = str(w_res["payload"]["str"].get("job") or watch_op_id)
    total = len(watch_rows)
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("peer") != "server" or enq_ev.get("verb") != "job_read":
            continue
        s_map, _n_map = _unpack_enq_args(enq_ev)
        if s_map.get("job") != job_id:
            continue
        jr, _jr_err = _resolve_op(idx, str(enq_ev.get("op_id")))
        if jr is None or jr["status"] != "done" or not jr["payload_valid"]:
            continue
        unp = jr["payload"]
        if str(unp["str"].get("state") or "") != "running":
            continue
        seen_n = unp["num"].get("rows_total_n")
        if not _is_exact_int_number(seen_n) or not (0 <= int(float(seen_n)) <= total):
            return "watch_rows_not_anchored_to_running_job_read"
        seen = int(float(seen_n))
        frame_done = float(jr["frame_done"])
        if seen >= 1 and float(watch_rows[seen - 1]["frame"]) > frame_done:
            return "watch_rows_not_anchored_to_running_job_read"
        if seen < total and float(watch_rows[seen]["frame"]) <= frame_done:
            return "watch_rows_not_anchored_to_running_job_read"
        for row in unp["rows"]:
            pos = row.get("seq_n")
            if not _is_exact_int_number(pos) or not (0 <= int(float(pos)) < seen) or watch_rows[int(float(pos))] != row:
                return "watch_rows_changed_after_running_job_read"
    return ""


def _eval_env_02(idx: dict, ops: dict, cases: dict, build: str) -> tuple[dict, dict]:
    metrics: dict = {}
    pa_id = ops.get("preset_a_set_op_id")
    if not pa_id:
        return _chk("ENV-02", "missing", "missing_preset_a_set"), metrics
    pa_set, err_pa = _resolve_op(idx, pa_id)
    if pa_set is None:
        return _chk("ENV-02", "missing", err_pa), metrics
    if pa_set["status"] != "done" or not pa_set["payload_valid"]:
        return _chk("ENV-02", "fail", "preset_a_set_not_done"), metrics

    pa_num = pa_set["payload"]["num"]
    if _is_label_only_num(pa_num):
        return _chk("ENV-02", "missing", "label_only_preset_a_set"), metrics
    if not _has_exact_24_scalars(pa_num):
        return _chk("ENV-02", "fail", "bad_preset_a_set_24_keys"), metrics

    set_tick_ms = float(pa_num["set_tick_ms"])
    set_frame = float(pa_num["frame"])
    # Ronda 4 (C2, E9): el plazo de convergencia se mide desde la marca de preset_a_set, que no puede ser posterior a la
    # lectura de reloj de su propio resultado.
    if set_tick_ms > float(pa_num["tick_ms"]):
        return _chk("ENV-02", "fail", "preset_a_set_mark_after_own_tick"), metrics
    # Ronda 4 (S1/C1): la receta que certifica ENV-02 es la que se encolo. preset_a_set lleva la solicitud del brief
    # (preset_a, §7: min_dur_s = 0.0, ft_min_s = 60.0, ft_max_s = 120.0, time_mult = 1.0...), en forma efectiva.
    if not _set_request_is_brief(idx, ops, "preset_a_set_op_id", cases):
        return _chk("ENV-02", "fail", "preset_a_set_request_not_brief"), metrics

    watch_meta, watch_rows, watch_err = _collect_watch_pages(idx, ops.get("watch_op_id"))
    if watch_err:
        if watch_err.startswith("tech:"):
            return _chk("ENV-02", "missing", watch_err.split(":", 1)[1]), metrics
        if watch_err in _WATCH_ERR_MISSING:
            return _chk("ENV-02", "missing", watch_err), metrics
        return _chk("ENV-02", "fail", watch_err), metrics
    assert watch_meta is not None

    for idx_r, row in enumerate(watch_rows):
        if _is_label_only_num(row):
            return _chk("ENV-02", "missing", "label_only_watch_row"), metrics
        if set(row.keys()) != ENV_WATCH_COLS_SET or not all(_is_finite_number(row[c]) for c in ENV_WATCH_COLS):
            return _chk("ENV-02", "fail", "bad_watch_row_35_cols"), metrics
        if not _is_exact_int_number(row["seq_n"]) or int(float(row["seq_n"])) != idx_r:
            return _chk("ENV-02", "fail", "watch_seq_mismatch"), metrics
        if float(row["row_kind_n"]) not in VALID_ROW_KINDS:
            return _chk("ENV-02", "fail", "invalid_row_kind"), metrics
        # Ronda 6 (Claude 3): los booleanos de la fila (brief §3.1) valen 0.0 o 1.0.
        if any(float(row[k]) not in (0.0, 1.0) for k in _ROW_BOOL_KEYS):
            return _chk("ENV-02", "fail", f"watch_row_boolean_out_of_domain_at_seq_{idx_r}"), metrics

    # (a) Convergencia (row_kind_n == 1.0 CONV) en <= 1000.0 ms
    if any(float(r["row_kind_n"]) == ROW_KIND_CONV_TIMEOUT for r in watch_rows):
        return _chk("ENV-02", "fail", "conv_timeout_row"), metrics

    conv_indices = [i for i, r in enumerate(watch_rows) if float(r["row_kind_n"]) == ROW_KIND_CONV]
    if len(conv_indices) > 1:
        return _chk("ENV-02", "fail", "multiple_conv_rows"), metrics
    if not conv_indices:
        if any(
            (float(r["tick_ms"]) - set_tick_ms) > 1000.0 or float(r["dtsum_ms"]) > 1000.0
            for r in watch_rows
        ):
            return _chk("ENV-02", "fail", "conv_budget_exceeded_without_conv"), metrics
        return _chk("ENV-02", "missing", "trace_ended_before_conv"), metrics

    conv_idx = conv_indices[0]
    conv_row = watch_rows[conv_idx]
    # Ronda 4 (C6): antes de CONV caben INIT y, dentro del plazo, filas EVENT (el disparo EVENT de §3.2(3) no se limita a
    # la fase 2). Ninguna cuenta para el sostenimiento, que empieza en CONV.
    for pre_r in watch_rows[:conv_idx]:
        if float(pre_r["row_kind_n"]) not in (ROW_KIND_INIT, ROW_KIND_EVENT):
            return _chk("ENV-02", "fail", "non_init_row_before_conv"), metrics
        if (float(pre_r["tick_ms"]) - set_tick_ms) > 1000.0 or float(pre_r["dtsum_ms"]) > 1000.0:
            return _chk("ENV-02", "fail", "init_row_exceeded_conv_budget"), metrics

    conv_tick_ms = float(conv_row["tick_ms"])
    conv_dtsum_ms = float(conv_row["dtsum_ms"])
    conv_frame = float(conv_row["frame"])
    if not (0.0 <= conv_tick_ms - set_tick_ms <= 1000.0) or not (0.0 <= conv_dtsum_ms <= 1000.0):
        return _chk("ENV-02", "fail", "conv_row_outside_1000ms_budget"), metrics
    # Ronda 6 (Sol 1 = Claude 2): la fila CONV declara la convergencia en su frame, asi que sus lecturas cumplen el
    # predicado de §3.2(6) (actual frente a forecast, clima congelado, sin clima de mision).
    if not _conv_predicate_holds(conv_row):
        return _chk("ENV-02", "fail", "conv_row_predicate_not_met"), metrics

    # (b) Sostenimiento post-convergencia (ignora INIT 0.0, evalua CONV 1.0 y posteriores 3.0, 4.0, 5.0)
    for pos_r in range(conv_idx, len(watch_rows)):
        row = watch_rows[pos_r]
        rk = float(row["row_kind_n"])
        if pos_r > conv_idx and rk not in (ROW_KIND_PERIODIC, ROW_KIND_EVENT, ROW_KIND_FINAL):
            return _chk("ENV-02", "fail", "unexpected_row_kind_after_conv"), metrics
        if float(row["tick_ms"]) < conv_tick_ms or float(row["dtsum_ms"]) < conv_dtsum_ms:
            return _chk("ENV-02", "fail", "row_clock_before_conv"), metrics

        if (
            abs(float(row["overcast_actual"]) - 0.85) > 0.01
            or abs(float(row["fog_actual"]) - 0.25) > 0.01
            or abs(float(row["rain_actual"]) - 0.60) > 0.01
            or float(row["weather_frozen_b"]) != 1.0
            or float(row["mission_weather_b"]) != 0.0
        ):
            return _chk("ENV-02", "fail", f"point_weather_violation_at_seq_{pos_r}"), metrics

        if (
            float(row["ov_min"]) > float(row["ov_max"])
            or abs(float(row["ov_min"]) - 0.85) > 0.01
            or abs(float(row["ov_max"]) - 0.85) > 0.01
            or float(row["fog_min"]) > float(row["fog_max"])
            or abs(float(row["fog_min"]) - 0.25) > 0.01
            or abs(float(row["fog_max"]) - 0.25) > 0.01
            or float(row["rain_min"]) > float(row["rain_max"])
            or abs(float(row["rain_min"]) - 0.60) > 0.01
            or abs(float(row["rain_max"]) - 0.60) > 0.01
            or float(row["frozen_min_b"]) != 1.0
            or float(row["mission_max_b"]) != 0.0
        ):
            return _chk("ENV-02", "fail", f"slice_extrema_violation_at_seq_{pos_r}"), metrics

    # Comprobar coherencia con s1_end_read
    end_id = ops.get("s1_end_read_op_id")
    if not end_id:
        return _chk("ENV-02", "missing", "missing_s1_end_read"), metrics
    s1_end, err_end = _resolve_op(idx, end_id)
    if s1_end is None:
        return _chk("ENV-02", "missing", err_end), metrics
    if s1_end["verb"] != "env_read" or s1_end["op_id"] == pa_set["op_id"]:
        return _chk("ENV-02", "missing", "missing_independent_s1_end_read"), metrics
    if s1_end["status"] != "done" or not s1_end["payload_valid"]:
        return _chk("ENV-02", "fail", "s1_end_read_not_done"), metrics

    end_num = s1_end["payload"]["num"]
    if _is_label_only_num(end_num):
        return _chk("ENV-02", "missing", "label_only_s1_end_read"), metrics
    if not _has_exact_24_scalars(end_num):
        return _chk("ENV-02", "fail", "bad_s1_end_read_24_keys"), metrics

    if (
        float(end_num["conv_b"]) != 1.0
        or not math.isclose(float(end_num["conv_tick_ms"]), conv_tick_ms, abs_tol=1e-3)
        or not math.isclose(float(end_num["conv_dtsum_ms"]), conv_dtsum_ms, abs_tol=1e-3)
        or abs(float(end_num["overcast_actual"]) - 0.85) > 0.01
        or abs(float(end_num["fog_actual"]) - 0.25) > 0.01
        or abs(float(end_num["rain_actual"]) - 0.60) > 0.01
        or float(end_num["weather_frozen_b"]) != 1.0
        or float(end_num["mission_weather_b"]) != 0.0
    ):
        return _chk("ENV-02", "fail", "s1_end_read_mismatch"), metrics

    # Ronda 4 (S2, C7): la cobertura por frames se ata a lecturas independientes del trabajo. La fila CONV es el frame que
    # publica s1_end_read como conv_frame; la fila seq 0 es la del frame de preset_a_set (brief §3.2 watch(2)); y todas
    # las filas quedan entre la aplicacion (frame y marca de preset_a_set) y la lectura de cierre (frame y tick de
    # s1_end_read).
    if float(end_num["conv_frame"]) != conv_frame:
        return _chk("ENV-02", "fail", "s1_end_read_conv_frame_mismatch"), metrics
    if float(watch_rows[0]["frame"]) != set_frame:
        return _chk("ENV-02", "fail", "seq0_not_in_preset_a_set_frame"), metrics
    end_frame = float(end_num["frame"])
    end_tick = float(end_num["tick_ms"])
    for pos_r, row in enumerate(watch_rows):
        if not (set_frame <= float(row["frame"]) <= end_frame) or not (
            set_tick_ms <= float(row["tick_ms"]) <= end_tick
        ):
            return _chk("ENV-02", "fail", f"watch_row_outside_set_and_end_read_at_seq_{pos_r}"), metrics

    # Ronda 5 (C1): las filas, en orden de seq_n, no retroceden en frame, tick_ms ni dtsum_ms (todas, no solo
    # PERIODIC/FINAL: el bufer se llena frame a frame en OnTick).
    for pos_r in range(1, len(watch_rows)):
        prev_r = watch_rows[pos_r - 1]
        row = watch_rows[pos_r]
        if any(float(row[k]) < float(prev_r[k]) for k in ("frame", "tick_ms", "dtsum_ms")):
            return _chk("ENV-02", "fail", f"watch_rows_clock_regressed_at_seq_{pos_r}"), metrics

    # Ronda 5 (S1 de Sol, C2): la fila seq_n == 0 es la observacion de preset_a_set en su frame (brief §3.2(6) y watch(2)):
    # CONV si y solo si el resultado publica conv_b == 1.0, con su tick, dtsum_ms == 0.0 (m_LastSetDtSumMs recien puesto a
    # 0.0) y sus mismas lecturas.
    seq0 = watch_rows[0]
    pa_conv_b = float(pa_num["conv_b"])
    seq0_kind = float(seq0["row_kind_n"])
    if (pa_conv_b == 1.0) != (seq0_kind == ROW_KIND_CONV) or (pa_conv_b != 1.0 and seq0_kind != ROW_KIND_INIT):
        return _chk("ENV-02", "fail", "seq0_kind_contradicts_preset_a_set"), metrics
    if (
        abs(float(seq0["tick_ms"]) - float(pa_num["tick_ms"])) > _f32_ulp(float(pa_num["tick_ms"]))
        or float(seq0["dtsum_ms"]) != 0.0
        or not _same_observation(seq0, pa_num)
    ):
        return _chk("ENV-02", "fail", "seq0_readings_not_preset_a_set"), metrics

    # Ronda 5 (C1, C2, S1 de Sol): toda convergencia declarada en la ventana de preset_a_set (la fila CONV y el
    # conv_frame/conv_tick_ms de los resultados con conv_b == 1.0) cae en un frame estrictamente posterior y en un tick no
    # anterior a toda observacion sin converger de la misma ventana: las filas anteriores a CONV y los resultados con
    # conv_b != 1.0 (Ronda 6, Claude 3: todo valor distinto de 1 es una observacion sin converger), incluido el de
    # preset_a_set. Una fila EVENT del frame de CONV con sus mismas lecturas no es una observacion sin converger. Los
    # pares entre resultados los mira tambien ENV-04; aqui se cruzan con las filas.
    unconv_obs: list[tuple[float, float]] = []
    for pre_r in watch_rows[:conv_idx]:
        if (
            float(pre_r["row_kind_n"]) == ROW_KIND_EVENT
            and float(pre_r["frame"]) == conv_frame
            and float(pre_r["tick_ms"]) == conv_tick_ms
            and _same_observation(pre_r, conv_row)
        ):
            continue
        unconv_obs.append((float(pre_r["tick_ms"]), float(pre_r["frame"])))
    conv_decl: list[tuple[float, float]] = [(conv_tick_ms, conv_frame)]
    for w_num in _window_result_nums(idx, pa_id):
        if float(w_num["conv_b"]) == 1.0:
            conv_decl.append((float(w_num["conv_tick_ms"]), float(w_num["conv_frame"])))
        else:
            unconv_obs.append((float(w_num["tick_ms"]), float(w_num["frame"])))
    if unconv_obs and (
        min(f for _t, f in conv_decl) <= max(f for _t, f in unconv_obs)
        or min(t for t, _f in conv_decl) < max(t for t, _f in unconv_obs)
    ):
        return _chk("ENV-02", "fail", "conv_before_unconverged_observation_in_s1_window"), metrics

    # (c) Cobertura independiente de EVENT y verificacion contra el contador frame (N12, N15, N21)
    periodic_final = [
        r for r in watch_rows[conv_idx + 1 :] if float(r["row_kind_n"]) in (ROW_KIND_PERIODIC, ROW_KIND_FINAL)
    ]
    prev_p_tick = conv_tick_ms
    prev_p_dtsum = conv_dtsum_ms
    prev_p_frame = conv_frame
    for pr in periodic_final:
        if (
            float(pr["tick_ms"]) <= prev_p_tick
            or float(pr["dtsum_ms"]) <= prev_p_dtsum
            or float(pr["frame"]) <= prev_p_frame
        ):
            return _chk("ENV-02", "fail", "constant_or_non_increasing_clock"), metrics
        prev_p_tick = float(pr["tick_ms"])
        prev_p_dtsum = float(pr["dtsum_ms"])
        prev_p_frame = float(pr["frame"])

    # Ronda 6 (punto 6, MENOR de Claude): las faltas de cobertura no cortan la evaluacion. Se anota la primera (el mismo
    # detalle que antes) y se siguen mirando las reglas de fail posteriores; un fail gana (brief §5 ENV-02(c): missing solo
    # si no hay violacion).
    pending_missing = ""
    # Ronda 8 (Sol 3 y Sol 6, ancla de identidad): una respuesta de job_read pedida para el trabajo que no se identifica
    # con el no acredita nada; si la hay, ENV-02 no puede dar pass (missing). No tapa un fail: sus filas siguen pasando
    # por el ancla de la r5.
    # Ronda 9 (Sol 2): el trabajo tiene que ser el que crea la orden de env_watch_start (su op_id); si no, missing.
    if not _watch_job_is_its_op_id(idx, ops.get("watch_op_id")):
        pending_missing = pending_missing or _WATCH_JOB_NOT_ITS_OP_ID
    cadence = _watch_job_read_cadence(idx, ops.get("watch_op_id"))
    if cadence["unaccredited"]:
        pending_missing = pending_missing or _JOB_READ_NOT_FOR_WATCH_JOB
    last_row = watch_rows[-1]
    tick_ms_end = float(last_row["tick_ms"])
    dtsum_ms_end = float(last_row["dtsum_ms"])
    if float(last_row["row_kind_n"]) != ROW_KIND_FINAL:
        pending_missing = pending_missing or "missing_final_row"
    if (tick_ms_end - conv_tick_ms) < 300000.0 or (dtsum_ms_end - conv_dtsum_ms) < 300000.0:
        pending_missing = pending_missing or "sustained_window_shorter_than_300s"
    if len(periodic_final) < 20:
        pending_missing = pending_missing or "fewer_than_20_periodic_rows"

    # Ronda 5 (C3, arbitraje N21: «contra el contador independiente frame»): el avance de frame de las filas entre CONV y
    # FINAL no puede ir a menos de la mitad del ritmo del contador entre preset_a_set y s1_end_read, dos lecturas que no
    # salen del trabajo. El margen absorbe la variacion de fps y el hueco tras FINAL; un muestreador que numera sus propias
    # muestras (1 Hz frente a 10 fps) no cabe. Como el resto de N21, sin cobertura no hay PASA: missing.
    rows_ticks = tick_ms_end - conv_tick_ms
    ind_ticks = end_tick - float(pa_num["tick_ms"])
    rows_frames = float(last_row["frame"]) - conv_frame
    ind_frames = end_frame - set_frame
    if ind_ticks <= 0.0 or rows_ticks <= 0.0 or 2.0 * rows_frames * ind_ticks < ind_frames * rows_ticks:
        pending_missing = pending_missing or "watch_frame_rate_below_independent_counter"

    if build in ("retail", "diag"):
        # Ronda 6 (Claude 1): en partida los job_read en running son obligatorios (brief §4 S1, :110: la pagina 0 cada
        # 5000 ms mientras el trabajo corre). Cada rodaja, de CONV al primer corte y entre cortes consecutivos, tiene al
        # menos uno, contado por el frame_done de su sobre (m_Frame del nucleo). Si falta, la cobertura frente al contador
        # independiente no esta acreditada: missing, nunca pass.
        # Ronda 8 (Sol 1, Sol 2 y N1; sustituye a la ventana en el tick de la r7): la cadencia se mide en los encolados
        # del bridge (_watch_job_read_cadence). Una rodaja sin consulta dentro solo queda cubierta si la consulta en
        # running anterior a la rodaja y la siguiente de la secuencia (la terminal, para la que acaba en FINAL) distan
        # como mucho 5000 ms y la tolerancia de encolado; y ningun hueco de la secuencia pasa de eso (una consulta que
        # falta da missing, nunca pass). Cuentan solo los job_read del mismo trabajo cuya respuesta se identifica con
        # el; las filas siguen saliendo de sus paginas terminales y casando con cada consulta en running (el ancla de
        # abajo), y s1_end_read sigue acotando la fila FINAL y el ritmo de frames.
        run_marks = cadence["running"]
        cad_seq = _cadence_sequence(cadence)
        cad_limit = _RUNNING_READ_CADENCE_MS + _RUNNING_READ_ENQUEUE_TOL_MS
        slice_start = conv_frame
        for pr in periodic_final:
            slice_end = float(pr["frame"])
            if not any(slice_start <= m[0] < slice_end for m in run_marks):
                before = [i for i, m in enumerate(run_marks) if m[0] < slice_start]
                if before:
                    # Ronda 12 (Sol, LAST_sol_s_tiempo_conf10.md): los dos encolados y la cota en us enteros
                    # (_cadence_us), como el hueco de la r8, con <=: un empate exacto en us queda cubierto, como con
                    # sellos enteros, aunque en float la resta pase de 6000 ms (522000,001 y 528000,001, a los dos lados
                    # de 2^19 ms, restaban 6000,000000000058).
                    covered = before[-1] + 1 < len(cad_seq) and (
                        _cadence_us_diff(cad_seq[before[-1] + 1], cad_seq[before[-1]]) <= _cadence_us(cad_limit)
                    )
                else:
                    # Ronda 9 (Sol 4): sin consulta procesada antes de la rodaja, el extremo inicial de la cobertura es
                    # el resultado acreditado de env_watch_start (S), desde el que el runner sondea: la rodaja queda
                    # cubierta si la primera consulta de la secuencia se encolo en el primer vencimiento (S + 5000 ms y
                    # la tolerancia) y la resuelve una respuesta acreditada (solo esas estan en la secuencia). Asi, una
                    # primera consulta que se procesa despues del primer corte (un arranque tardio y un proceso lento)
                    # no deja sin cubrir la primera rodaja si la cadencia se cumple desde el arranque.
                    # Ronda 12 (Sol, conf10): en us enteros, como la de arriba (S en 10500,005 y la primera consulta en
                    # 16500,005 restaban 6000,000000000002 en float).
                    covered = (
                        cadence["start_t_ms"] is not None
                        and bool(cad_seq)
                        and _cadence_us_diff(cad_seq[0], cadence["start_t_ms"]) <= _cadence_us(cad_limit)
                    )
                if not covered:
                    seq_label = int(float(pr["seq_n"]))
                    pending_missing = pending_missing or f"running_job_read_missing_before_seq_{seq_label}"
                    break
            slice_start = slice_end
        cadence_gap = _cadence_gap_detail(cadence)
        if cadence_gap:
            pending_missing = pending_missing or cadence_gap
        # Ronda 9 (Sol 3): ademas, cada vencimiento con su consulta de la pagina 0, sin acumular la tolerancia.
        deadline_gap = _cadence_deadline_detail(cadence)
        if deadline_gap:
            pending_missing = pending_missing or deadline_gap
        # Ronda 5 (C3): cada job_read hecho con el trabajo en running ancla las filas al m_Frame del nucleo.
        anchor_detail = _running_job_read_anchor_violation(idx, ops.get("watch_op_id"), watch_rows)
        if anchor_detail:
            return _chk("ENV-02", "fail", anchor_detail), metrics
        # Ronda 8 (punto 5, F1 de la pasada conf6): la consulta terminal, contra FINAL.
        final_detail = _terminal_job_read_final_violation(cadence, last_row)
        if final_detail:
            return _chk("ENV-02", "fail", final_detail), metrics

    total_slice_dur = sum(float(r["slice_dur_dtsum_ms"]) for r in periodic_final)
    if abs(total_slice_dur - (dtsum_ms_end - conv_dtsum_ms)) > 1.0:
        pending_missing = pending_missing or "slice_dur_sum_mismatch"

    prev_cut_frame = conv_frame
    prev_cut_tick = conv_tick_ms
    prev_cut_dtsum = conv_dtsum_ms
    for pr in periodic_final:
        cur_frame = float(pr["frame"])
        expected_frames = cur_frame - prev_cut_frame
        slice_frames = float(pr["slice_frames_n"])
        slice_dur = float(pr["slice_dur_dtsum_ms"])
        slice_max_dt = float(pr["slice_max_dt_ms"])
        min_frames = max(1, math.floor(10.0 * (slice_dur / 15000.0)))

        # N21: slice_frames_n tiene que ser igual al avance de frame desde el corte periodico anterior
        # (desde CONV para el primero), sin reiniciarlo por EVENT.
        if (
            expected_frames < 1.0
            or not _is_exact_int_number(slice_frames)
            or not _is_exact_int_number(expected_frames)
            or int(slice_frames) != int(expected_frames)
        ):
            pending_missing = pending_missing or "incomplete_frame_coverage"
        elif int(slice_frames) < min_frames:
            pending_missing = pending_missing or "slice_frames_below_minimum"
        if slice_max_dt <= 0.0 or slice_max_dt > 1000.0:
            pending_missing = pending_missing or "slice_max_dt_exceeded"

        # BLOQ 5 y R1.5: la rodaja suma slice_frames_n dt, ninguno mayor que slice_max_dt_ms, asi que su duracion no
        # puede pasar de frames * max_dt. Sin margen porcentual: la unica holgura es el redondeo de la acumulacion en
        # float32 de la sonda (m_LastSetDtSumMs, que en la rodaja llega hasta dtsum_ms de la fila); cada suma redondea
        # como mucho medio ulp y la resta final otro medio (F0.3-0 D11: el cable lleva los float32 completos).
        cur_dtsum = float(pr["dtsum_ms"])
        acc_tol = 0.5 * (slice_frames + 1.0) * _f32_ulp(max(abs(cur_dtsum), abs(slice_dur)))
        if slice_dur > slice_frames * slice_max_dt + acc_tol:
            return _chk("ENV-02", "fail", f"slice_dur_exceeds_frame_maxdt_at_frame_{int(cur_frame)}"), metrics

        # Tambien verificar coherencia con dtsum_ms entre cortes
        expected_dur = cur_dtsum - prev_cut_dtsum
        if abs(slice_dur - expected_dur) > 1.0:
            return _chk("ENV-02", "fail", f"slice_dur_dtsum_mismatch_at_frame_{int(cur_frame)}"), metrics
        
        prev_cut_frame = cur_frame
        prev_cut_tick = float(pr["tick_ms"])
        prev_cut_dtsum = cur_dtsum

    for ev_r in watch_rows:
        if float(ev_r["row_kind_n"]) == ROW_KIND_EVENT:
            if float(ev_r["slice_frames_n"]) != 1.0 or float(ev_r["slice_max_dt_ms"]) > 1000.0:
                pending_missing = pending_missing or "bad_event_row_slice_meta"
                break

    if pending_missing:
        return _chk("ENV-02", "missing", pending_missing), metrics

    # Ronda 4 (S1/C1): la receta publicada sale de la solicitud observada de preset_a_set (ya contrastada con el brief) y
    # de lo observado en la ventana (weather_frozen_b y mission_weather_b); limits y rain_thresholds los fija la extension.
    _pa_s, pa_req = _unpack_enq_args(idx["enq_by_op"].get(str(pa_id)) or {})
    pa_eff = _effective_env_request(pa_req)
    certified_recipe = {
        "forecast_time_limits_s": [pa_eff["ft_min_s"], pa_eff["ft_max_s"]],
        "limits": list(CERTIFIED_WEATHER_RECIPE["limits"]),
        "mission_weather": False,
        "rain_thresholds": list(CERTIFIED_WEATHER_RECIPE["rain_thresholds"]),
        "set_interp_s": pa_eff["interp_s"],
        "set_min_dur_s": pa_eff["min_dur_s"],
        "weather_update_freeze": True,
    }

    metrics = {
        "certified_weather_recipe": certified_recipe,
        "converge_dtsum_ms": conv_dtsum_ms,
        "converge_frames_n": int(round(conv_frame - set_frame)),
        "converge_tick_ms": conv_tick_ms - set_tick_ms,
        "same_frame_converged_b": 1 if (conv_idx == 0 and int(round(conv_frame - set_frame)) == 0) else 0,
    }
    return _chk("ENV-02", "pass", "ok"), metrics


def _eval_env_03(idx: dict, ops: dict, cases: dict) -> dict:
    req_keys = (
        "a_clean_set_op_id",
        "a_clean_read_op_id",
        "b_set_op_id",
        "b_read_op_id",
        "partial_set_op_id",
        "partial_read_op_id",
    )
    resolved: dict[str, dict] = {}
    for k in req_keys:
        oid = ops.get(k)
        if not oid:
            return _chk("ENV-03", "missing", f"missing_{k}")
        ro, err = _resolve_op(idx, oid)
        if ro is None:
            return _chk("ENV-03", "missing", err)
        if ro["status"] != "done" or not ro["payload_valid"]:
            return _chk("ENV-03", "fail", f"{k}_not_done:{ro['status']}/{ro['reason']}")
        num = ro["payload"]["num"]
        if _is_label_only_num(num):
            return _chk("ENV-03", "missing", f"label_only_{k}")
        if not _has_exact_24_scalars(num):
            return _chk("ENV-03", "fail", f"bad_24_keys_{k}")
        resolved[k] = ro

    a_clean_set = resolved["a_clean_set_op_id"]
    a_clean_read = resolved["a_clean_read_op_id"]
    b_set = resolved["b_set_op_id"]
    b_read = resolved["b_read_op_id"]
    partial_set = resolved["partial_set_op_id"]
    partial_read = resolved["partial_read_op_id"]

    for r_op, s_op in ((a_clean_read, a_clean_set), (b_read, b_set), (partial_read, partial_set)):
        if r_op["verb"] != "env_read" or r_op["op_id"] == s_op["op_id"]:
            return _chk("ENV-03", "missing", "missing_post_set_env_read")

    if b_read["op_id"] == partial_read["op_id"]:
        return _chk("ENV-03", "missing", "missing_two_separated_reads_in_s3")

    preset_a = cases["preset_a"]
    preset_b = cases["preset_b"]
    partial_fog = cases["partial_fog"]
    merged_b_fog = {**preset_b, **partial_fog}

    # (a) Restauracion limpia de preset_a al cierre de S1 (posterior a s1_end_read, N17)
    s1_end_id = ops.get("s1_end_read_op_id")
    if s1_end_id:
        s1_end, _ = _resolve_op(idx, s1_end_id)
        if s1_end is not None and a_clean_set["bridge_pos"] <= s1_end["bridge_pos"]:
            return _chk("ENV-03", "fail", "a_clean_set_not_after_s1_end_read")
    # Ronda 4 (S1/C1): cada env_set de S1-S3 que acredita ENV-03 lleva la solicitud del brief, en forma efectiva.
    if not _set_request_is_brief(idx, ops, "a_clean_set_op_id", cases):
        return _chk("ENV-03", "fail", "a_clean_set_request_not_brief")

    ac_set_num = a_clean_set["payload"]["num"]
    ac_read_num = a_clean_read["payload"]["num"]
    ac_set_tick = float(ac_set_num["set_tick_ms"])
    if (
        float(ac_read_num["set_tick_ms"]) != ac_set_tick
        or float(ac_read_num["date_set_tick_ms"]) != ac_set_tick
        or float(ac_read_num["conv_b"]) != 1.0
        or not (0.0 <= float(ac_read_num["conv_tick_ms"]) - ac_set_tick <= 1000.0)
        or not (0.0 <= float(ac_read_num["conv_dtsum_ms"]) <= 1000.0)
    ):
        return _chk("ENV-03", "fail", "a_clean_read_not_converged")
    if check_env_ready(preset_a, a_clean_read, a_clean_set, a_clean_set) != (True, "ok"):
        return _chk("ENV-03", "fail", "a_clean_check_env_ready_failed")

    # (b) Cambio a preset_b (0.0 explicito en fog y rain)
    _bs_str, bs_enq_num = _unpack_enq_args(b_set["enq_ev"])
    if "fog" not in bs_enq_num or "rain" not in bs_enq_num or bs_enq_num["fog"] != 0.0 or bs_enq_num["rain"] != 0.0:
        return _chk("ENV-03", "fail", "preset_b_missing_explicit_zero_args")
    if not _set_request_is_brief(idx, ops, "b_set_op_id", cases):
        return _chk("ENV-03", "fail", "b_set_request_not_brief")

    b_set_num = b_set["payload"]["num"]
    b_read_num = b_read["payload"]["num"]
    b_set_tick = float(b_set_num["set_tick_ms"])
    if (
        float(b_read_num["conv_b"]) != 1.0
        or not (0.0 <= float(b_read_num["conv_tick_ms"]) - b_set_tick <= 1000.0)
        or not (0.0 <= float(b_read_num["conv_dtsum_ms"]) <= 1000.0)
        or abs(float(b_read_num["overcast_actual"]) - 0.15) > 0.01
        or abs(float(b_read_num["fog_actual"]) - 0.0) > 0.01
        or abs(float(b_read_num["rain_actual"]) - 0.0) > 0.01
    ):
        return _chk("ENV-03", "fail", "b_read_mismatch")

    try:
        b_read_min = parse_date_minutes(b_read_num)
        preset_b_min = parse_date_minutes(preset_b)
    except ValueError:
        return _chk("ENV-03", "fail", "b_read_invalid_date")
    if _date_minute_mismatch(b_read_min, preset_b_min + ((float(b_read_num["tick_ms"]) - b_set_tick) / 60000.0)):
        return _chk("ENV-03", "fail", "b_read_date_mismatch")
    if check_env_ready(preset_b, b_read, b_set, b_set) != (True, "ok"):
        return _chk("ENV-03", "fail", "b_read_check_env_ready_failed")

    # (c) Actualizacion parcial partial_fog tras >= 120000.0 ms y >= 2.0 min conservando origen de fecha (N16)
    _ps_str, ps_enq_num = _unpack_enq_args(partial_set["enq_ev"])
    if (
        "fog" not in ps_enq_num
        or not math.isclose(ps_enq_num["fog"], 0.40, abs_tol=1e-5)
        or any(k in ps_enq_num for k in DATE_KEYS)
        or "overcast" in ps_enq_num
        or "rain" in ps_enq_num
    ):
        return _chk("ENV-03", "fail", "partial_fog_enq_keys_mismatch")
    if not _set_request_is_brief(idx, ops, "partial_set_op_id", cases):
        return _chk("ENV-03", "fail", "partial_set_request_not_brief")

    p_set_num = partial_set["payload"]["num"]
    p_read_num = partial_read["payload"]["num"]
    p_set_tick = float(p_set_num["set_tick_ms"])
    p_read_tick = float(p_read_num["tick_ms"])

    # Ronda 6 (MEN 3 de Sol, FALLA falso): el avance se mide desde b_set, como manda el brief (§4 S3, :117: tick_ms -
    # b_set.set_tick_ms >= 125000 ms; §5 ENV-03(c): partial_read.tick_ms - b_set.set_tick_ms >= 120000 ms y fecha >= 14:32).
    # No se exige ademas desde b_read: la lectura de cierre puede llegar segundos despues de b_set. Siguen las dos
    # lecturas independientes (b_read y partial_read) y la comprobacion de fecha frente a preset_b.
    if (p_read_tick - b_set_tick) < 120000.0:
        return _chk("ENV-03", "fail", "partial_fog_insufficient_tick_advance")
    # Ronda 9 (fuera del delta: atk33 de la pasada conf5, que Sol mantiene): el avance es el que transcurre «entre b_set y
    # partial_set» (brief §5 ENV-03(c)); el runner espera >= 125000 ms en tick desde b_set y solo entonces envia
    # partial_set (§4 S3, :117). Asi que se mide tambien en la marca de partial_set, con el umbral de ENV-03(c): una
    # partial_set enviada a +1,3 s de b_set y leida a +125 s cumplia la regla de partial_read y daba PASA, y es justo la
    # que no deja ver una sonda que reaplica la fecha base al aplicar partial_fog (N16).
    if (p_set_tick - b_set_tick) < 120000.0:
        return _chk("ENV-03", "fail", "partial_set_before_2min_from_b_set")

    try:
        p_read_min = parse_date_minutes(p_read_num)
    except ValueError:
        return _chk("ENV-03", "fail", "partial_read_invalid_date")

    if (p_read_min - preset_b_min) < 2.0:
        return _chk("ENV-03", "fail", "partial_fog_insufficient_date_advance")

    if (
        float(p_read_num["date_set_tick_ms"]) != b_set_tick
        or float(p_read_num["set_tick_ms"]) != p_set_tick
        or p_set_tick <= b_set_tick
        or abs(float(p_read_num["fog_actual"]) - 0.40) > 0.01
        or abs(float(p_read_num["overcast_actual"]) - 0.15) > 0.01
        or abs(float(p_read_num["rain_actual"]) - 0.0) > 0.01
    ):
        return _chk("ENV-03", "fail", "partial_read_state_or_origin_mismatch")

    if check_env_ready(merged_b_fog, partial_read, partial_set, b_set) != (True, "ok"):
        return _chk("ENV-03", "fail", "partial_read_check_env_ready_failed")

    return _chk("ENV-03", "pass", "ok")


def _fmt_num(val: float) -> str:
    fval = float(val)
    return str(int(fval)) if _is_exact_int_number(fval) else repr(fval)


def _env_state_sequence_violation(idx: dict, ops: dict, build: str) -> tuple[str, str]:
    """R1.1 y R1.6: contrasta, en cada resultado env_set/env_read del server y en orden del bridge, las marcas y el
    contador que publica con las operaciones aplicadas antes. Devuelve ("", "") si todo casa, ("fail", detalle) en la
    primera contradiccion o ("missing", detalle) si no hay contradiccion pero falta el ancla del contador (Ronda 4, S4).

    - Cada env_set aplicado (status "done") sube env_set_count_n en exactamente 1, nunca publica 0 (Ronda 4, S4) y fija
      una marca set_tick_ms nueva, estrictamente posterior a la anterior, no anterior al tick del resultado previo y no
      posterior a la lectura de reloj de su propio resultado; lo mismo date_set_tick_ms (Ronda 4, C2, E9).
    - Cada env_read publica el contador y la marca del ultimo env_set aplicado.
    - Un env_set rechazado o con error no aplica nada; uno sin resultado (perdido o caducado) deja el contador y la
      marca sin anclar hasta la siguiente observacion.
    - tick_ms y frame nunca retroceden.
    - Ronda 4 (C3) y Ronda 5 (C1, C2): entre un env_set aplicado y el siguiente (la ventana, que incluye al propio
      env_set), toda observacion sin converger (conv_b == 0.0) en tick T y frame F y toda convergencia declarada
      (conv_b == 1.0, con conv_tick_ms y conv_frame) cumplen conv_frame > F y conv_tick_ms >= T, en cualquier orden: el
      OnTick del frame F corre antes que las ordenes de F (DSBX_QA_Probe.c:1062, :1076-1081 y :1124), asi que si una
      observacion de F no vio la convergencia, el primer frame convergido es F+1 o posterior; y la convergencia no se
      deshace dentro de la ventana. El tick no es estricto: dos frames pueden compartir tick_ms en float32.
    - Ronda 5: un env_set que declara convergencia la declara en su propio frame (brief §3.2(6): conv_frame == frame,
      conv_tick_ms == set_tick_ms y conv_dtsum_ms == 0.0).
    - Ronda 6: conv_b, weather_frozen_b y mission_weather_b valen 0.0 o 1.0, y todo conv_b distinto de 1.0 es una
      observacion sin converger (Claude 3); una convergencia declarada en el frame del propio resultado cumple con sus
      lecturas el predicado de §3.2(6) (Sol 1 = Claude 2); y los sellos conv_tick_ms, conv_dtsum_ms y conv_frame no
      cambian dentro de la ventana una vez observada la convergencia (Sol 2).
    En offline los peers nacen con cada parte (PartContext los lanza), asi que el contador parte de 0. En partida el
    servidor es el mismo para todas las partes: el contador se ancla en una observacion anterior a s0_set (la env_read de
    ancla, brief §4 S0 y su enmienda del 2026-11-17), y sin ella el incremento de s0_set no se puede acreditar y ENV-04
    sale missing (Ronda 4, S4), nunca fail por faltar el ancla.
    """
    labels = {
        str(v): (k[: -len("_op_id")] if k.endswith("_op_id") else k) for k, v in ops.items() if isinstance(v, str) and v
    }
    s0_set_id = ops.get("s0_set_op_id")
    expected_count: float | None = 0.0 if build == "offline" else None
    last_mark: float | None = None
    prev_tick: float | None = None
    prev_frame: float | None = None
    # Ronda 5 (C1, C2) y Ronda 6 (Sol 2): estado de la ventana actual. unconv_max = (tick, frame) maximos de las
    # observaciones sin converger; conv_stamps = (conv_tick_ms, conv_dtsum_ms, conv_frame) de la convergencia declarada,
    # que no cambian hasta el siguiente env_set aplicado. Todos los pares casan si y solo si casan estos extremos.
    unconv_max: tuple[float, float] | None = None
    conv_stamps: tuple[float, float, float] | None = None
    unanchored_s0 = False
    ordinal = 0
    for enq_ev in idx["enq_list"]:
        verb = enq_ev.get("verb")
        if enq_ev.get("peer") != "server" or verb not in ("env_set", "env_read"):
            continue
        ordinal += 1
        op_id = str(enq_ev.get("op_id"))
        label = labels.get(op_id, f"{verb}_{ordinal}")
        ro, _err = _resolve_op(idx, op_id)
        if ro is None:
            if verb == "env_set":
                expected_count = None
                last_mark = None
                unconv_max = None
                conv_stamps = None
            continue
        if ro["status"] != "done" or not ro["payload_valid"]:
            continue
        num = ro["payload"]["num"]
        if not _has_exact_24_scalars(num):
            continue
        # Ronda 6 (Claude 3): conv_b, weather_frozen_b y mission_weather_b valen 0.0 o 1.0 (brief §3.1).
        if any(float(num[k]) not in (0.0, 1.0) for k in _RESULT_BOOL_KEYS):
            return "fail", f"env_boolean_out_of_domain_at_{label}"
        tick = float(num["tick_ms"])
        frame = float(num["frame"])
        count = float(num["env_set_count_n"])
        mark = float(num["set_tick_ms"])
        if prev_tick is not None and (tick < prev_tick or frame < float(prev_frame)):
            return "fail", f"env_clock_regressed_at_{label}"
        if not _is_exact_int_number(count) or count < 0.0:
            return "fail", f"env_set_count_not_a_count_at_{label}"
        if verb == "env_set":
            if expected_count is None and op_id == s0_set_id:
                unanchored_s0 = True
            if expected_count is not None and count != expected_count + 1.0:
                return "fail", (
                    f"env_set_count_increment_mismatch_at_{label}:"
                    f"expected_{_fmt_num(expected_count + 1.0)}_got_{_fmt_num(count)}"
                )
            if count < 1.0:
                return "fail", f"env_set_count_zero_after_applied_set_at_{label}"
            if last_mark is not None and mark <= last_mark:
                return "fail", f"env_set_mark_not_increasing_at_{label}"
            if prev_tick is not None and mark < prev_tick:
                return "fail", f"env_set_mark_before_previous_op_at_{label}"
            if mark > tick or float(num["date_set_tick_ms"]) > tick:
                return "fail", f"env_set_mark_after_own_tick_at_{label}"
            if float(num["conv_b"]) == 1.0 and (
                float(num["conv_frame"]) != frame
                or float(num["conv_tick_ms"]) != mark
                or float(num["conv_dtsum_ms"]) != 0.0
            ):
                return "fail", f"env_set_conv_not_in_own_frame_at_{label}"
            expected_count = count
            last_mark = mark
            unconv_max = None
            conv_stamps = None
        else:
            if expected_count is not None and count != expected_count:
                return "fail", (
                    f"env_read_count_mismatch_at_{label}:expected_{_fmt_num(expected_count)}_got_{_fmt_num(count)}"
                )
            if last_mark is not None and mark != last_mark:
                return "fail", f"env_read_mark_mismatch_at_{label}"
            if expected_count is None:
                expected_count = count
            if last_mark is None:
                last_mark = mark
        if float(num["conv_b"]) == 1.0:
            stamps = (float(num["conv_tick_ms"]), float(num["conv_dtsum_ms"]), float(num["conv_frame"]))
            # Ronda 6 (Sol 1 = Claude 2): si la convergencia se declara en el frame de este resultado (el env_set que
            # converge en su frame, o una env_read con conv_frame == frame), sus lecturas cumplen el predicado de §3.2(6).
            if stamps[2] == frame and not _conv_predicate_holds(num):
                return "fail", f"env_conv_predicate_not_met_at_{label}"
            # Ronda 6 (Sol 2): los sellos son los del primer frame convergido y no cambian hasta el siguiente env_set.
            if conv_stamps is not None and stamps != conv_stamps:
                return "fail", f"env_conv_stamps_changed_at_{label}"
            if unconv_max is not None and (stamps[2] <= unconv_max[1] or stamps[0] < unconv_max[0]):
                return "fail", f"env_conv_before_unconverged_observation_at_{label}"
            conv_stamps = stamps
        else:
            # Ronda 6 (Claude 3): todo conv_b distinto de 1.0 es una observacion sin converger.
            if conv_stamps is not None and (conv_stamps[2] <= frame or conv_stamps[0] < tick):
                return "fail", f"env_conv_before_unconverged_observation_at_{label}"
            unconv_max = (
                (tick, frame) if unconv_max is None else (max(unconv_max[0], tick), max(unconv_max[1], frame))
            )
        prev_tick = tick
        prev_frame = frame
    if unanchored_s0:
        return "missing", "env_set_count_unanchored_before_s0"
    return "", ""


# Paso del brief (§4) de cada env_set de escenario; ENV-04 exige que su aceptacion en la compuerta lo declare.
_SET_KEY_STEPS = {
    "s0_set_op_id": "S0",
    "preset_a_set_op_id": "S1",
    "a_clean_set_op_id": "S1",
    "b_set_op_id": "S3",
    "partial_set_op_id": "S3",
    "ov_div_set_op_id": "S4",
    "ov_rest_set_op_id": "S4",
    "fog_div_set_op_id": "S4",
    "fog_rest_set_op_id": "S4",
    "rain_div_set_op_id": "S4",
    "rain_rest_set_op_id": "S4",
}
_GATE_STEPS = frozenset({"S0", "S1", "S2", "S3", "S4"})
# Ronda 8 (Sol 4): ordenes de escenario posteriores a S2 en el orden del brief (§4 S3 y S4).
_POST_S2_SET_KEYS = (
    "b_set_op_id",
    "partial_set_op_id",
    "ov_div_set_op_id",
    "ov_rest_set_op_id",
    "fog_div_set_op_id",
    "fog_rest_set_op_id",
    "rain_div_set_op_id",
    "rain_rest_set_op_id",
)


def _s2_read_parts(idx: dict, op_id: str) -> dict:
    """Ronda 8 (Sol 5): lo que una lectura de S2 deja en la traza, por separado. enq_pos y enq_t_ms de su encolado (None
    si no se encolo), res_t_ms de su resultado HTTP 200 (None si no llego: perdida, caducada o sin respuesta), num con
    sus 24 escalares si es done y completa, y cls: "ok", "no_result", "not_done", "label_only" o "bad_keys"."""
    enq_ev = idx["enq_by_op"].get(op_id)
    parts = {
        "cls": "no_result",
        "enq_pos": int(enq_ev.get("_bridge_pos", -1)) if enq_ev else None,
        "enq": enq_ev,
        "enq_t_ms": float(enq_ev.get("t_ms", 0.0)) if enq_ev else None,
        "num": None,
        "res_t_ms": None,
    }
    op, _err = _resolve_op(idx, op_id)
    if op is None:
        return parts
    parts["res_t_ms"] = float(op["res_t_ms"])
    if op["status"] != "done" or not op["payload_valid"]:
        parts["cls"] = "not_done"
    elif _is_label_only_num(op["payload"]["num"]):
        parts["cls"] = "label_only"
    elif not _has_exact_24_scalars(op["payload"]["num"]):
        parts["cls"] = "bad_keys"
    else:
        parts["cls"] = "ok"
        parts["num"] = op["payload"]["num"]
    return parts


def _s2_conv_stamps_violation(idx: dict, ops: dict, labeled_nums: list[tuple[str, dict]]) -> str:
    """Ronda 4 (S3), por lectura: si una lectura de S2 declara convergencia, sus sellos no caen despues de lo que ella
    misma observo (instante, frame e integracion) ni antes del env_set que la produjo (a_clean_set). Ronda 8 (Sol 5): se
    aplica a cada lectura entera aunque a la otra le falte el resultado."""
    ac_set_id = ops.get("a_clean_set_op_id")
    ac_set = _resolve_op(idx, ac_set_id)[0] if ac_set_id else None
    if (
        ac_set is None
        or ac_set["status"] != "done"
        or not ac_set["payload_valid"]
        or not _has_exact_24_scalars(ac_set["payload"]["num"])
    ):
        return ""
    ac_num = ac_set["payload"]["num"]
    for s2_label, s2_num in labeled_nums:
        if float(s2_num["conv_b"]) == 1.0 and (
            float(s2_num["conv_tick_ms"]) < float(ac_num["set_tick_ms"]) or _conv_after_observed(s2_num, ac_num)
        ):
            return f"s2_{s2_label}_conv_outside_observed_interval"
    return ""


def _s2_other_order_detail(
    idx: dict, after_pos: int, before_pos: int | None = None, until_ms: float | None = None
) -> str:
    """Ronda 9 (fuera del delta: menores3/m4 de la pasada final3, que Sol mantiene): en S2 el runner toma pre, pasa los
    diez casos por submit_env_set sin llamar a issue_one y toma post (brief §4 S2, :114; ENV-04, :145, la negativa de
    plan:71). Asi que entre el encolado de pre y el de post no se encola ninguna orden a ningun peer: una de otro verbo
    (ambient_set con fog = 1.05 daba PASA) es fail igual que un env_set. Se dejan fuera env_set, que tiene su propia
    regla y su detalle (env_set_enq_during_s2), y env_read, que solo lee y que el localizador ya reparte como pre y post.
    before_pos acota por posicion en el bridge (el encolado de post) y until_ms por tiempo (sin post, el ultimo rechazo,
    el testigo de que S2 seguia abierto)."""
    for enq_ev in idx["enq_list"]:
        bpos = int(enq_ev.get("_bridge_pos", -1))
        if bpos <= after_pos or (before_pos is not None and bpos >= before_pos):
            continue
        if until_ms is not None and float(enq_ev.get("t_ms", math.inf)) > until_ms:
            continue
        verb = str(enq_ev.get("verb") or "")
        if verb not in ("env_set", "env_read"):
            return f"order_during_s2:{verb}"
    return ""


def _trace_past_s2_rejections(idx: dict, ops: dict) -> bool:
    """Ronda 8 (Sol 4 y la pasada; E1 y el contrato de transporte: una traza cortada por lost o por un corte del peer
    da missing en lo que no llego a ocurrir). True si la traza llego mas alla del tramo en que el runner registra los
    10 rechazos de S2, que van entre el resultado de pre y el encolado de post (R1.2):
    - post se encolo y es una lectura distinta de pre; o
    - despues de a_clean_set (la ultima orden de S1) se encolo otro env_set al server, que en el orden del brief es de
      S3 o S4 (los rechazos de S2 no encolan nada; el mutante que se salta la compuerta ya es fail antes); o
    - sin a_clean_set, con preset_a_set localizado, se localizo alguna orden de S3 o S4 (el localizador las busca
      despues de preset_a_set; sin el, despues de s0_set, o desde el principio si tampoco esta s0_set, y entonces una
      orden de S0 o anterior podria pasar por rain_rest_set).
    Si no, un recuento corto es el del corte: missing, no fail."""
    pre_id = ops.get("pre_op_id")
    post_id = ops.get("post_op_id")
    if pre_id and post_id and pre_id != post_id and post_id in idx["enq_by_op"]:
        return True
    srv = [e for e in idx["enq_list"] if e.get("peer") == "server"]
    ac_id = ops.get("a_clean_set_op_id")
    ac_pos = next((i for i, e in enumerate(srv) if str(e.get("op_id")) == str(ac_id)), None) if ac_id else None
    if ac_pos is not None:
        return any(e.get("verb") == "env_set" for e in srv[ac_pos + 1 :])
    return bool(ops.get("preset_a_set_op_id")) and any(ops.get(k) for k in _POST_S2_SET_KEYS)


def _gate_row_is_trace_end(gate_row: dict, gate_rows: list[dict], idx: dict) -> bool:
    """Ronda 8 (Sol 4, ampliado por la pasada): el runner registra la fila backend_gate aceptada antes de encolar (brief
    §4, submit_env_set), e issue_one lanza RuntimeError("peer slot busy") si la orden anterior al mismo peer sigue sin
    resultado (F0.3-0 §5.3): un runner que no lo captura deja una aceptacion sin su encolado como lo ultimo de la corrida.
    Es el corte si despues de esa fila no hay mas filas de la compuerta ni mas encolados al server (por t_ms frente a su
    h_ms); si los hay, la corrida siguio y la aceptacion sin encolado es fail."""
    pos = next((i for i, r in enumerate(gate_rows) if r is gate_row), None)
    if pos is None or pos + 1 < len(gate_rows):
        return False
    h_ms = gate_row.get("h_ms")
    if not _is_finite_number(h_ms):
        return False
    return not any(
        e.get("peer") == "server" and float(e.get("t_ms", math.inf)) > float(h_ms) for e in idx["enq_list"]
    )


def _eval_env_04(idx: dict, ops: dict, scen_rows: list[dict], cases: dict, wire_cap: int, build: str) -> dict:
    # Ningun enq de env_set en toda la corrida puede llevar fenomenos fuera de [0, 1] o fecha invalida
    for enq_ev in idx["enq_list"]:
        if enq_ev.get("verb") != "env_set":
            continue
        _s_map, n_map = _unpack_enq_args(enq_ev)
        ok_req, _reason = validate_env_request(n_map)
        if not ok_req:
            return _chk("ENV-04", "fail", "invalid_env_set_enqueued_to_bridge")

    # Ronda 7 (punto 2, MENOR de Claude, atk32): como la r6 en ENV-01 y ENV-02 (punto 6), una falta no corta ENV-04.
    # Se anota la primera, con el mismo detalle que antes, y se siguen mirando todas las reglas de fail que no dependen
    # de lo que falta; un fail gana (brief §5: missing solo si no hay violacion). Si faltan pre o post de S2 (sin
    # op_id, sin resultado, no distintas o solo etiqueta) se saltan solo las reglas que las usan: su orden, el
    # intervalo de los rechazos, las ordenes durante S2, el contador, las previsiones y los sellos de S2. El recuento
    # de rechazos de S2, la secuencia de resultados (R1.1, R1.6 y las reglas de las rondas 4 a 6), las ordenes de
    # escenario, los tamanos y la compuerta se miran igual; y una orden de escenario sin op_id o sin resultado deja de
    # cortar las reglas de la compuerta, que solo saltan lo que necesita su op_id.
    pending_missing = ""
    s2_reads: tuple[dict, dict, dict, dict] | None = None
    # Ronda 8 (Sol 5): con pre y post distintas pero sin las dos completas, cada una por separado (_s2_read_parts).
    s2_partial: tuple[dict, dict] | None = None
    # Ronda 9 (MEN 5 de Sol): con una sola lectura de S2 que es pre, sus limites con su propia evidencia.
    s2_pre_only: dict | None = None
    pre_id = ops.get("pre_op_id")
    post_id = ops.get("post_op_id")
    if not pre_id or not post_id:
        pending_missing = "missing_s2_pre_or_post_op_id"
    else:
        pre_op, err_pre = _resolve_op(idx, pre_id)
        post_op, err_post = _resolve_op(idx, post_id)
        if pre_op is None or post_op is None:
            pending_missing = err_pre if pre_op is None else err_post
        elif pre_op["verb"] != "env_read" or post_op["verb"] != "env_read" or pre_op["op_id"] == post_op["op_id"]:
            pending_missing = "missing_distinct_s2_reads"
        elif (
            pre_op["status"] != "done"
            or post_op["status"] != "done"
            or not pre_op["payload_valid"]
            or not post_op["payload_valid"]
        ):
            return _chk("ENV-04", "fail", "s2_pre_or_post_not_done")
        elif _is_label_only_num(pre_op["payload"]["num"]) or _is_label_only_num(post_op["payload"]["num"]):
            pending_missing = "label_only_s2_read"
        elif not (
            _has_exact_24_scalars(pre_op["payload"]["num"]) and _has_exact_24_scalars(post_op["payload"]["num"])
        ):
            return _chk("ENV-04", "fail", "bad_s2_read_24_keys")
        else:
            s2_reads = (pre_op, post_op, pre_op["payload"]["num"], post_op["payload"]["num"])
        if s2_reads is None and pre_id != post_id:
            # Ronda 8 (Sol 5 y su ampliacion): las faltas de S2 solo saltan las reglas que usan lo que falta. Una
            # lectura de S2 que no esta completa deja en la traza su encolado (posicion y t_ms del bridge) y, si llego,
            # el t_ms de su resultado; la otra puede estar entera. Lo que una lectura contradice por si sola sigue siendo
            # fail aunque a la otra le falte el resultado (no done, sin las 24 claves).
            pre_parts = _s2_read_parts(idx, pre_id)
            post_parts = _s2_read_parts(idx, post_id)
            if pre_parts["cls"] == "not_done" or post_parts["cls"] == "not_done":
                return _chk("ENV-04", "fail", "s2_pre_or_post_not_done")
            if pre_parts["cls"] == "bad_keys" or post_parts["cls"] == "bad_keys":
                return _chk("ENV-04", "fail", "bad_s2_read_24_keys")
            if pre_parts["cls"] == "label_only" or post_parts["cls"] == "label_only":
                pending_missing = pending_missing or "label_only_s2_read"
            if pre_parts["enq"] is not None and post_parts["enq"] is not None:
                s2_partial = (pre_parts, post_parts)
        if s2_reads is None and pre_id == post_id:
            # Ronda 9 (MEN 5 de Sol): con una sola lectura de S2 (post sin encolar: la traza se corto antes, o el runner
            # se la salto), quitar post no puede tapar lo que esa lectura y los rechazos contradicen por si solos. Es pre
            # si se encolo antes del primer rechazo (post va despues de los diez, R1.2): su resultado (o su encolado, si
            # no llego) acota los rechazos por abajo, y una orden env_set encolada o entregada despues de pre y antes de
            # un rechazo posterior (el testigo de que S2 seguia abierto) es una orden durante S2. Si se encolo despues
            # de algun rechazo puede ser post sin pre: missing, como en la r8.
            single = _s2_read_parts(idx, pre_id)
            s2_rej_h = [
                float(r["h_ms"])
                for r in scen_rows
                if isinstance(r, dict)
                and r.get("ev") == "backend_gate"
                and r.get("step") == "S2"
                and r.get("decision") == "rejected"
                and _is_finite_number(r.get("h_ms"))
            ]
            if single["enq"] is not None and (not s2_rej_h or float(single["enq_t_ms"]) <= min(s2_rej_h)):
                if single["cls"] == "not_done":
                    return _chk("ENV-04", "fail", "s2_pre_or_post_not_done")
                if single["cls"] == "bad_keys":
                    return _chk("ENV-04", "fail", "bad_s2_read_24_keys")
                s2_pre_only = single

    if s2_pre_only is not None:
        pre_parts = s2_pre_only
        lower_ms = pre_parts["res_t_ms"] if pre_parts["res_t_ms"] is not None else pre_parts["enq_t_ms"]
        s2_rejected = [
            r
            for r in scen_rows
            if isinstance(r, dict)
            and r.get("ev") == "backend_gate"
            and r.get("step") == "S2"
            and r.get("decision") == "rejected"
        ]
        for rg in s2_rejected:
            rg_h_ms = rg.get("h_ms")
            if not _is_finite_number(rg_h_ms) or float(rg_h_ms) < float(lower_ms):
                return _chk("ENV-04", "fail", "rejected_gate_outside_pre_post_interval")
        open_until = max((float(r["h_ms"]) for r in s2_rejected), default=None)
        if open_until is not None:
            for enq_ev in idx["enq_list"]:
                if (
                    enq_ev.get("verb") == "env_set"
                    and int(enq_ev.get("_bridge_pos", -1)) > int(pre_parts["enq_pos"])
                    and float(enq_ev.get("t_ms", math.inf)) <= open_until
                ):
                    return _chk("ENV-04", "fail", "env_set_enq_during_s2")
            for oid, deliv_list in idx["deliver_by_op"].items():
                if (idx["enq_by_op"].get(oid) or {}).get("verb") != "env_set":
                    continue
                for dev in deliv_list:
                    if float(pre_parts["enq_t_ms"]) <= float(dev.get("t_ms", -1.0)) <= open_until:
                        return _chk("ENV-04", "fail", "env_set_delivered_during_s2")
            other = _s2_other_order_detail(idx, int(pre_parts["enq_pos"]), until_ms=open_until)
            if other:
                return _chk("ENV-04", "fail", other)
        if pre_parts["num"] is not None:
            stamps_detail = _s2_conv_stamps_violation(idx, ops, [("pre", pre_parts["num"])])
            if stamps_detail:
                return _chk("ENV-04", "fail", stamps_detail)

    if s2_reads is not None:
        pre_op, post_op, pre_num, post_num = s2_reads
        # BLOQ 2: pre y post deben encerrar S2 - orden temporal y del bridge
        if int(pre_op["bridge_pos"]) >= int(post_op["bridge_pos"]):
            return _chk("ENV-04", "fail", "pre_post_bridge_order_violated")
        if float(pre_num["tick_ms"]) >= float(post_num["tick_ms"]):
            return _chk("ENV-04", "fail", "pre_post_temporal_order_violated")
        if float(pre_num["dtsum_ms"]) >= float(post_num["dtsum_ms"]):
            return _chk("ENV-04", "fail", "pre_post_dtsum_order_violated")

    # Los 10 rechazos del backend deben estar entre pre y post. R1.2: despues del RESULTADO de pre y antes del ENCOLADO
    # de post. h_ms y t_ms son el mismo reloj (PartContext.now_h_ms() devuelve bridge.now_ms(), f03_common.py:675, y
    # el bridge sella cada evento con now_ms() en _emit), asi que el orden es verificable sin holgura.
    gate_rows = [r for r in scen_rows if isinstance(r, dict) and r.get("ev") == "backend_gate" and r.get("step") == "S2"]
    rejected_gate_rows = [r for r in gate_rows if r.get("decision") == "rejected"]
    # Ronda 8 (Sol 4 y la pasada: una traza cortada por lost o por un corte del peer da missing en lo que no llego a
    # ocurrir, nunca fail por la ausencia de lo que vendria despues). Los diez rechazos se registran antes del encolado
    # de post (R1.2): el recuento solo se exige completo si la traza llego mas alla (_trace_past_s2_rejections). Uno
    # de mas es fail siempre.
    past_s2 = _trace_past_s2_rejections(idx, ops)
    if len(rejected_gate_rows) > 10 or (past_s2 and len(rejected_gate_rows) != 10):
        return _chk("ENV-04", "fail", f"s2_rejected_count:{len(rejected_gate_rows)}")
    if len(rejected_gate_rows) < 10:
        pending_missing = pending_missing or f"s2_rejections_cut_before_post:{len(rejected_gate_rows)}"

    if s2_partial is not None:
        # Ronda 8 (Sol 5 y su ampliacion): cada limite con su propia evidencia. Los rechazos caen despues del resultado
        # de pre (si no llego, despues de su encolado, que es anterior) y antes del encolado de post; ningun env_set se
        # encola entre los encolados de pre y post, ni se entrega entre el encolado de pre y el resultado de post (si no
        # llego, su encolado); y los sellos de la lectura que este entera se miran por si solos. Las comparaciones de
        # valores entre pre y post (relojes, contador y previsiones) necesitan las dos y se saltan.
        pre_parts, post_parts = s2_partial
        lower_ms = pre_parts["res_t_ms"] if pre_parts["res_t_ms"] is not None else pre_parts["enq_t_ms"]
        upper_ms = post_parts["enq_t_ms"]
        for rg in rejected_gate_rows:
            rg_h_ms = rg.get("h_ms")
            if not _is_finite_number(rg_h_ms) or not (float(lower_ms) <= float(rg_h_ms) <= float(upper_ms)):
                return _chk("ENV-04", "fail", "rejected_gate_outside_pre_post_interval")
        for enq_ev in idx["enq_list"]:
            bpos = int(enq_ev.get("_bridge_pos", -1))
            if pre_parts["enq_pos"] < bpos < post_parts["enq_pos"] and enq_ev.get("verb") == "env_set":
                return _chk("ENV-04", "fail", "env_set_enq_during_s2")
        other = _s2_other_order_detail(idx, int(pre_parts["enq_pos"]), before_pos=int(post_parts["enq_pos"]))
        if other:
            return _chk("ENV-04", "fail", other)
        deliver_end_ms = post_parts["res_t_ms"] if post_parts["res_t_ms"] is not None else post_parts["enq_t_ms"]
        for oid, deliv_list in idx["deliver_by_op"].items():
            enq_ev = idx["enq_by_op"].get(oid) or {}
            if enq_ev.get("verb") == "env_set":
                for dev in deliv_list:
                    t_ms = float(dev.get("t_ms", -1.0))
                    if float(pre_parts["enq_t_ms"]) <= t_ms <= float(deliver_end_ms):
                        return _chk("ENV-04", "fail", "env_set_delivered_during_s2")
        stamps_detail = _s2_conv_stamps_violation(
            idx, ops, [(lbl, p["num"]) for lbl, p in (("pre", pre_parts), ("post", post_parts)) if p["num"] is not None]
        )
        if stamps_detail:
            return _chk("ENV-04", "fail", stamps_detail)

    if s2_reads is not None:
        pre_op, post_op, pre_num, post_num = s2_reads
        for rg in rejected_gate_rows:
            rg_h_ms = rg.get("h_ms")
            if not _is_finite_number(rg_h_ms) or not (
                float(pre_op["res_t_ms"]) <= float(rg_h_ms) <= float(post_op["enq_t_ms"])
            ):
                return _chk("ENV-04", "fail", "rejected_gate_outside_pre_post_interval")

        # En S2 (entre pre_op y post_op) debe haber 0 eventos enq y 0 deliver de env_set en bridge.jsonl
        for enq_ev in idx["enq_list"]:
            bpos = int(enq_ev.get("_bridge_pos", -1))
            if pre_op["bridge_pos"] < bpos < post_op["bridge_pos"] and enq_ev.get("verb") == "env_set":
                return _chk("ENV-04", "fail", "env_set_enq_during_s2")
        other = _s2_other_order_detail(idx, int(pre_op["bridge_pos"]), before_pos=int(post_op["bridge_pos"]))
        if other:
            return _chk("ENV-04", "fail", other)
        for oid, deliv_list in idx["deliver_by_op"].items():
            enq_ev = idx["enq_by_op"].get(oid) or {}
            if enq_ev.get("verb") == "env_set":
                for dev in deliv_list:
                    t_ms = float(dev.get("t_ms", -1.0))
                    if float(pre_op["enq_t_ms"]) <= t_ms <= float(post_op["res_t_ms"]):
                        return _chk("ENV-04", "fail", "env_set_delivered_during_s2")

        if float(post_num["env_set_count_n"]) != float(pre_num["env_set_count_n"]):
            return _chk("ENV-04", "fail", "s2_env_set_count_changed")
        for p in PHENOMENA_KEYS:
            if abs(float(post_num[f"{p}_forecast"]) - float(pre_num[f"{p}_forecast"])) > 0.001:
                return _chk("ENV-04", "fail", f"s2_{p}_forecast_changed")

        # Ronda 4 (S3): R1.6 tambien en las lecturas de S2. Si pre o post declaran convergencia, sus sellos no pueden
        # caer despues de lo que esa misma lectura observo (instante, frame e integracion) ni antes del env_set que la
        # produjo.
        stamps_detail = _s2_conv_stamps_violation(idx, ops, [("pre", pre_num), ("post", post_num)])
        if stamps_detail:
            return _chk("ENV-04", "fail", stamps_detail)

    # BLOQ 6 y R1.6: env_set_count_n y set_tick_ms se contrastan en CADA lectura y en cada env_set con las operaciones
    # aplicadas antes, no solo en la ultima lectura (sustituye al recuento global de fe34542). Ronda 4: tambien la marca
    # frente a su propio tick (C2), el cero tras un env_set aplicado y el ancla del contador (S4), y la convergencia
    # retroactiva (C3). Un missing (sin ancla en partida) solo se devuelve si no hay ningun fail en el resto de ENV-04.
    seq_status, seq_detail = _env_state_sequence_violation(idx, ops, build)
    if seq_status == "fail":
        return _chk("ENV-04", "fail", seq_detail)
    if seq_status == "missing":
        pending_missing = pending_missing or seq_detail

    # (a) Todas las ordenes env_set validas de S0, S1, S3 y S4 registran decision == "accepted"
    # y tienen su enq y result(status == "done") con body_len <= wire.WIRE_CAP
    valid_set_keys = (
        "s0_set_op_id",
        "preset_a_set_op_id",
        "a_clean_set_op_id",
        "b_set_op_id",
        "partial_set_op_id",
        "ov_div_set_op_id",
        "ov_rest_set_op_id",
        "fog_div_set_op_id",
        "fog_rest_set_op_id",
        "rain_div_set_op_id",
        "rain_rest_set_op_id",
    )
    for vk in valid_set_keys:
        oid = ops.get(vk)
        if not oid:
            pending_missing = pending_missing or f"missing_{vk}"
            continue
        v_op, v_err = _resolve_op(idx, oid)
        if v_op is None:
            pending_missing = pending_missing or v_err
            continue
        if v_op["status"] != "done" or not v_op["payload_valid"]:
            return _chk("ENV-04", "fail", f"{vk}_not_done")
        if v_op["body_len"] <= 0 or v_op["body_len"] > wire_cap:
            return _chk("ENV-04", "fail", f"{vk}_result_body_len:{v_op['body_len']}")
        polls = idx["polls_by_op"].get(oid) or []
        if not polls or int(polls[0].get("body_len", wire_cap + 1)) > wire_cap:
            return _chk("ENV-04", "fail", f"{vk}_poll_body_len_exceeded")

    # Verificar tambien que ningun poll/result de la parte supere wire_cap
    for oid, res_list in idx["results_by_op"].items():
        for rev in res_list:
            blen = int(rev.get("body_len", -1))
            if blen <= 0 or blen > wire_cap:
                return _chk("ENV-04", "fail", f"result_body_len_exceeded:{oid}:{blen}")
        for pev in idx["polls_by_op"].get(oid) or []:
            pblen = int(pev.get("body_len", -1))
            if pblen <= 0 or pblen > wire_cap:
                return _chk("ENV-04", "fail", f"poll_body_len_exceeded:{oid}:{pblen}")

    gate_rows = [r for r in scen_rows if isinstance(r, dict) and r.get("ev") == "backend_gate"]
    if not gate_rows:
        # Lo que queda son reglas de la compuerta: sin filas no hay ninguna que mirar.
        return _chk("ENV-04", "missing", pending_missing or "no_backend_gate_rows")

    accepted_rows = [r for r in gate_rows if r.get("decision") == "accepted"]
    rejected_rows = [r for r in gate_rows if r.get("decision") == "rejected"]

    # Ronda 8 (Sol 4): las once aceptaciones se registran antes del encolado de la ultima orden de S4 (rain_rest_set). El
    # recuento solo se exige si la traza llego a encolarla; si no, las ordenes que faltan ya son missing (missing_<orden>)
    # y una aceptacion de menos es la del corte. Una corrida que se salta justo esa ultima orden y acaba no se distingue
    # de un corte ahi: missing, como con 7b90449. Con preset_a_set localizado: sin el, el localizador busca S4 desde
    # s0_set (o desde el principio si tampoco esta), y una orden de S0 o anterior (baseline_init tiene rain = 0.0 e
    # interp_s = 0.0) podria pasar por rain_rest_set.
    reached_last_s4 = bool(ops.get("rain_rest_set_op_id")) and bool(ops.get("preset_a_set_op_id"))
    if len(accepted_rows) < len(valid_set_keys) and reached_last_s4:
        return _chk("ENV-04", "fail", f"accepted_gate_count:{len(accepted_rows)}")
    for ar in accepted_rows:
        req = ar.get("request")
        if not isinstance(req, dict) or validate_env_request(req) != (True, "ok"):
            return _chk("ENV-04", "fail", "invalid_request_marked_accepted")
        if ar.get("step") not in _GATE_STEPS:
            return _chk("ENV-04", "fail", "accepted_row_bad_step")

    # BLOQ 3 y R1.3: cada aceptacion registrada corresponde, en orden, a un env_set realmente encolado en el bridge con
    # la MISMA solicitud numerica completa (mismas claves y valores, no un subconjunto), y queda atada en el tiempo a esa
    # orden: la compuerta decide despues de que se resolviera la orden anterior al server y antes de encolar la suya
    # (brief §4: submit_env_set registra backend_gate y solo entonces invoca issue_one; mismo reloj que en R1.2). Cada
    # orden de escenario queda acreditada por una aceptacion de su paso del brief.
    def _req_key(req) -> tuple | None:
        try:
            return tuple(sorted((str(k), float(v)) for k, v in req.items()))
        except (TypeError, ValueError, AttributeError):
            return None

    srv_enqs = [e for e in idx["enq_list"] if e.get("peer") == "server"]
    srv_set_positions = [i for i, e in enumerate(srv_enqs) if e.get("verb") == "env_set"]
    labels = {str(v): k for k, v in ops.items() if isinstance(v, str) and v}
    matched_row_by_op: dict[str, dict] = {}
    cursor = 0
    for ar in accepted_rows:
        want = _req_key(ar["request"])
        hit = None
        for j in range(cursor, len(srv_set_positions)):
            have = _req_key(_unpack_enq_args(srv_enqs[srv_set_positions[j]])[1])
            if want is not None and have == want:
                hit = j
                break
        if hit is None:
            # Ronda 8 (Sol 4, ampliado): una aceptacion sin su encolado como lo ultimo de la corrida es el corte (missing);
            # con mas filas de la compuerta o mas encolados al server despues, la corrida siguio y es fail.
            if _gate_row_is_trace_end(ar, gate_rows, idx):
                pending_missing = pending_missing or "accepted_gate_row_without_enqueue_at_trace_end"
                break
            return _chk("ENV-04", "fail", "accepted_row_without_enqueued_env_set")
        pos = srv_set_positions[hit]
        enq_ev = srv_enqs[pos]
        oid = str(enq_ev.get("op_id"))
        lower_ms = -math.inf
        if pos > 0:
            prev_ev = srv_enqs[pos - 1]
            prev_res, _prev_err = _resolve_op(idx, str(prev_ev.get("op_id")))
            lower_ms = float(prev_res["res_t_ms"]) if prev_res is not None else float(prev_ev.get("t_ms", -math.inf))
        h_ms = ar.get("h_ms")
        if not _is_finite_number(h_ms) or not (lower_ms <= float(h_ms) <= float(enq_ev.get("t_ms", math.inf))):
            label = labels.get(oid, f"env_set_{hit + 1}")
            return _chk("ENV-04", "fail", f"accepted_row_not_bound_to_its_enqueue_at_{label}")
        matched_row_by_op[oid] = ar
        cursor = hit + 1
    for vk in valid_set_keys:
        if not ops.get(vk):
            # Ronda 7 (punto 2): la orden sin localizar ya esta anotada como missing; no hay op_id que casar.
            continue
        ar = matched_row_by_op.get(str(ops.get(vk)))
        if ar is None:
            return _chk("ENV-04", "fail", f"{vk}_without_matching_accepted_gate_row")
        if ar.get("step") != _SET_KEY_STEPS[vk]:
            return _chk("ENV-04", "fail", f"accepted_row_step_mismatch_at_{vk}")
    # Ronda 5 (C8): y al reves. Desde s0_set, todo env_set encolado al server tiene su aceptacion en la compuerta (brief §4:
    # todas las solicitudes env_set de la corrida pasan por submit_env_set). Antes de S0 se admite (gancho de ensuciado).
    env_labels = _env_op_labels(idx, ops)
    s0_pos = next((i for i, e in enumerate(srv_enqs) if str(e.get("op_id")) == str(ops.get("s0_set_op_id"))), None)
    if s0_pos is not None:
        for pos in srv_set_positions:
            oid = str(srv_enqs[pos].get("op_id"))
            if pos >= s0_pos and oid not in matched_row_by_op:
                return _chk("ENV-04", "fail", f"env_set_without_gate_row_at_{env_labels.get(oid, oid)}")

    # (b) Los 10 invalid_cases de S2 registran decision == "rejected" (6 "out_of_range", 4 "bad_date")
    # Ronda 8 (Sol 4): completos solo si la traza paso del tramo de los rechazos (past_s2, arriba); antes, los que hay
    # tienen que ser casos de la fixture, cada uno una vez y con su motivo, y uno de mas es fail siempre.
    expected_invalids = cases["invalid_cases"]
    if len(rejected_rows) > len(expected_invalids) or (past_s2 and len(rejected_rows) != len(expected_invalids)):
        return _chk("ENV-04", "fail", f"rejected_gate_count:{len(rejected_rows)}")

    out_of_range_n = 0
    bad_date_n = 0
    for rr in rejected_rows:
        req = rr.get("request")
        reason = rr.get("reason")
        if not isinstance(req, dict):
            return _chk("ENV-04", "fail", "rejected_case_request_not_dict")
        ok_val, exp_reason = validate_env_request(req)
        if ok_val or reason != exp_reason:
            return _chk("ENV-04", "fail", f"rejected_case_reason_mismatch:{reason}!={exp_reason}")
        if reason == "out_of_range":
            out_of_range_n += 1
        elif reason == "bad_date":
            bad_date_n += 1

    if out_of_range_n > 6 or bad_date_n > 4 or (past_s2 and (out_of_range_n != 6 or bad_date_n != 4)):
        return _chk("ENV-04", "fail", f"rejected_reason_counts:{out_of_range_n}/{bad_date_n}")

    # BLOQ 3: los rechazos son EXACTAMENTE los invalid_cases de la fixture, cada uno una vez (no copias del mismo caso)
    got_keys = sorted(map(repr, (_req_key(rr["request"]) for rr in rejected_rows)))
    want_keys = sorted(map(repr, (_req_key(c) for c in expected_invalids)))
    if past_s2:
        if got_keys != want_keys:
            return _chk("ENV-04", "fail", "rejected_requests_not_fixture_cases_each_once")
    else:
        remaining = list(want_keys)
        for key in got_keys:
            if key not in remaining:
                return _chk("ENV-04", "fail", "rejected_requests_not_fixture_cases_each_once")
            remaining.remove(key)

    if pending_missing:
        return _chk("ENV-04", "missing", pending_missing)
    return _chk("ENV-04", "pass", "ok")


def _eval_env_05(idx: dict, ops: dict, cases: dict) -> dict:
    req_keys = (
        "b_set_op_id",
        "b_read_op_id",
        "partial_set_op_id",
        "ov_div_set_op_id",
        "ov_div_read_op_id",
        "ov_rest_set_op_id",
        "ov_restored_read_op_id",
        "fog_div_set_op_id",
        "fog_div_read_op_id",
        "fog_rest_set_op_id",
        "fog_restored_read_op_id",
        "rain_div_set_op_id",
        "rain_div_read_op_id",
        "rain_rest_set_op_id",
        "rain_restored_read_op_id",
    )
    resolved: dict[str, dict] = {}
    for k in req_keys:
        oid = ops.get(k)
        if not oid:
            return _chk("ENV-05", "missing", f"missing_{k}")
        ro, err = _resolve_op(idx, oid)
        if ro is None:
            return _chk("ENV-05", "missing", err)
        if ro["status"] != "done" or not ro["payload_valid"]:
            return _chk("ENV-05", "fail", f"{k}_not_done:{ro['status']}/{ro['reason']}")
        num = ro["payload"]["num"]
        if _is_label_only_num(num):
            return _chk("ENV-05", "missing", f"label_only_{k}")
        if not _has_exact_24_scalars(num):
            return _chk("ENV-05", "fail", f"bad_24_keys_{k}")
        resolved[k] = ro

    b_set = resolved["b_set_op_id"]
    b_read = resolved["b_read_op_id"]
    partial_set = resolved["partial_set_op_id"]

    preset_b = cases["preset_b"]
    partial_fog = cases["partial_fog"]
    merged_b_fog = {**preset_b, **partial_fog}
    merged_ov = {**merged_b_fog, "overcast": 0.85}
    target_fog_div = {**merged_ov, "fog": 0.90}
    target_rain_div = {**merged_ov, "rain": 0.75}

    # Ronda 4 (S1/C1): los seis env_set de S4 llevan la solicitud del brief (§4 S4a-S4c), en forma efectiva: la
    # divergencia con interp_s = min_dur_s = 600.0, la restauracion con interp_s = 0.0, y ninguna con fecha ni time_mult.
    for set_key in _S4_BRIEF_REQUESTS:
        if not _set_request_is_brief(idx, ops, set_key, cases):
            return _chk("ENV-05", "fail", f"{set_key[: -len('_op_id')]}_request_not_brief")

    # (a) y (b) Divergencia con interp_s=600.0 y restauracion con interp_s=0.0 aisladas por fenomeno
    s4_specs = (
        (
            "overcast",
            merged_ov,
            resolved["ov_div_set_op_id"],
            resolved["ov_div_read_op_id"],
            resolved["ov_rest_set_op_id"],
            resolved["ov_restored_read_op_id"],
        ),
        (
            "fog",
            target_fog_div,
            resolved["fog_div_set_op_id"],
            resolved["fog_div_read_op_id"],
            resolved["fog_rest_set_op_id"],
            resolved["fog_restored_read_op_id"],
        ),
        (
            "rain",
            target_rain_div,
            resolved["rain_div_set_op_id"],
            resolved["rain_div_read_op_id"],
            resolved["rain_rest_set_op_id"],
            resolved["rain_restored_read_op_id"],
        ),
    )

    for altered_p, div_target, div_set, div_read, rest_set, rest_read in s4_specs:
        if div_read["verb"] != "env_read" or div_read["op_id"] == div_set["op_id"]:
            return _chk("ENV-05", "missing", f"missing_div_read_{altered_p}")
        if rest_read["verb"] != "env_read" or rest_read["op_id"] == rest_set["op_id"]:
            return _chk("ENV-05", "missing", f"missing_rest_read_{altered_p}")

        div_num = div_read["payload"]["num"]
        for p in PHENOMENA_KEYS:
            t_val = float(div_target[p])
            if abs(float(div_num[f"{p}_forecast"]) - t_val) > 0.01:
                return _chk("ENV-05", "fail", f"{altered_p}_div_forecast_mismatch_{p}")
            act_diff = abs(float(div_num[f"{p}_actual"]) - t_val)
            if p == altered_p:
                if act_diff <= 0.10:
                    return _chk("ENV-05", "fail", f"{altered_p}_div_actual_not_diverged")
            else:
                if act_diff > 0.01:
                    return _chk("ENV-05", "fail", f"{altered_p}_div_other_phenom_shifted_{p}")

        # Ronda 5 (C5): la lectura de divergencia no puede declarar convergencia. Con el fenomeno alterado a mas de 0.10
        # del objetivo y su prevision a 0.01 o menos, |actual - forecast| > 0.01 en ese frame y el predicado de §3.2(6)
        # no se cumple; en la ventana de una interpolacion de 600 s tampoco lo cumplio un frame anterior.
        if float(div_num["conv_b"]) != 0.0:
            return _chk("ENV-05", "fail", f"{altered_p}_div_read_declares_convergence")

        # N20: check_env_ready debe devolver (False, "actual_mismatch"), nunca "not_converged"
        if check_env_ready(div_target, div_read, div_set, b_set) != (False, "actual_mismatch"):
            return _chk("ENV-05", "fail", f"{altered_p}_div_check_env_ready_not_actual_mismatch")

        rest_num = rest_read["payload"]["num"]
        rest_set_tick = float(rest_set["payload"]["num"]["set_tick_ms"])
        if (
            float(rest_num["conv_b"]) != 1.0
            or not (0.0 <= float(rest_num["conv_tick_ms"]) - rest_set_tick <= 1000.0)
            or not (0.0 <= float(rest_num["conv_dtsum_ms"]) <= 1000.0)
        ):
            return _chk("ENV-05", "fail", f"{altered_p}_restored_not_converged")
        if check_env_ready(merged_ov, rest_read, rest_set, b_set) != (True, "ok"):
            return _chk("ENV-05", "fail", f"{altered_p}_restored_check_env_ready_failed")

    # (c) Negativas post-convergencia con conv_b == 1.0 y demas guardas satisfechas (cierra N20 y N22)
    rain_rest_set = resolved["rain_rest_set_op_id"]
    rain_restored_read = resolved["rain_restored_read_op_id"]
    rr_num = rain_restored_read["payload"]["num"]

    if (
        abs(float(rr_num["overcast_forecast"]) - 0.85) > 0.01
        or abs(float(rr_num["fog_forecast"]) - 0.40) > 0.01
        or abs(float(rr_num["rain_forecast"]) - 0.0) > 0.01
    ):
        return _chk("ENV-05", "fail", "rain_restored_forecast_mismatch")

    # (c.1) 3 lecturas post-convergencia con conv_b == 1.0 y *_forecast intactos donde solo cambia un *_actual en 0.015 (N20)
    post_conv_actual_shifts = (
        ("overcast", 0.835),
        ("fog", 0.385),
        ("rain", 0.015),
    )
    for p, shifted_actual in post_conv_actual_shifts:
        mod_read = _clone_outcome_with_num(rain_restored_read, {f"{p}_actual": shifted_actual})
        if check_env_ready(merged_ov, mod_read, rain_rest_set, b_set) != (False, "actual_mismatch"):
            return _chk("ENV-05", "fail", f"post_conv_actual_shift_not_detected_{p}")

    # (c.2) 3 objetivos construidos a 0.015 del *_actual leido dentro del rango valido [0.0, 1.0] (N22)
    for p in PHENOMENA_KEYS:
        shifted_target_val = shift_from_actual_in_range(float(rr_num[f"{p}_actual"]), 0.015)
        mod_target = {**merged_ov, p: shifted_target_val}
        if check_env_ready(mod_target, rain_restored_read, rain_rest_set, b_set) != (False, "actual_mismatch"):
            return _chk("ENV-05", "fail", f"target_shift_from_actual_not_detected_{p}")

    # (c.3) Copia de rain_restored_read con conv_b = 0.0 y *_actual en el objetivo -> (False, "not_converged")
    unconv_read = _clone_outcome_with_num(
        rain_restored_read,
        {
            "conv_b": 0.0,
            "conv_dtsum_ms": -1.0,
            "conv_frame": -1.0,
            "conv_tick_ms": -1.0,
        },
    )
    if check_env_ready(merged_ov, unconv_read, rain_rest_set, b_set) != (False, "not_converged"):
        return _chk("ENV-05", "fail", "unconverged_copy_not_rejected")

    # (c.4) Lectura vieja b_read frente a partial_set -> (False, "stale_env_read")
    if check_env_ready(merged_b_fog, b_read, partial_set, b_set) != (False, "stale_env_read"):
        return _chk("ENV-05", "fail", "stale_read_not_rejected")

    # (c.5) Objetivo con fecha desplazada +3.0 min (14:33 respecto a b_set) -> (False, "date_mismatch"). Ronda 13: con
    # la hora en minutos enteros (+-1 sobre el esperado truncado), una lectura honesta con el cambio de minuto
    # adelantado (hasta -6,969 ms, sonda run_20261123T220611Z) va un minuto por delante del esperado truncado, y un
    # objetivo +2,0 min quedaba a un solo minuto: no se rechazaba.
    bad_date_target = {**merged_ov, "hour_n": 14, "minute_n": 33}
    if check_env_ready(bad_date_target, rain_restored_read, rain_rest_set, b_set) != (False, "date_mismatch"):
        return _chk("ENV-05", "fail", "date_shifted_target_not_rejected")

    # (c.6) Objetivo invalido con overcast = 1.20 -> (False, "invalid_target")
    invalid_target = {**merged_ov, "overcast": 1.20}
    if check_env_ready(invalid_target, rain_restored_read, rain_rest_set, b_set) != (False, "invalid_target"):
        return _chk("ENV-05", "fail", "invalid_target_not_rejected")

    return _chk("ENV-05", "pass", "ok")


def evaluate(part_dir, *, repo_root: Path | None = None) -> dict:
    pdir = Path(part_dir)
    raw_manifest = gate_core.read_json(pdir / "manifest.json")
    manifest = {
        "both": bool(raw_manifest.get("both", True)),
        "build": raw_manifest.get("build"),
        "id": raw_manifest.get("id", SPIKE_ID),
        "identity": raw_manifest.get("identity"),
        "kind": raw_manifest.get("kind", "spike"),
        "params": raw_manifest.get("params") if isinstance(raw_manifest.get("params"), dict) else {},
        "schema": raw_manifest.get("schema"),
    }
    spike_id = str(manifest["id"] or SPIKE_ID)
    build = manifest["build"]
    req_peers = ("server", "client") if manifest["both"] else ("server",)

    samples_dir = pdir / "samples"
    bridge_rows = f03_common.read_jsonl(samples_dir / "bridge.jsonl")
    scen_rows = f03_common.read_jsonl(samples_dir / "scenario.jsonl")
    probe_logs = f03_common.read_jsonl(samples_dir / "probe_log.jsonl")

    def _early_inconclusive(reason: str) -> dict:
        checks = [_chk(cid, "missing", reason) for cid in CHECK_IDS]
        return gate_core.make_verdict(spike_id, 2, checks=checks, metrics={}, reasons=[reason])

    identity = manifest.get("identity")
    if not isinstance(identity, dict):
        return _early_inconclusive("params_unverified")

    if build in ("retail", "diag") and identity.get("git_dirty") is not False:
        return _early_inconclusive("git_dirty")

    peer_builds = identity.get("peer_builds")
    if not isinstance(peer_builds, dict) or any(peer_builds.get(r) != build for r in req_peers):
        return _early_inconclusive("build_mismatch")

    good_hellos = [
        ev
        for ev in bridge_rows
        if ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("ok") is not False
    ]
    for role in req_peers:
        if not any(ev.get("peer") == role for ev in good_hellos):
            return _early_inconclusive("build_mismatch")
    for ev in good_hellos:
        args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
        proto = args.get("proto") if "proto" in args else ev.get("proto")
        h_build = args.get("build") if "build" in args else ev.get("build")
        if proto != "qa0" or h_build != build:
            return _early_inconclusive("build_mismatch")

    git_head = identity.get("git_head")
    try:
        expected_stamp = f03_common.compute_probe_stamp_at_commit(git_head or "", repo_root=repo_root)
    except f03_common.StampSourceUnavailableError:
        return _early_inconclusive("stamp_source_unavailable")

    expected_pv = f"dsbx-qa1+{expected_stamp}"
    if identity.get("probe_stamp") != expected_stamp:
        return _early_inconclusive("artifact_unverified")
    for ev in good_hellos:
        args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
        pv = args.get("probe_ver") if "probe_ver" in args else ev.get("probe_ver")
        if not isinstance(pv, str) or pv == "dsbx-qa1+unstamped" or pv != expected_pv:
            return _early_inconclusive("artifact_unverified")

    ok_params, param_reason = f03_common.verify_eval_params_at_commit(manifest, repo_root=repo_root)
    if not ok_params:
        return _early_inconclusive(param_reason)

    if any(ev.get("ev") == "wire_cap_exceeded" for ev in bridge_rows):
        return _early_inconclusive("wire_cap_exceeded")

    if any(r.get("ev") == "operator_timeout" for r in scen_rows):
        return _early_inconclusive("operator_timeout")

    if any(r.get("tag") == "callback_budget_exhausted" for r in probe_logs):
        return _early_inconclusive("callback_budget_exhausted")

    id_params = identity["params"]
    wire_cap = int(id_params["wire_cap"])
    cases = load_cases()
    idx = _index_bridge(bridge_rows)
    ops = _locate_scenario_ops(idx, scen_rows, cases)

    c00 = _eval_env_00(idx, ops, cases)
    c01 = _eval_env_01(idx, ops, cases, str(build))
    c02, env02_metrics = _eval_env_02(idx, ops, cases, str(build))
    c03 = _eval_env_03(idx, ops, cases)
    c04 = _eval_env_04(idx, ops, scen_rows, cases, wire_cap, str(build))
    c05 = _eval_env_05(idx, ops, cases)

    checks = [c00, c01, c02, c03, c04, c05]
    metrics = dict(env02_metrics)
    metrics["wire_cap"] = wire_cap

    failed = [c["id"] for c in checks if c["status"] == "fail"]
    if failed:
        return gate_core.make_verdict(spike_id, 1, checks=checks, metrics=metrics, reasons=failed)

    tech_reasons: list[str] = []
    for c in checks:
        if c["status"] != "pass" and c["detail"] in ("result_lost", "result_timeout", "operator_timeout"):
            if c["detail"] not in tech_reasons:
                tech_reasons.append(c["detail"])
    if tech_reasons:
        return gate_core.make_verdict(spike_id, 2, checks=checks, metrics=metrics, reasons=tech_reasons)

    if any(c["status"] != "pass" for c in checks):
        missing_ids = [c["id"] for c in checks if c["status"] != "pass"]
        return gate_core.make_verdict(spike_id, 2, checks=checks, metrics=metrics, reasons=missing_ids)

    return gate_core.make_verdict(spike_id, 0, checks=checks, metrics=metrics, reasons=[])
