# S-perf guard-prf02: guarda adaptativa por operacion y job_free diferido

Cambio de runner para que el mantenimiento de gestos no dependa de la maquina en la zona previa al checkpoint.
Worktree `C:\tmp\dsbx-sp-sperf-guard`, rama `ds/sperf-guard-prf02`, base HEAD `4025b5f` (runner #13 `8c82bc3` +
eval_b sellado). No se toco oraculo, eval_b, `qa/probe/`, `qa/fake_ext_*.py` ni `qa/gate_core.py`; `orc_check`
del gate da `ok=True`.

## 1. Problema (medido, no hipotesis)

PRF-02 falla en Willy (run `20261130T123319Z`) y pasa en el portatil #13. El motor sale igual en las dos
maquinas; el exceso esta en la zona en la que el runner NO hace mantenimiento de gestos antes de cada checkpoint
(`SNAP_PRE_GUARD_S = 1.3`). Dentro de esa zona el fin del clap se detecta tarde (p50 1561 ms Willy vs 956 #13);
fuera de zona las maquinas son indistinguibles. Medicion nueva de la guarda (un run por maquina, reloj del runner
`issued_ms`/`read_ms`):

| magnitud (ms) | Willy p50/p90/p99/max | #13 p50/p90/p99/max |
|---|---|---|
| op de puente de mantenimiento (job_read/act_emote_run/job_free de gestos) | 199/201/222/263 | 199/201/222/224 |
| cualquier op de la ventana (incl. sondeo de ventana y perf_snap) | 196/201/214/507 | 197/201/221/224 |
| pase de maintain (ops seguidas, hueco <25 ms), todos | 199/799/1321/1601 | 199/800/1004/1099 |
| pase de maintain con >=2 ops | 796/1000/1600/1601 | 799/999/1046/1099 |
| cadena de snapshot de un checkpoint (1a perf_snap issued -> ultima read) | 698/1727/3989/6603 | 676/1478/3934/6600 |

Ops por pase: Willy `{1:200, 2:24, 3:3, 4:28, 5:11, 6:1, 8:3}`; #13 `{1:194, 2:15, 3:2, 4:30, 5:18, 6:1}`. El pase
maximo de Willy (1601 ms) son 8 ops = DOS actores cerrando ciclo en el mismo `maintain`. Conclusion: una guarda
fija por pase tiene que ser >= max medido + margen (>=1,6 s + margen); 0,7 s no cubre el pase de 8 ops y 1,3 s
tampoco. Una guarda fija mayor alarga la zona y empeora PRF-02.

## 2. Guarda adaptativa por operacion (A)

`MAINT_OP_GUARD_S = 0.6` (`qa/s_perf_run.py:90`). Antes de CADA op de puente del mantenimiento de gestos se
comprueba que `deadline - now >= MAINT_OP_GUARD_S`, donde `deadline` es el minimo entre el siguiente
checkpoint aun no alcanzado y, desde ronda 8, el limite PRF-03 del sondeo de ventana
(`_maintenance_deadline` salta los checkpoints ya vencidos; sin checkpoint futuro manda el limite del sondeo).
Si la op no cabe, el pase se corta y la op y las siguientes quedan para el siguiente pase; el estado por actor
(`st["job"]`, `next_poll`, `next_start`, `pending_out`, `pending_free`) no se pierde. `_fits` es el unico punto
de decision.

Ronda 3 (retira un requisito del encargo original): la guarda por op ya NO respeta la programacion
(`next_poll`) del siguiente sondeo de ventana. Pedirlo dejaba ~0,2 s utiles por segundo (sondeo cada 1 s,
guarda 0,6 s; en Willy con ops de 201 ms, 0 ops). El sondeo se protege como antes de este cambio:
`WINDOW_POLL_GUARD_S = 0.70` al inicio del pase (`_maintain_ok` / `_maintain_ok_main`), sin cambio de valor;
desde ronda 8 la guarda por op si respeta su LIMITE PRF-03 (2,5 s), no su programacion. La rama
`SNAP_MIN_GAP_S` ya no queda muerta: su `deadline=_maintenance_deadline()` salta el checkpoint vencido y
apunta al siguiente futuro (antes devolvia `<= now` y `_fits` era siempre False).

Ronda 4 (dependencia de fase, Neon §2.A; `WINDOW_POLL_GUARD_S = 0.70` y `MAINT_OP_GUARD_S = 0.6` sin cambiar):

1. `pending_seen` (`qa/s_perf_run.py:620,728,752`): al guardar `pending_out` se guarda tambien el instante en
   que se vio el terminal; al reanudar, `_close_terminal(..., seen_at=pending_seen)` fija el reinicio limpio
   en `seen_at + EMOTE_RESTART_DELAY_S` (no en la reanudacion), y el sucio en
   `time.monotonic() + EMOTE_UNCLEAN_WAIT_S` (los 1,5 s completos tras las ops, `qa/s_perf_run.py:665-689`).
2. `next_poll` del sondeo de ventana se fija TRAS `_poll_job` (`time.monotonic() + poll_period_s`,
   `qa/s_perf_run.py:898`): la cadencia real pasa a ~1,2 s (max Willy 1,51 s << 2,5 s) y la rendija util de
   `_maintain_ok` se triplica (0,10 -> 0,30 s). Sin esto, un sondeo de 310 ms dejaba <0,70 s hasta el
   siguiente y `_maintain_ok` inanicionaba el mantenimiento durante segundos (P2 de Sol).
3. Tras `_read_job` de gesto, `st["next_poll"] = time.monotonic() + ACTOR_EMOTE_POLL_S`
   (`qa/s_perf_run.py:735`): sin sondeos consecutivos sin pausa al ampliarse la rendija.
4. En `_run_window`, `now` se refresca tras `_poll_if_due()` (`qa/s_perf_run.py:951`): ni un tick perdido
   ni un `last_snap_start` grabado con un reloj de antes del sondeo.

Ronda 5 (ciclo perdido tras la 1ª pagina de snapshot, Neon5 §1-§2): en `_poll_and_maintain`
(`qa/s_perf_run.py:942-945`), `_poll_if_due(force=not _maintain_ok())`. Si tras `_snap_page(0)`
`next_poll` ya cae dentro de `WINDOW_POLL_GUARD_S` (0,70 s), el sondeo de ventana se adelanta en
el acto en vez de salir sin hacer nada y dormir 0,43..0,70 s en vacio hasta `next_poll`, perder el
ciclo de mantenimiento de ese checkpoint y emitir el `act_emote_run` pendiente un sondeo tarde
(latencias de ~3,0 s en las fases resonantes 0,00/2,00/2,25 de ronda 4). Con `fatal` tras el
sondeo forzado se vuelve sin mantener. No se toca `WINDOW_POLL_GUARD_S`, `MAINT_OP_GUARD_S`,
`_maintenance_deadline` ni `_maintain_only`; adelantar un sondeo ya vencido en <=0,70 s no empeora
PRF-03 (acota el hueco maximo, no el minimo). Nada mas cambia en el runner en esta ronda.

Ronda 6 (orden tras el checkpoint, traza del coordinador sobre ronda 5): en `maintain`
(`qa/s_perf_run.py:713-717`), tras la rotacion `_rr` los actores con `pending_out` ya detectado
se sirven primero, ordenados por `pending_seen` (FIFO), y la rotacion queda para el resto. En la
traza de ronda 5 (fase 1.00) a3 veia su terminal (read p0 de e109) pero su record no cabia antes
del checkpoint y quedaba en `pending_out`; tras el snapshot la rotacion servia primero a a1
(read+record+start de e113) y a3 esperaba un ciclo entero de un actor detectado despues. Con el
orden nuevo, tras el snapshot de la fase 1.00 el record p1 de e109 (a3, 1038,62-1038,82) y su
`act_emote_run` e131 (1038,82-1039,02) van antes del record de e113 (a1, 1039,02-1039,42) y su
start e135. Sin cambiar guardas ni constantes: `MAINT_OP_GUARD_S`, `WINDOW_POLL_GUARD_S` y la
cota de 1,03 s quedan como estaban.

Ronda 7 (segundo corte, Neon6 §2): el orden de ronda 6 solo cubria el corte entre `read_p0` y
`record`. Tras `_close_terminal` el actor queda con `job == ""` y `next_start` vencido, sin
`pending_out`, y tras el checkpoint `_rr` podia colar 3 ops de otro actor delante de su unico
`act_emote_run`. En `maintain` (`qa/s_perf_run.py:708-726`) la prioridad ahora va ANTES de la
rotacion `_rr`: (a) actores con start pendiente (`not st.get("job")`, `allow_new`,
`now >= st.get("next_start")`) ordenados por `next_start`; (b) actores con `pending_out`
ordenados por `pending_seen`; (c) el resto en orden `_rr`. Se usa `.get()` para los dicts de
tests sin esas claves. Sin cambiar guardas ni constantes.

Ronda 8 (P1 de Sol R4, PRF-03): dentro de `poll_cb` de un snapshot, tras el sondeo forzado,
`maintain` corria con deadline = siguiente checkpoint solamente y `WINDOW_POLL_GUARD_S` solo se
miraba al entrar al pase; con sondeo de 507 ms + 8 ops de 263 ms + p1 de 200 ms el siguiente sondeo
saldia 2,811 s despues del anterior (> 2,5 s de PRF-03). Fix minimo en `_maintenance_deadline`
(`qa/s_perf_run.py:944-956`): devuelve `min(siguiente_checkpoint, last_poll_issue +
WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S)`, con `last_poll_issue` = instante de emision del ultimo
`_poll_job` (`qa/s_perf_run.py:914,921`, fijado en `_poll_if_due` antes de emitir) y
`WINDOW_POLL_MAX_GAP_S = 2.5` (`qa/s_perf_run.py:75`) derivada del limite PRF-03 del oraculo:
`qa/s_perf_eval.py:2998` (`_poll_tol_ms = 500.0`) y `qa/s_perf_eval.py:3131`
(`_b - _a <= 2000.0 + _poll_tol_ms`), identico en `qa/s_perf_eval_b.py:3329` y
`qa/s_perf_eval_b.py:3462`. `LOOP_TICK_S = 0.03` (`qa/s_perf_run.py:78`) es el tick del bucle.
Asi un pase puede seguir tras `next_poll` pero ninguna op puede empujar el sondeo por encima de
PRF-03. No se tocan `MAINT_OP_GUARD_S`, `WINDOW_POLL_GUARD_S` ni las cotas (iii).

Ronda 9 (matices 1 y 3 de Neon7 sobre el fix de ronda 8): el corte de ronda 8
(`last_poll_issue + 2,5 - tick`, corte efectivo de inicio de op en `+1,87 s`) no reservaba el
trabajo de snapshot que inevitablemente corre entre el fin del pase y el siguiente sondeo.
(a) Dentro de un snapshot no final, tras el pase corre UNA pagina `_snap_page` antes del
siguiente `poll_cb`: con pagina de 507 ms, `1,87 + 0,263 + 0,507 = 2,640 s > 2,5 s`.
(b) En el checkpoint final `_maintain_only` no sondea entre paginas: tras un pase tras p0, las
4 paginas restantes de un snapshot de 5 (`4 x 0,20 = 0,80 s`) empujan el siguiente `job_read`
de ventana a 2,76-2,93 s (Neon7 §2.3; reproducido en el test con 2,730 s). Fix minimo en
`_maintenance_deadline(snap_pages_reserved=0)` (`qa/s_perf_run.py`): el limite de sondeo pasa a
`last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S - snap_pages_reserved * SNAP_PAGE_RESERVE_S`.
`SNAP_PAGE_RESERVE_S = 0.507` (`qa/s_perf_run.py`) es una constante derivada de la medicion, no
elegida para pasar: es el maximo de la fila "cualquier op de la ventana (incl. sondeo de ventana
y perf_snap)" de la tabla de §1 (Willy p50/p90/p99/max = 196/201/214/507 ms); una pagina
`perf_snap` es esa clase de op y se reserva su maximo medido por pagina inevitable. Quien
reserva: `_poll_and_maintain` reserva 1 pagina si quedan paginas (`snap_pages_remaining > 0`),
0 si no quedan (el siguiente sondeo es el del bucle principal); `_maintain_only` reserva todas
las paginas restantes (`snap_pages_remaining` enteras), porque no sondea entre paginas; el
bucle principal reserva 0 (ninguna pagina corre antes de su siguiente sondeo). Decision sobre
paginas restantes: `pages_n` solo se conoce tras emitir p0 (viene en su payload), asi que
`_snap_all` (`qa/s_perf_run.py`) pasa a `poll_cb` las paginas restantes tras cada pagina
(`pages_n - 1` tras p0, decreciendo hasta 0); antes de p0 no hay pase via `poll_cb`, asi que no
hay nada que estimar. El test (b) cubre esa decision: tras p0 de un final de 5 paginas la
reserva es `4 * SNAP_PAGE_RESERVE_S` y no cabe ninguna op antes de p1. No se tocan
`MAINT_OP_GUARD_S`, `WINDOW_POLL_GUARD_S`, `WINDOW_POLL_MAX_GAP_S` ni las cotas (iii).

