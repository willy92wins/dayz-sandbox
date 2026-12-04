# S-perf variante B: NOTAS de residuos (30-nov-2026)

Base: 8c82bc3 (partida #13). HOLD del Auditor 10:45 (Europe/Madrid) por completions sin OnFinish y wp_legs sin cruce.
Lane de implementacion: Muse (muse-wonder-1.0) tras DeepSeek GX10 sin entrega (12 min leyendo, 0 ediciones). Sin grok-cli.

## Que cambia en s_perf_eval_b.py (el oraculo sellado s_perf_eval.py NO se toca; gate_core NO se cablea a eval_b; la sonda no cambia: stamp 36b0d66d850a774a)
1. Cada completion de gesto acreditada por cuarto se cruza con un terminal real del motor: fila `row_kind == event` del job de
   gesto con `on_finish_called_b == 1`, `end_tick_ms > 0`, `observed_end_cause` en {cb_canceled, cb_normal} y
   `cb_inst_id == max_cb_inst_at_req_n + 1` (instancia propia). Un cambio de instancia de callback nunca cuenta.
   Cota por cuarto (agregada entre los actores de gesto del step): completions acreditadas <= terminales con end_tick en el
   cuarto +-1000 ms. La evidencia #13 ya trae los terminales (52/52): no hace falta partida nueva.
2. `wp_legs_n` (= dest_reached de la sonda) se cruza con `dest_reached_n` de las filas del job ROAM en el SOLAPE entre
   checkpoints y filas de job (las filas capturadas cubren ~60 s iniciales del job y la ventana de 60 s termina despues de la
   ultima fila): delta de snapshot <= delta interpolada del job + 3 legs por actor roam. Agregado por step (sin mapa entidad->job).
3. Tope fisico por fila de job ROAM (una vez por destino, medido en las filas del job, no en checkpoints de 5 s que subestiman
   el path ~4x): `dest_reached_n <= path_len_m / 3.5 + 1`. Observado en #13: path/dest 5.9-7.1 m por tramo.
4. Mutantes rojos (tests/test_s_perf_evalb_terminals.py y sobre la evidencia real #13): completion fabricada sin terminales,
   completion por cambio de instancia, wp_legs duplicado (R2), dest_reached duplicado en la sonda (R1).
5. (a) Emparejamiento 1:1 GLOBAL terminal<->cuarto (`_assign_terminals_1to1`): cada terminal respalda como mucho UNA
   completion y se asigna a UN solo cuarto, manteniendo la elegibilidad +-1000 ms por cuarto. Antes cada cuarto contaba sus
   terminales de forma independiente y un terminal de frontera (p.ej. tick 541008.0 en #13 inc2) respaldaba a la vez una
   completion de Q3 y otra de Q4 (o Q1 y Q2). El emparejamiento bipartito maximo es EXACTO (Kuhn/augmenting paths, no voraz):
   acepta el caso honesto en el que un terminal de frontera es elegible para Q3 y Q4 pero hay terminales suficientes en total.
6. (b) Cruce ROAM no concluyente (`_roam_series_check`): si NO hay violacion `ds > dj + 3*n_ent` pero la tolerancia
   `3*n_ent >= dj`, el cruce es unresolved (missing, nunca pass), porque no puede descartar wp_legs duplicados. Antes el caso
   dj=3, ds=6 (2x) con 1 actor pasaba por la tolerancia. Prioridad: violacion roja (R1/R2) > no concluyente. En evaluate el
   segundo elemento str ya se interpreta como `PRF-02: {msg} (missing, never pass)`. Las cifras reales de #13 (dj=15.0, 26.9,
   28.7 con n_ent=1,2,2) siguen concluyentes (3*n_ent = 3, 6, 6 < dj).

## Residuos declarados (no bloquean B; el Auditor los conoce)
- (a) seq 6 del primer cluster de inc1 e inc2 cae ~245 ms fuera de la zona de ciclo de 2,6 s ([cancel, cancel+2600]).
  Esas filas no se excusan (estricto fuera de ciclo); el sobrante no llega a `tot > expected` en 2500 ms, asi que PRF-02 sigue en pass.
- (b) MEDIO de Sol: la espera `EMOTE_UNCLEAN_WAIT_S` = 1,5 s (job_free / timeout puede perder el ID) es riesgo de carrera,
  no sello de ausencia. En #13 los 52 ciclos limpiaron.
- (c) MEDIO de Sol: la guarda `SNAP_PRE_GUARD_S` = 1,3 s no garantiza por si sola la cadencia de snapshots de 4-6 s;
  en #13 la cadencia cumple, pero es un margen empirico.
- (d) El tope de 2500 ms fuera de ciclo es la regla del oraculo sellado `bc5b31a`; B no la relaja fuera de las marcas.
- (e) El cruce de terminales es por cuarto y agregado entre actores de gesto (no por actor/evento individual): un terminal de un
  actor podria respaldar la completion de otro dentro del mismo cuarto. El de wp_legs es una cota por solape (+-3 legs por actor),
  no un cruce destino a destino ni una comprobacion geometrica del anillo; la sonda no expone los ticks de llegada por destino
  (hacerlo exigiria cambiar la sonda: nuevo stamp + partida).
- (f) Un wp_legs inflado por debajo de la tolerancia (<=3 legs por actor en el solape) no se detecta.

## Residuos MEDIO (Auditor 11:33)
- (1) La agregacion de terminales es entre actores de gesto del step: el emparejamiento 1:1 es por cuarto y global (un
  terminal respalda una sola completion, en un solo cuarto), pero NO por actor/evento individual. Un terminal del actor A
  puede respaldar una completion del actor B dentro del mismo cuarto.
- (2) El tope fisico de 3,5 m por tramo es empirico (en #13 se observo 5,9-7,1 m/tramo): es un margen, no una cota
  derivada de la geometria.