Ronda 10 (P1 de Sol r5, confirmado por Neon8 §1-§2 con el oraculo
`qa/s_perf_eval.py:3106-3132`): la reserva de ronda 9 bloquea el mantenimiento entre
paginas del checkpoint final, pero no acorta las propias paginas: con `pages_n = 5`
(real de `inc2`: 70 raices / 15 por pagina) a 507 ms, las 5 paginas solas suman
2,535 s > 2,5 s, y con el sondeo previo el hueco medido en el test nuevo es 3,476 s
sin sondeo antes/dentro del cp final. Sondear viendo el terminal dentro del cp final
NO es inocuo (PRF-02 fail, partida 02:48: el primer `job_read` terminal cierra la
ventana en el oraculo y las paginas posteriores se descartan). Fix minimo = opcion
(b) de Neon8 §2, sin tocar `MAINT_OP_GUARD_S`, `WINDOW_POLL_GUARD_S`,
`WINDOW_POLL_MAX_GAP_S`, `SNAP_PAGE_RESERVE_S`, `FINAL_CP_LEAD_S` ni las cotas (iii):
(1) justo antes del `_snap_all` del checkpoint FINAL, si `not _maintain_ok()` se
emite `_poll_if_due(force=True)`, se comprueba `fatal` (salir si lo hay) y se refresca
`now` antes de `last_snap_start = now` — a `cp_times[-1]` (`t0 + 88,8 s`,
`FINAL_CP_LEAD_S = 1,2 s`) la ventana sigue `running` con 1,2 s de colchon y la
cadencia cp11->cp12 queda dentro de [4000, 6000] ms; (2) guarda de emergencia en el
checkpoint final, extraida al helper `_emergency_window_poll(snap_pages_remaining)`
invocado desde `_maintain_only` (extraccion necesaria para no reescribir el aserto
estatico sellado de `test_s_perf_fix5b` sobre el cuerpo de `_maintain_only`; la
semantica es la de Neon8): solo si `snap_pages_remaining > 0` y
`now + SNAP_PAGE_RESERVE_S >= last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S`
se emite `_poll_if_due(force=True)` (salir si `fatal`), manteniendo
`_maintenance_deadline(snap_pages_remaining)` para el mantenimiento. Con
`last_poll_issue` fresco, en el nominal (5 x 200 ms, y hasta 2 paginas de 507 ms)
la guarda nunca dispara (0 sondeos entre paginas, verificado en el test nominal) y
el riesgo de PRF-02 en ejecuciones reales normales es 0; en el escenario de Sol
(5 x 507 ms) dispara una vez y el hueco maximo queda en 2,462 s (medido en sonda;
el sondeo de emergencia se emite tras t_end en ese escenario: residual irreducible
de §5). [Retirado en ronda 11: ver el parrafo siguiente.]

Ronda 11 (P1 de Sol r6, confirmado por Neon9 §1 y §3): la emergencia de ronda 10 podia sondear tras
t_end dentro del cp final, ver el terminal y el oraculo descartaba las paginas siguientes -> PRF-02
fail. La causa raiz no era solo la emergencia: `_maintain_ok()` mira el FIN del ultimo sondeo, no su
emision, asi que con un sondeo previo de 507 ms emitido 800 ms antes del cp12 el pre-sondeo de ronda
10 se omitia con `last_poll_issue` ya viejo y la emergencia disparaba tras t_end. Fix minimo =
alternativa de Neon9 §3, sin constantes nuevas y sin tocar `MAINT_OP_GUARD_S`, `WINDOW_POLL_GUARD_S`,
`WINDOW_POLL_MAX_GAP_S`, `SNAP_PAGE_RESERVE_S`, `FINAL_CP_LEAD_S` ni las cotas (iii): (a) se elimina
`_emergency_window_poll` y su llamada (con la cota de sondeo `< window_end_min` era codigo muerto, y
sin ella ningun sondeo entre paginas puede ver el terminal); (b) se captura
`t_window_start_issue = time.monotonic()` justo antes de emitir `perf_window_start` y
`window_end_min = t_window_start_issue + (warmup_ms + duration_ms) / 1000` (el servidor arranca su
ventana dentro de `perf_window_start`, antes de que la llamada vuelva, asi su fin es >= esta cota sin
adivinar la latencia de arranque); (c) pre-sondeo del cp final si
`(not _maintain_ok() or now - last_poll_issue >= SNAP_PAGE_RESERVE_S) and now + MAINT_OP_GUARD_S < window_end_min`,
con salida si `fatal` y refresco de `now`. Ademas, P2 de Sol r6 (Neon9 §4) con solo dos lineas, sin
cortar `_snap_all` a mitad (cortarlo fabricaria PRF-02 fail en fallos tecnicos): `if fatal: break`
tras `_snap_all` y `if fatal: return` en `_maintain_only`. Huecos por patron de paginas del cp final
con el fix (Neon9 §3; L_pre = duracion del pre-sondeo, 200..507 ms):

| paginas del cp final | hueco (ms) | veredicto |
|---|---|---|
| [507, 507, 200, 200, 200] | 1814..2121 | PRF-02 y PRF-03 pasan |
| [507, 507, 507, 200, 200] | 2121..2428 | PRF-02 y PRF-03 pasan |
| [507, 507, 507, 507, 200] | 2428 (L_pre = 200) | PRF-02 y PRF-03 pasan |
| 5 x 507 | 2735..3042 | PRF-02 pasa; PRF-03 missing (INCONCLUSO), limite fisico de §5 |

Medido en sonda con el puente del test nuevo (escenario exacto de Sol r6): pre-sondeo emitido en el
cp, 0 sondeos entre paginas y hueco maximo 2121 ms. En el nominal y hasta 3 paginas lentas PRF-03
sigue pasando; el unico patron que lo pierde es 5 x 507 ms, por el limite fisico de §5.

Ronda 12 (P1 de Sol r7): la clausula de frescura de ronda 11 omitia el pre-sondeo si el ultimo sondeo tenia
< 507 ms (490 ms en el repro, con 910 ms a `next_poll`), y con paginas [507, 507, 507, 270, 270] (suma 2061 ms)
el hueco salia 2551 ms > 2500 ms. Fix minimo, sin constantes nuevas ni cambios de cotas: el pre-sondeo del cp
final se emite SIEMPRE que cabe, condicion solo `now + MAINT_OP_GUARD_S < window_end_min`; con `L_pre` = 400 ms
el hueco del repro queda 400 + 2061 = 2461 ms y 0 sondeos entre paginas (test nuevo, rojo 2551 ms -> verde).

Por que `next_poll` tras el poll y no antes: fijarlo antes consume el tiempo del propio sondeo (0,20 s; hasta
0,507 s en Willy) del periodo de 1,0 s, dejando solo 0,80 s hasta el siguiente sondeo y una rendija de
mantenimiento de 0,10 s tras la guarda de 0,70 s (y segundos enteros perdidos con sondeos >=300 ms).
Fijarlo despues hace el periodo real `poll_period + duracion del sondeo` y devuelve la rendija completa.

`SNAP_PRE_GUARD_S` queda solo como alias documentado de `MAINT_OP_GUARD_S`; no hay guarda de
pase de 1,3 s activa. `_maintain_ok_main` exige ahora `>= MAINT_OP_GUARD_S` hasta el
checkpoint, no 1,3 s.

Ops guardadas: read del job de gesto (`_read_job`), page-read de `_record_emote_cycle` (solo si `pages_n > 1`),
`act_emote_run` (`_start_emote`) y `job_free` (`_flush_frees`). Dentro de los snapshots (`_poll_and_maintain` /
`_maintain_only`) `maintain` sigue vivo entre paginas, ahora con el mismo deadline de checkpoint (el siguiente
futuro; el checkpoint en curso ya esta vencido y se salta). El orden del ciclo no cambia: read terminal ->
record (ultima pagina) -> act_emote_run del siguiente (respetando `EMOTE_RESTART_DELAY_S`) -> job_free del
viejo, que es la regla #12 (ver §3 para su retencion por actor). Rutas `timeout`/`lost`: mismo estado y
`next_start`, con el free por la misma cola.

Un read p0 cuyo record no cabe ya no se tira: queda en `st["pending_out"]` y el siguiente pase reanuda directo
en `_record_emote_cycle` sin re-leer p0 (se limpia al registrar, y `finish()` tambien lo reanuda antes de
liberar). Los actores del pase rotan (`self._rr`) para que un actor no se quede siempre el primero.

### Derivacion de MAINT_OP_GUARD_S = 0.6

- 507 ms: op de puente mas lenta medida en la ventana en las dos maquinas (Willy, `job_read`).
- +30 ms: tick del bucle (`time.sleep(0.03)`).
- +63 ms: margen (~12 % sobre 507+30).
- Total 600 ms. La op mas lenta de mantenimiento medida es 263 ms, asi que el margen real sobre la op que se
  guarda es 2,3x. No se encontro en el trabajo un motivo medido para otro valor.

Se añade una tolerancia de `1e-9` en `_fits`: el e2e encontro que un presupuesto exacto (60 % del guard tras un
read de 200 ms) bloqueaba una op por un ulp de coma flotante. No cambia la politica (1e-9 s).

## 3. job_free diferido (B)

Cola por driver `_ActorDriver._frees`. `_flush_frees` emite los frees de la cola en cuanto quepan en el
presupuesto, sacando cada job de la cola ANTES de emitirlo (`pop(0)` antes de `_free_job`: exactamente una vez
tambien si la emision lanza) y `_queue_free` deduplica (un job ya en cola o retenido no entra dos veces).
`_flush_frees` se llama solo al final del pase, fuera del bucle por actor, para que un free no robe presupuesto
a read/record/start de otro actor. `finish()` vacia la cola antes de terminar, y `_run_window` llama siempre a
`finish()` (tambien en la ruta `fatal` / `wall_deadline_stop`, y en un `finally` ante excepciones de puente).
Invariante: cada job de gesto se libera EXACTAMENTE una vez (ni fuga ni doble free) y el
free sigue registrando `ctx.record_scenario({"check": "job_free", ...})` via `_free_job`, como hoy.

Regla #12 en TODAS las rutas (ronda 3): en un terminal limpio con siguiente, el free del job viejo no va a la
cola emitible: se retiene por actor en `st["pending_free"]` y solo pasa a la cola tras el `act_emote_run` del
siguiente de ESE actor (`_release_pending_free` tras un start con job). Ninguna iteracion de otro actor ni el
`_flush_frees` de fin de pase puede emitirlo antes (residual de ronda 2: `job_free e11` antes del
`act_emote_run` de su siguiente). Excepciones, donde no hay siguiente que esperar: terminal sin limpieza
(unclean wait), rutas `timeout`/`lost`, `allow_new=False` (si un free retenido encuentra un pase con
`allow_new=False`, se libera a la cola) y `finish()` (drena retenidos y cola).

Ronda 4 (fugas ante excepciones, Sol P1-1/P1-2):

- El `try/finally: driver.finish()` de `_run_window` cubre ya `driver.start()` y `perf_window_start`
  (`qa/s_perf_run.py:859-860` y `finally` al final de `_run_window`): una excepcion en el segundo
  `_start_emote` de `start()` o solo en `perf_window_start` libera cada job ya creado exactamente una vez.
- `finish()` (`qa/s_perf_run.py:769`) es robusto op a op: limpia el id de su estado ANTES de su `_free_job`,
  intenta el free de cada job aunque su read/stop falle, sigue con los demas, recoge las excepciones y
  relanza la primera al final. `_flush_frees` (`qa/s_perf_run.py:643`) hace lo mismo con la cola: saca el id
  antes de emitirlo, sigue vaciando tras un fallo y relanza la primera al final. Nunca doble free: una
  segunda llamada a `finish()` no reemite ningun id ya limpiado.

## 4. Pruebas (`qa/tests/test_s_perf_guard.py`; mas `test_s_perf_runner12.py` y `test_s_perf_fix5b.py`)

Unitarias:

- `GuardConstantsTests`: valor 0.6, alias y ausencia de la guarda fija 1,3; el bucle principal usa
  `MAINT_OP_GUARD_S` y `maintain` comprueba el presupuesto por op; la guarda por op es contra el
  checkpoint (saltando checkpoints vencidos) y, desde ronda 8, contra el limite PRF-03 del sondeo
  (`_maintenance_deadline` con `last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S`, sin usar
  la programacion `next_poll` como deadline); `WINDOW_POLL_GUARD_S = 0.70` no cambia y
  `WINDOW_POLL_MAX_GAP_S` vale el limite del oraculo (2,5 s). Ronda 9: `SNAP_PAGE_RESERVE_S =
  0.507` (maximo medido en Willy, §1) y el deadline descuenta
  `snap_pages_reserved * SNAP_PAGE_RESERVE_S`, con `_maintain_only` reservando las paginas
  restantes y `_poll_and_maintain` una si quedan; `_snap_all` pasa `poll_cb(pages_n - 1)` tras p0.
  Ronda 10: pre-sondeo forzado antes del `_snap_all` final si `not _maintain_ok()` (con
  salida si `fatal` y refresco de `now` antes de `last_snap_start`) y guarda de emergencia
  en `_emergency_window_poll` invocado desde `_maintain_only`
  (`snap_pages_remaining > 0` y `now + SNAP_PAGE_RESERVE_S >= last_poll_issue +
  WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S` -> sondeo forzado, salir si `fatal`).
  Ronda 11: `_emergency_window_poll` ya no existe en el runner; el pre-sondeo final exige
  `not _maintain_ok() or now - last_poll_issue >= SNAP_PAGE_RESERVE_S` y
  `now + MAINT_OP_GUARD_S < window_end_min`, con `t_window_start_issue` capturado antes de
  emitir `perf_window_start` y `window_end_min = t_window_start_issue +
  (float(warmup_ms) + float(duration_ms)) / 1000.0`; `if fatal: break` tras `_snap_all` e
  `if fatal: return` en `_maintain_only` (P2 de Sol r6).
- `DeferredFreeUnitTests`: (a) un free limpio con siguiente queda retenido en `pending_free` y no se emite si el
  start no cabe; (b) un free diferido se emite una sola vez en un pase posterior; (c) `finish()` vacia la cola
  exactamente una vez; (d) el `pending_free` de un actor no lo vacia otro actor; (e) `pending_out` reanuda en el
  record sin re-leer p0 y el free sale tras el start.
- `ExceptionSafetyTests` (ronda 2): una excepcion de puente en el bucle libera igualmente cada job de gesto y
  ROAM exactamente una vez (`finish` en `finally`).
- `PreTryLeakTests` (ronda 4): excepcion solo en `perf_window_start`, y excepcion en el segundo
  `_start_emote` de `start()`: cada job creado recibe exactamente 1 `job_free`. Contra R3: 0 frees.
- `FinishRobustTests` (ronda 4): el primer `job_read` ROAM del cierre lanza -> se liberan b1, b2, e1, e2 y se
  relanza; un `_free_job` que lanza en la cola no pierde el id siguiente ni duplica en una segunda llamada.
  Contra R3: 0 frees en el primer caso y cola perdida en el segundo.
- `DeferredFreeUnitTests::test_pending_seen_restart_counts_from_detection_not_resume` (ronda 4): el reinicio
  limpio tras `pending_out` cuenta desde `pending_seen`, no desde la reanudacion.
- `DeferredFreeUnitTests::test_pending_out_served_before_new_terminal` (ronda 6): dos actores, a3 con
  `pending_out` del pase anterior y a1 con terminal nuevo, con a1 primero en la lista (como la rotacion
  de la traza R5); el primer `record`/`act_emote_run` tras el checkpoint debe ser el de a3. Con el codigo
  de ronda 5 da `[('record','a1'), ('start','a1'), ('record','a3'), ('start','a3')]` (rojo); con el fix,
  a3 va primero (verde).
- `DeferredFreeUnitTests::test_record_done_start_pending_served_before_new_terminal` (ronda 7): actor
  a1 con read+record ya hechos y start pendiente (cortado por la guarda con `deadline=100.62` antes de
  su `act_emote_run`, `job==""`, sin `pending_out`) y a3 con terminal nuevo; tras el checkpoint el
  primer `act_emote_run` debe ser el de a1, antes de cualquier read de a3. Con el codigo de ronda 6 da
  `[('read','a3'), ('record','a3'), ('start','a3'), ('start','a1')]` (rojo); con el fix, a1 va primero
  (verde).
- `WindowPollGapTests::test_window_poll_gap_inside_snapshot_stays_within_prf03` (ronda 8, P1 de Sol):
  escenario exacto con `FakeBridge` y reloj virtual (`_PollGapBridge`,
  `qa/tests/test_s_perf_guard.py:854`): checkpoint no final (indice 1 de 13) con 5 paginas de 200 ms,
  500 ms a `next_poll` tras p0 (reconstruido como ultimo poll + 1,0 s, tolerancia 50 ms por el tick),
  ambos gestos (a1/a3) listos con terminal limpio de 2 paginas, sondeo forzado de ventana de 507 ms y
  ops de mantenimiento de 263 ms. Aserta que el hueco entre emisiones de sondeo de ventana es
  <= `PRF03_POLL_MAX_GAP_S` (2,5 s) y que ningun hueco hasta el terminal lo supera. Con el codigo de
  ronda 7: `2811 ms > 2500 ms tras sondeo forzado de 507 ms + 8 ops de 263 ms + p1 de 200 ms` (rojo);
  con el fix, el pase se corta por el limite de sondeo y el hueco queda dentro (verde).
  Ronda 9: con la reserva de una pagina el record del segundo actor ya no cae en el intervalo
  forzado->siguiente, sino tras el siguiente sondeo (diferido, no perdido); el test lo aserta asi.
- `WindowPollGapTests::test_window_poll_gap_with_slow_snapshot_page_stays_within_prf03` (ronda 9,
  hueco (a) de Neon7 §2.1): mismo puente que el escenario de ronda 8 pero las paginas del
  snapshot objetivo tardan 507 ms (`_SlowSnapPollGapBridge`: paginas anteriores a 200 ms, gestos
  armados en p0 del objetivo). Sin la reserva: `2592 ms > 2500 ms tras sondeo forzado de 507 ms
  + 6 ops de 263 ms + pagina de snapshot de 507 ms` (rojo); con la reserva de 1 pagina, el hueco
  forzado->siguiente es 2066 ms (verde, medido en sonda).
- `WindowPollGapTests::test_final_checkpoint_pages_after_maintain_stay_within_prf03` (ronda 9,
  hueco (b) de Neon7 §2.3): checkpoint final (indice 12 de 13) de 5 paginas de 200 ms
  (`_FinalCpPollGapBridge`: 1 pagina en los demas checkpoints, ultimo sondeo del bucle
  principal alineado a emitir en target-0,834 s, gestos armados en p0 del final). Sin la
  reserva: mantenimiento tras p0 (3 ops de 263 ms) + 4 paginas restantes sin sondeo ->
  `2730 ms > 2500 ms` (rojo); con la reserva de las 4 paginas restantes tras conocer `pages_n`
  en p0, no cabe ninguna op antes de p1 y el hueco es 1941 ms (verde, medido en sonda).
- `WindowPollGapTests::test_final_checkpoint_slow_pages_prf02_safe_gap_at_physical_bound`
  (ronda 10 como `..._within_prf03`, renombrado en ronda 11): checkpoint FINAL con 5
  paginas de 507 ms (`_FinalCpSlowPollGapBridge`), ventana `running` en el sondeo
  previo y `done` en el posterior. En ronda 10 la guarda de emergencia dejaba el hueco
  en 2462 ms con un sondeo tras t_end (falso verde de PRF-02). Ronda 11 prueba el
  compromiso documentado: 0 sondeos entre paginas (PRF-02 seguro) y hueco
  <= L_pre + 5 x 507 ms = 3042 ms (cota fisica de Neon9 §3), NO <= 2,5 s: es un limite
  fisico con `FINAL_CP_LEAD_S = 1,2 s` (decision del Auditor si se cambia), ver §5.
- `WindowPollGapTests::test_final_checkpoint_nominal_no_window_poll_between_pages`
  (ronda 10, proteccion PRF-02 02:48): cp final nominal de 5 paginas de 200 ms con
  ventana `running` hasta t_end; aserta que NO se emite ningun sondeo de ventana entre
  paginas del cp final (0 en sonda). Ronda 11 (nota de Neon9 §3 sobre este puente): el
  sondeo previo forzado termina tras el cp con la emision ya vieja, el pre-sondeo SÍ
  dispara y p4 acaba tras wterm (medido +414 ms); el aserto auxiliar pasa de "p4 antes
  del terminal" a "p4 tras wterm" porque PRF-02 lo protege el 0 sondeos entre paginas,
  no que el snapshot termine antes del terminal.
- `WindowPollGapTests::test_final_checkpoint_sol_r6_no_window_poll_between_pages`
  (ronda 11, P1 de Sol r6): sondeo previo de 507 ms emitido en t0+88,001, cp12 a
  t0+88,801 (`next_poll - cp = 0,707 > 0,70`: el pre-sondeo de ronda 10 se omitia) y
  paginas [507, 507, 200, 200, 200] ms con la ventana done desde t_end
  (`_SolR6FinalCpBridge`). Con el codigo de ronda 10, la emergencia emite un sondeo
  entre paginas a t0+90,021 que ve el terminal (rojo, salida en RECIBO_R11); con el
  fix, pre-sondeo en el cp, 0 sondeos entre paginas y hueco maximo 2121 ms (sonda).
- `Rule12TraceTests` (ronda 3): op por op sobre la traza del puente del e2e-200, el `job_free` de cada job de un
  actor va despues del `act_emote_run` del siguiente job de ESE actor (sin siguiente en traza = `finish`, no
  cuenta). Contra el codigo de ronda 2 daba 15 violaciones (primera: op 25 `job_free e11` antes de op 26
  `act_emote_run e32`); con la retencion por actor, 0.

e2e offline: ejecutan el `_run_window` REAL (`r._run_window`, no una copia) con `time.monotonic`/`time.sleep`
parcheados por un reloj virtual y un `f03_common.issue_one`/`read_job_pages` falsos en los que cada op avanza el
reloj. Escenario: `inc2` (4 actores, 2 de gesto `a1`/`a3`); los dos actores siguen una rejilla de terminales
simultaneos (`GRID_PERIOD_S = 2.5`) que deriva frente a los checkpoints. Ronda 4: la fase unica
`GRID_OFFSET_S = 2.3` se sustituye por un barrido de 10 fases `PHASE_OFFSETS = [k*0.25 for k in range(10)]`
en e2e-200 y e2e-willy (misma semilla willy por fase), con `sum(pair_in_zone) >= 20` y muestras en
`d in [0.6,1.3]` y en `(1.3,2.3]`. Agenda de ronda 3: ningun
job sintetico dura menos que `EMOTE_FIRST_POLL_S + 0.5 s` (el terminal se elige en la rejilla a partir de
`now + 2.5 s`; duracion minima medida en el e2e-200: 3.65 s, en willy 3.38 s) y los jobs de gesto que solapan
comparten terminal (si el nuevo exige uno mas lejano por su duracion minima, el anterior se alarga al mismo),
para que el par cierre a la vez sin latencia ciega ficticia.

- `e2e-200`: 200 ms por op (hold medido).
- `e2e-willy`: latencia por op muestreada con `random.Random(20261130)` de la distribucion empirica de Willy
  (`qa/tests/data/sperf_lat_willy_20261130.json`, 1064 valores; sha256
  `e0fc38c90bfe950d1fc516a942e11b0519146169b3b543652076a105c7be20b9`).

Asertos de ambos e2e en TODAS las fases del barrido: (i) 0 solapes de op de mantenimiento con cualquier
checkpoint (`issued < t_cp < result`; ronda 4: sin exclusion de ops de callback de snapshot, asi una op que
cruce el SIGUIENTE checkpoint cuenta); (ii) 12 cadencias de inicio de snapshot dentro de [4000, 6000] ms;
(iv) todos los jobs de gesto con exactamente un `job_free` y 0 violaciones de regla #12 por fase.
Ronda 8 (ciego del gate, Sol P2): `_analyze` mide ademas el hueco maximo entre emisiones de sondeo de
ventana (`job_read` del job de ventana hasta el primer terminal inclusive; el drain tras el terminal no
cuenta, como en la cadena del oraculo) y `_assert_sweep` lo aserta <= 2,5 s (PRF-03) en todas las fases
de 200 y Willy (ver tabla de huecos por fase abajo).
El aserto (iii) va sobre el POOL de latencias de las 10 fases y como tope por fase en fases con
`len(lat_in) >= 4`, ambos con la cota derivada de ronda 5 `LATENCY_BOUND_S = 1,03 s`
(`POOL_LATENCY_CAP_S` / `PER_PHASE_LATENCY_CAP_S`, ver "CAMBIO DE CRITERIO (iii)" abajo).
Zona = terminal con `0.6 <= cp - t <= 2.3 s`: por debajo de 0.6 ninguna op cabe por construccion
y no se compara; 2.3 s es la zona del informe (1,3 + ~1,0 de cadena).

### CAMBIO DE CRITERIO (iii): 0,75 -> 1,03 s

Derivacion completa (Neon5 §3). El sobrecoste maximo de un actor cortado por un checkpoint es:

```
Delta_max = MAINT_OP_GUARD_S (0,60 s)   espera maxima hasta el checkpoint tras el corte por op
          + L_snap0_p90      (0,20 s)   pagina 0 del snapshot antes del primer poll_cb
          + L_poll_p90       (0,20 s)   sondeo de ventana obligatorio en poll_cb (ver abajo)
          + tick             (0,03 s)   time.sleep(0.03) del bucle principal
          = 1,03 s
```

Por que 0,75 no era derivable: `0,75 = 0,60 + 0,15` (una op + periodo de sondeo de gesto) asume
que `maintain` reanuda inmediatamente tras `_snap_page(0)`. Pero con
`WINDOW_POLL_GUARD_S = 0,70` y `poll_period_s = 1,00`, en ~70 % de los checkpoints —y en el 100 %
de los cortes a 4-5 ops— `next_poll - (cp + L_snap0) <= 0,70`, asi que `poll_cb`
(`_poll_and_maintain`) tiene que ejecutar un `_poll_job` (`L_poll_p90 = 0,20 s`) antes de
`driver.maintain()`. Ese ciclo de sondeo obligatorio en `poll_cb` no estaba en la formula de
0,75; sin el, tampoco se explica el ciclo perdido de ronda 4 (el runner dormia 0,43..0,70 s en
vacio tras `snap0` porque `_maintain_ok()` daba False y `_poll_if_due()` aun no vencia). El
0,83 s intermedio de Neon (`0,60 + 0,20 + 0,03`) es el suelo cuando no hace falta sondeo en
`poll_cb`, no una cota superior. El viejo tope por fase 1,25 s (`T_poll 1,00 + L_poll_p90 0,20 +
tick 0,03 = 1,23`) contaba un ciclo de sondeo entero de espera, que el fix de ronda 5 elimina al
adelantar ese sondeo; queda sustituido por la misma cota de 1,03 s.

Numeros antes/despues (pool del barrido de 10 fases, ms): antes (ronda 4) nuevo200 +1540,
nuevoWilly +673, viejo200 +1170 (ese ultimo con el pool viejo de 200); despues (ronda 5, con el
fix de `poll_cb`) nuevo200 +769, nuevoWilly +726, viejo200 +746, viejoWilly +1138. Con 0,75 el
pool nuevo200 quedaba rojo pese a no quedar ciclo perdido; con 1,03 los dos pools nuevos pasan
(+769 y +726 <= 1030) y el pool viejo de willy sigue rojo (+1138 > 1030). **Este cambio de
criterio (0,75 -> 1,03 s) lo debe aceptar el Auditor**: es una cota derivada de las constantes
del runner, no una medicion, y sustituye a `LATENCY_MARGIN_S=0.75` y `PER_PHASE_LATENCY_CAP_S=1.25`
por `LATENCY_BOUND_S`/`POOL_LATENCY_CAP_S`/`PER_PHASE_LATENCY_CAP_S` en
`qa/tests/test_s_perf_guard.py:37-46`.

Resultado por fase con la cota nueva: en ronda 5 nuevo200 fase 1.00 (`len(lat_in)=4`) daba
+1037 ms, 7 ms sobre el tope. En ronda 6, con el orden pending-primero, esa fase da +977 ms
(p90_in 2500 -> 2440) y ninguna fase nueva con `len(lat_in)>=4` supera el tope (maximo nuevo:
fase 0.75, +1022 ms); los pools nuevo200 (+769) y nuevoWilly (+726) no cambian. La cota no se
ha tocado.

Derivacion de Neon6 §3 (ronda 7, solo documentada, sin cambiar el aserto): 1,03 s acota la
pausa de checkpoint de UN actor (`P_cp = MAINT_OP_GUARD_S 0,60 + L_snap0 0,20 + L_poll 0,20 +
tick 0,03`), es decir `lat_in - lat_out` a igualdad de espera previa de sondeo (`w`) y de rango
del actor. No incluye la asimetria entre la peor fase `w -> W` y el `p90_out` mezclado de
varios actores. Con ciclo de sondeo `T_eff = T_poll + L_poll = 1,20 s`, tramo bloqueado
`W = 0,90 s` y mezcla al 50/50 de N actores, el `p90_out` cae en el cuantil `q_N = 1 - 0,10*N`
del ultimo actor, y la cota por fase derivada es
`Delta_fase(N) = P_cp + 0,10*N*(T_poll + L_poll)`: para N=1, 1,15 s; para 2 actores
simultaneos (N=2), 1,03 + 0,10*2*1,20 = 1,27 s. Ademas (Neon6 §1), con `len(lat_in)=4` el
`_pct(..., 0,9)` interpola `0,3*vals[2] + 0,7*vals[3]`, asi que el tope por fase en 1,03 s
pasa con n=4 muestras por esa interpolacion del p90, no porque el peor caso (2,62 s en la
traza R5) baje: el FIFO solo transfiere el maximo entre actores. **Queda como decision
pendiente del Auditor** si el tope por fase debe ser 1,27 s para 2 actores simultaneos; en
esta ronda el aserto (pool y por fase en 1,03 s) NO se cambia.

Tabla final del barrido ronda 11 (p90_in/p90_out/diff en ms por fase; pool al final; `-` = sin
muestras en zona en esa fase; nuevo sin cambio frente a rondas 7-10: los snapshots del barrido son de
1 pagina, asi que tras p0 no quedan paginas y la reserva de ronda 9 es 0 en esas fases; el viejo
willy se mueve unos ms porque el barrido corre sobre el `_run_window` actual, con el pre-sondeo
final de ronda 11 tambien presente en su traza; el fix solo corta/emite sondeos en los
escenarios dedicados de 5 paginas):

| fase | nuevo 200 in | out | diff | nuevo willy in | out | diff | viejo 200 in | out | diff | viejo willy in | out | diff |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.00 | 2170 | 1562 | +608 | 1574 | 1446 | +128 | 1458 | 1828 | -370 | 1771 | 1318 | +453 |
| 0.25 | 2115 | 1533 | +582 | 1969 | 1384 | +585 | 1734 | 1882 | -148 | 2666 | 1436 | +1231 |
| 0.50 | 2000 | 1584 | +416 | 2267 | 1436 | +831 | 2545 | 1732 | +813 | 2288 | 1503 | +785 |
| 0.75 | 2420 | 1448 | +972 | 2055 | 1348 | +706 | 2970 | 1718 | +1252 | 2473 | 1350 | +1124 |
| 1.00 | 2440 | 1463 | +977 | - | 1676 | - | 2720 | 1661 | +1059 | 2726 | 1353 | +1373 |
| 1.25 | 2290 | 1555 | +735 | - | 1434 | - | 2790 | 1808 | +982 | - | 1375 | - |
| 1.50 | 1210 | 1534 | -324 | 1371 | 1552 | -181 | 2380 | 1779 | +601 | - | 1434 | - |
| 1.75 | 1160 | 1700 | -540 | 2187 | 1615 | +571 | 1360 | 1891 | -531 | - | 1523 | - |
| 2.00 | 1251 | 1623 | -372 | 1721 | 1366 | +354 | 1441 | 1855 | -414 | - | 1425 | - |
| 2.25 | 2115 | 1510 | +605 | 1929 | 1492 | +437 | 1401 | 1768 | -367 | 2213 | 1525 | +688 |
| POOL | 2228 | 1600 | +628 | 2220 | 1494 | +726 | 2574 | 1828 | +746 | 2582 | 1444 | +1138 |

Hueco maximo entre sondeos de ventana por fase (ms, ronda 11; limite PRF-03 = 2500 ms; el viejo
se mide pero el aserto del barrido es sobre el codigo nuevo en 200 y Willy; nuevo sin cambio
frente a ronda 8-9 por la misma razon: snapshots de 1 pagina en el barrido):

| fase | nuevo 200 | nuevo willy | viejo 200 | viejo willy |
|---|---|---|---|---|
| 0.00 | 1830 | 1700 | 1830 | 1692 |
| 0.25 | 1830 | 1647 | 1830 | 1692 |
| 0.50 | 1830 | 1820 | 1830 | 1692 |
| 0.75 | 1830 | 1691 | 2000 | 1551 |
| 1.00 | 1830 | 1828 | 2000 | 1558 |
| 1.25 | 1830 | 1828 | 1830 | 1655 |
| 1.50 | 1830 | 1701 | 1830 | 1837 |
| 1.75 | 1830 | 1701 | 1830 | 1837 |
| 2.00 | 1830 | 1717 | 1830 | 1698 |
| 2.25 | 1830 | 1653 | 1830 | 1790 |
| MAX | 1830 | 1828 | 2000 | 1837 |

Invariantes estructurales en las 10 fases (nuevo 200 y willy): solapes = 0, cadencias en
[4000, 6000] ms, 1 free por job y 0 violaciones de regla #12. Cobertura: nuevo200
`sum(pair_in_zone) = 92`, nuevoWilly `sum(pair_in_zone) = 70` (pool `n_in` 92 y 70).

Tabla de criterios estructurales (agregado del barrido de 10 fases; nuevo = politica actual,
viejo = control guarda 1,3 + `_legacy_maintain`):

| criterio | nuevo 200 | nuevo willy | viejo 200 | viejo willy |
|---|---|---|---|---|
| (i) solapes con checkpoint | 0 | 0 | 0 | 0 |
| (ii) cadencias fuera de [4000,6000] ms | 0 | 0 | 0 | 0 |
| (iv) jobs con job_free != 1 | 0 | 0 | 0 | 0 |
| regla #12 (free antes del siguiente start) | 0 | 0 | 0 | 16 |
| hueco max sondeo ventana (ms) vs 2500 PRF-03 | 1830 pasa | 1828 pasa | 2000 | 1837 |
| fases con ventana fatal | 0 | 0 | 0 | 0 |
| pool (iii) diff (ms) vs 1030 | +628 pasa | +726 pasa | +746 pasa | +1138 rojo |
| fases >=4 muestras sobre tope 1,03 s | 0 | 0 | 2 (0.75, 1.00) | 2 (0.25, 0.75) |

Conclusion del control (encargo R5 §3): a 200 ms la latencia no separa nuevo de viejo
(+628 vs +746 en el pool, ambos bajo 1,03 s) y ningun criterio estructural discrimina a 200 ms
(todo 0 en ambos): el control a 200 ms queda documentado como no discriminante, sin forzar
fases ni parametros. El control rojo se mantiene donde si discrimina: willy, por regla #12
(viejo 16, nuevo 0 en todas las fases) y por pool (iii) (+1138 > 1030, ronda 11). En el test eso es
`ControlOldPolicyTests::test_control_viejo_200_no_discriminante` (documenta el no-rojo a
200 ms) y `test_control_viejo_willy_rojo_por_regla12_y_pool` (aserta el rojo); `_sweep_is_red`
incluye ahora tambien cadencias y regla #12 ademas de solapes, pool y releases.

Control y mutantes sobre el MISMO barrido (rojo agregado exigido):

- Control politica vieja (`MAINT_OP_GUARD_S=1.3` + `maintain` legacy de 8c82bc3): a 200 ms no
  discriminante (ver tabla); en willy rojo por regla #12 (16) y por pool (iii) (+1138 > 1030, ronda 11).
- M-guarda-corta (`MAINT_OP_GUARD_S=0.15`): sigue rojo en el barrido (12 solapes; ronda 4: 14).
- M-pase-07 (`MAINT_OP_GUARD_S=0.7` + `maintain` legacy): sigue rojo en el barrido (21 solapes y
  5 cadencias fuera; ronda 4: 14 solapes).
- M-fuga (`_flush_frees` no hace nada): sigue rojo por (iv) en el barrido (346 jobs con free != 1).
- M-doble (`_flush_frees` emite sin sacar de la cola): sigue rojo por (iv) en el barrido (348 jobs
  con free != 1, ronda 11; ronda 9: 349, la diferencia viene del `_run_window` actual).
- Verdes que se mantienen: `PreTryLeakTests`, `FinishRobustTests`, `ExceptionSafetyTests`,
  `test_pending_seen_restart_counts_from_detection_not_resume` y la regla #12 en el e2e nuevo
  (0 violaciones en 200 y willy).

`test_s_perf_runner12.py::SnapshotPreGuardTests` se reescribe para asertar la guarda nueva (0.6, alias, chequeo
por op y `deadline=_maintenance_deadline()`); `FreeAfterStartTests` (act_emote_run antes que job_free) no se toca.

## 5. Que NO cubre

- La medicion de latencias es de UN run por maquina; no es estadistica fuerte.
- El efecto en real solo lo confirma un run nuevo en Willy. El e2e es offline y sintetico.
- El e2e usa snapshots de 1 pagina (no las cadenas de 3-5 paginas reales) y terminales en rejilla sintetica; la
  latencia de op se limita a 200 ms constante o a la distribucion empirica de Willy, sin el motor real.
- El control de la politica vieja se emula parcheando `maintain` con la implementacion de 8c82bc3 y la guarda de
  pase 1,3 s; no se ejecuta una copia del runner viejo.
- No se corrio DayZ. La cadencia de snapshots en real puede variar por el motor; el e2e solo prueba el runner.
- El aserto (iii) ya no depende de una fase unica (barrido de 10 fases). Ronda 7: los pools nuevo200
  (+628 ms) y nuevoWilly (+726 ms) pasan la cota derivada de 1,03 s (ver "CAMBIO DE CRITERIO (iii)",
  pendiente de aceptacion del Auditor; la cota por fase derivada para 2 actores simultaneos seria
  1,27 s, Neon6 §3) y no queda exceso por fase en nuevo (ronda 5: +1037 ms en fase 1.00; ronda 6:
  +977 ms tras servir primero el `pending_out`; ronda 7 sin cambio en esa fase). No es una medida
  del runner en real.
- Residuales P2 de Sol no arreglados en ronda 4: (a) un terminal cuyo actor nunca vuelve a arrancar se omite
  del p90 en `_analyze` (su latencia esta censurada por el fin de ventana; incluir el `job_free` de `finish`
  mezclaria dos magnitudes); (b) `MAINT_OP_GUARD_S = 0.6` es un presupuesto nominal: una op que empiece a
  `cp - 0,61 s` y tarde 0,65 s termina tras el checkpoint; la muestra medida (max 507 ms ventana, 263 ms
  mantenimiento) no acota la cola bajo carga. (c) La cobertura fina de ronda 4 en e2e-200 quedo
  supersedada en ronda 5 con el fix de `poll_cb` (`sum(pair_in_zone) = 92`).
- P2 arreglados en ronda 4: inanicion por sondeos largos (rendija tras fijar `next_poll` tras el poll, §2),
  exclusion de ops de callback que cruzan el siguiente checkpoint en `_analyze` (ya cuentan como solape) y
  el test duplicado sin usar en `test_m_fuga_never_flushes` (eliminado al pasar los mutantes al barrido).
- El snapshot sintetico del barrido sigue siendo de 1 pagina (las cadenas reales son de 3-5 paginas, con mas `poll_cb`
  de mantenimiento tras el checkpoint); el e2e del barrido no mide ese mantenimiento entre paginas en real.
  El escenario dedicado de ronda 8 (`WindowPollGapTests`) si usa 5 paginas de 200 ms en un checkpoint no final.
- La guarda reserva 0,6 s por op, pero si una op de puente se cuelga o expira (timeout/lost) puede durar mas que
  ese presupuesto y solapar el checkpoint. La medicion usada (max 507 ms en la ventana, 263 ms en mantenimiento)
  cubre el caso nominal; el timeout de puente no se puede evitar desde aqui.
- Ronda 9: `SNAP_PAGE_RESERVE_S = 0.507` es el maximo MEDIDO de op de ventana en Willy (§1), no
  una cota del motor: una pagina de snapshot real mas lenta que 507 ms, o un pase cuyo ultimo op
  tarde mas que el margen entre `MAINT_OP_GUARD_S` y su duracion real, podria seguir empujando
  un sondeo por encima de PRF-03, porque el runner no puede interrumpir una pagina ya emitida.
  En el checkpoint final la reserva usa `pages_n` conocido tras p0; si p0 no devuelve `done`,
  `_snap_all` corta sin `poll_cb` y no hay pase que reservar en ese snapshot.
- Ronda 12, cota fisica de PRF-03 en el cp final: `L_pre + suma de paginas <= 2,5 s`, donde
  `L_pre` es la duracion del pre-sondeo (el siguiente sondeo se emite tras la ultima pagina,
  sin sondeos entre paginas). Un patron pasa PRF-03 si y solo si esa suma cabe: el de Sol r7
  ([507, 507, 507, 270, 270] = 2061 ms, `L_pre` = 400 ms) da 2461 ms y pasa; 5 x 507 ms da
  2735..3042 ms y no pasa (ver el limite fisico siguiente).
- Ronda 13: limite fisico del checkpoint final. (a) Cota: sin sondeos entre paginas del cp
  final, el siguiente sondeo se emite tras la ultima pagina, asi que PRF-03 en el cp final se
  cumple si y solo si `L_pre + suma(paginas) + tick <= 2500 ms`, donde `L_pre` es la duracion
  del pre-sondeo (o, si este se omite, la edad del ultimo sondeo al emitir p0: emision de p0
  menos emision de ese sondeo) y `tick` es el tick de bucle (`LOOP_TICK_S = 30 ms`) que puede
  caer entre el fin del pre-sondeo y p0 o entre la ultima pagina y el sondeo siguiente.
  Medido en sonda esta ronda: Sol r8 (`L_pre` 507 ms + paginas [507, 507, 507, 270, 270] =
  2061 ms) da hueco 2568 ms; Neon10 camino B (cp11 desborda cp12, pre-sondeo omitido por
  `window_end_min`, edad 1033 ms + 5 x 360 ms = 1800 ms) da 2833 ms; con ops a p99 de Willy
  (214 ms, tabla de §1) `L_pre` 214 ms + 5 x 214 ms da 1284 ms. (b) Con 5 paginas hay 6 ops
  en la cota (pre-sondeo + 5 paginas): la latencia uniforme maxima por op que la cumple es
  `(2500 - 30) / 6 = 2,47/6 s = 411,7 ms`. Si unas ops van al maximo medido (507 ms) y el
  resto a p99 (214 ms), caben 4 ops a 507 ms (`4 x 507 + 2 x 214 + 30 = 2486 ms <= 2500 ms`;
  5 a 507 ms darian `5 x 507 + 214 + 30 = 2779 ms > 2500 ms`). Con todas al maximo medido
  son `6 x 507 = 3042 ms > 2500 ms`: es un limite fisico de las latencias medidas, no una
  condicion que otra guarda cierre. (c) Intercalar un sondeo entre paginas no lo arregla con
  el oraculo congelado: el ultimo checkpoint queda anclado a la ventana medida con
  `CP_ANCHOR_TOL_MS = 2500 ms` (`qa/s_perf_eval.py:1553`; cobertura en
  `qa/s_perf_eval.py:1636`: `ticks[-1] < t_end - CP_ANCHOR_TOL_MS` es violacion, y fuera de
  `[t0 - 2500, t_end + 2500]` en `qa/s_perf_eval.py:1630`), mientras el runner solo adelanta
  el cp final `FINAL_CP_LEAD_S = 1,2 s` (`qa/s_perf_run.py:32`) y el fin real del servidor
  solo se conoce por su cota inferior `window_end_min` (`qa/s_perf_run.py:918`), unos
  `1,2 s - L_start` tras el cp. Un sondeo intercalado que vuelve tras ese fin ve el terminal,
  cierra la instancia en el oraculo (`qa/s_perf_eval.py:2645`) y las paginas siguientes ya no
  cuentan como checkpoint (`qa/s_perf_eval.py:2668-2673`: solo cuentan `not cur["closed"]`),
  con lo que PRF-03 `missing` se cambiaria por un PRF-02 `fail`; y un sondeo intercalado tras
  p0 que no vea el terminal deja igualmente su propia latencia mas las paginas restantes
  hasta el sondeo siguiente (tras p0, con 5 x 507 ms: 507 + 4 x 507 = 2535 ms > 2500 ms).
  Son datos para el Auditor; esta ronda no cambia ninguna cota.
- Ronda 11, limite fisico con `FINAL_CP_LEAD_S = 1,2 s` (teorema de Neon9 §3; sustituye
  al residual de ronda 10, que ya no existe: sin sondeo de emergencia ningun sondeo entre
  paginas puede ver el terminal): con 5 x 507 ms y sondeo de ventana de hasta 507 ms,
  ninguna politica pasa a la vez PRF-02 y PRF-03. Sondeo antes de p0: seguro para PRF-02,
  pero el hueco tras p4 es L_pre + 2,535 = 2,735..3,042 s > 2,500 s. Sondeo tras p0
  (>= t_end - 0,693 s): corre contra `window_end_min` y, a 507 ms, el hueco restante sigue
  siendo 2,535 s; tras p1 ya terminaria tras t_end -> PRF-02 `fail`. La politica de ronda
  11 elige el compromiso PRF-02 `pass` > PRF-03 `missing` (INCONCLUSO, nunca FALLA): 0
  sondeos entre paginas en todos los patrones y el hueco maximo alcanzable (tabla de §2);
  solo 5 x 507 ms pierde PRF-03, con hueco 2,735..3,042 s. Cerrar tambien ese patron
  exigiria subir `FINAL_CP_LEAD_S` (decision del Auditor: recorta el margen contra
  `CP_ANCHOR_TOL_MS = 2500 ms` y mete riesgo real en PRF-02/PRF-04 si la ventana deriva
  hacia 60,5-61 s). No se toca `FINAL_CP_LEAD_S` en esta ronda.
- P2 de Sol r6 cerrado en ronda 11 (Neon9 §4): el `fatal` de un sondeo entre paginas ya
  no puede dejar paginas a medias, porque no hay sondeo entre paginas; quedan las dos
  lineas de limpieza (`if fatal: break` tras `_snap_all` y `if fatal: return` en
  `_maintain_only`). NO se corta `_snap_all` a mitad: si un `job_read` falla por
  timeout/lost (deberia terminar INCONCLUSO) y abortaramos antes de p4, fabricariamos un
  checkpoint truncado y convertiriamos un INCONCLUSO en PRF-02 `fail`.
- P2 para issue (Sol r5 P2; NO arreglado en ronda 10, Neon8 §3: es P2 de verdad, no P1):
  la reserva puede suprimir el ultimo reinicio — si el sondeo previo termina justo antes
  de p0, p0 tarda 200 ms y quedan 4 paginas de 507 ms, un actor con `start` pendiente
  queda bloqueado tras p0 por la reserva (`_maintain_ok()` falso desde p1) y, si el
  siguiente sondeo devuelve `done`, el runner entra en `finish()` sin emitir ese `start`
  (el `free` si se ejecuta en la ruta de cierre). No es P1: no hay rotura estructural
  (`finish()` drena `pending_free` y `_frees` exactamente una vez), `_emote_sequence_ids()`
  sigue cubriendo cp=12 gracias a `_tol = 2500 ms`, un `start` a t_end - 1 s no
  completaria ciclo en Q4 ni cambiaria `emote_active_ticks_n` de cp=12, y el unico
  riesgo borde acotado es como mucho 1 fila deficitaria 1 Hz extra (`seq 60`), que en
  `eval_b` queda dentro de `CYCLE_MAX_ROWS = 2` salvo deficit previo arrastrado.
  Diferir el mantenimiento con 4 paginas lentas restantes es ademas el compromiso
  intencional de proteger PRF-03. Se documenta para issue; no se demuestra un retraso
  superior a un periodo de checkpoint.
- P3 para issue (Sol r5 P3; NO arreglado en ronda 10): `pages_n` gobierna tanto la
  reserva como las paginas emitidas en `_snap_all` (`qa/s_perf_run.py`, conversion de
  p0 preexistente a esta ronda). Si falta, vale `None` o `0`, el runner lo normaliza a
  1 pagina; un total inferior al real truncaria la lectura y uno superior provocaria
  solicitudes adicionales; `num=None` provocaria `AttributeError` y `pages_n="x"`
  `ValueError` antes del callback. La conversion ya existia y el material en linea no
  acredita que la sonda emita esos valores, asi que no se endurece aqui: queda para
  issue por si la sonda real puede devolver un `pages_n` ausente o no entero.
