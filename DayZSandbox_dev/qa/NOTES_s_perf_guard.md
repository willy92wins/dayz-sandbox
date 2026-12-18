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
`qa/tests/test_s_perf_guard.py:37-46`. Aceptado por el Auditor el 5-dic-2026 (6.4).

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
esta ronda el aserto (pool y por fase en 1,03 s) NO se cambia. Decidido el 5-dic-2026: 1,27 s por fase (6.4).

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

## 6. Issue #41: los seis pendientes (5-dic-2026)

Rama `claude/sperf-41-p2` sobre `main` 6fbf69a. Tests nuevos en `qa/tests/test_s_perf_runner41.py` (14). Los numeros
salen del `_run_window` real con reloj virtual y puentes falsos, y de leer la evidencia de partidas ya jugadas: no se
lanzo DayZ. Los oraculos (`qa/s_perf_eval.py`, `qa/s_perf_eval_b.py`) no se tocan.

| pendiente de la issue | estado | prueba |
|---|---|---|
| P2 ultimo reinicio suprimido | descartado: no se reproduce | `UltimoReinicioTests` y barrido de 72 fases (6.1) |
| P2 presupuesto nominal de la guarda | medido: 0,6 s se queda | 14 partidas reales (6.2) |
| P2 terminal censurado en `_analyze` | arreglado | `TerminalCensuradoTests`: 6 rojos en `main`, verdes aqui (6.3) |
| P2 tope por fase con 2 actores | decidido por el Auditor: 1,27 s por fase y 1,03 s el pool | `TopePorFaseTests`: 2 rojos con el tope en 1,03 s, verdes con 1,27 s; con fotos de 5 paginas depende de la semilla (6.4) |
| P2 el e2e a 200 ms no distingue politicas | arreglado | `ControlCincoPaginasTests` (6.5) |
| P3 sondeo ordinario sin guarda | arreglado; el Auditor acepta su coste | `FinDeVentanaTests`: 1 rojo en `main`, verde aqui (6.6) |

Resueltos antes de esta rama: el P3 de `pages_n` sin validar (01b6473, `qa/tests/test_s_perf_pages_n.py`) y S3-08
(386fa5b, enmienda del criterio de S3).

### 6.1 Ultimo reinicio suprimido al final de la ventana: descartado

El P2 era de la via clasica de la PR #39 (§5, "P2 para issue"): el `start` que la reserva de paginas retenia en la foto
final no se emitia si el sondeo siguiente devolvia `done`. Desde 0395a62 los gestos se piden por tiempo:

- El bucle pide los gestos vencidos en cada vuelta ANTES de mirar el terminal (`qa/s_perf_run.py:1351-1356`): el
  `start` retenido sale al acabar la foto aunque ese sondeo ya haya leido `done`.
- Un gesto que vence hasta `EMOTE_TIMED_EARLY_S` (0,5 s) despues del inicio de una foto se pide antes de su pagina 0
  (`qa/s_perf_run.py:1412-1414`): la reserva solo retiene los que vencen mas tarde.
- La via clasica conserva el orden antiguo, pero solo se entra en ella tras un `act_emote_run` rechazado, y un `act_*`
  rechazado ya es violacion de PRF-02 (`qa/s_perf_eval.py:2598-2608`): ahi no cambia ningun veredicto.

Barrido de 72 fases (asentamiento inicial de 0 a 3,55 s en pasos de 0,05 s: un periodo de gesto, 3,58 s), con los
mismos numeros en `main` y en la rama. "Foto final lenta" es el patron del P2: p0 a 0,2 s y 4 paginas a 0,507 s.

| paginas de foto | paso | claps que acaban en los ultimos 3,5 s | sin reinicio pedido | reinicio pedido tras leer el terminal | rato sin gesto dentro de la ventana (max) |
|---|---|---|---|---|---|
| todas a 0,2 s | inc1 | 70 | 0 | 0 | 750 ms |
| todas a 0,2 s | inc2 | 141 | 0 | 0 | 610 ms |
| foto final lenta | inc1 | 70 | 0 | 27 | 750 ms |
| foto final lenta | inc2 | 141 | 0 | 51 | 610 ms |

0 ventanas fatales y 0 gestos rechazados. Con la foto final lenta el reinicio retenido se pide con la ventana ya
acabada (hasta 2,33 s despues del fin del clap): es el compromiso de proteger PRF-03 que el P2 ya describia. Dentro de
la ventana el rato sin gesto queda bajo el liston de 900 ms de `test_s_perf_gestos`.

`UltimoReinicioTests` lo fija con 8 fases x 2 patrones x inc1/inc2. Pasa en `main` y en la rama: no hay rojo previo
porque no hay bug. Mutantes de `qa/s_perf_run.py` contra ese test:

| mutante | resultado |
|---|---|
| cortar el bucle al leer el terminal antes de pedir los gestos vencidos (el orden del P2) | muere (foto final lenta, inc1 e inc2) |
| sin el arranque previo a la pagina 0 | muere (los 4 casos) |
| sin arranques nuevos desde el checkpoint final | muere (los 4 casos) |
| sin el primer intento, o sin ninguno, entre paginas de `_maintain_only` (`qa/s_perf_run.py:1279-1288`) | viven los dos |

Los dos vivos no son equivalentes: retrasan el reinicio hasta despues de la foto final. Pero el rato sin gesto dentro
de la ventana sigue bajo 900 ms y ningun test lo exige (tampoco `test_s_perf_gestos` ni `test_s_perf_fotos`).

### 6.2 Presupuesto nominal de la guarda: `MAINT_OP_GUARD_S = 0.6` no cambia

Muestra: las 14 partidas completas de `sperf_partida_*` (4 ventanas o mas y con manifiesto): 10 de Willy (29-nov a
4-dic) y las 4 del portatil del 4-dic con 6a5836b, cuyo runner es el de `main` (`git diff 6a5836b 6fbf69a` no toca
`qa/s_perf_run.py` ni `qa/f03_common.py`). Duracion de una op = `result.t_ms - enq.t_ms` en `samples/bridge.jsonl`
(el reloj del puente, el que ve el runner), solo ops emitidas dentro de una ventana. El metodo reproduce la tabla de
§1: la partida de 8c82bc3 del 30-nov da max 263 ms de mantenimiento y 508 ms de cualquier op.

| ops de ventana (ms) | n | p50 | p90 | p99 | p99,9 | max | mas de 570 ms |
|---|---|---|---|---|---|---|---|
| portatil, cualquier op | 4070 | 198 | 201 | 203 | 217 | 224 | 0 |
| portatil, mantenimiento de gestos | 1828 | 199 | 200 | 204 | 218 | 224 | 0 |
| Willy, cualquier op | 10504 | 198 | 201 | 270 | 1017 | 3318 | 29 (0,28 %) |
| Willy, mantenimiento de gestos | 4968 | 199 | 201 | 275 | 1493 | 2768 | 18 (0,36 %) |
| Willy, sondeo de ventana | 3707 | 110 | 200 | 264 | 742 | 2031 | 6 |
| Willy, pagina de foto | 1690 | 200 | 202 | 252 | 679 | 886 | 3 |

570 ms es la guarda menos el tick de 30 ms. Las ops lentas de Willy salen en 5 de sus 10 partidas (16, 5, 5, 2 y 1
ops de mas de 570 ms); en las otras 5 el maximo va de 261 a 508 ms.

Con la regla de la derivacion original (maximo + tick + 12 %) el portatil daria 0,28 s y Willy 3,75 s: con esa cola
el maximo no es un estadistico estable y la regla deja de servir. Lo que dicen las partidas del runner actual (la de
Willy de 6a5836b y las 4 del portatil, las cinco PASA, 260 checkpoints):

- 0 ops de mantenimiento en vuelo al vencer un checkpoint. En vuelo solo hay sondeos de ventana (68-315 ms) y
  `act_emote_run` de 20 ms, que no pasan por esta guarda.
- 0 de 1541 ops guardadas duraron mas que el margen con el que salieron.
- Huecos entre fotos de 4286 a 5743 ms, ninguno fuera de [4000, 6000]; la foto que mas se retrasa, +874 ms.
- La partida de Willy paso con 5 ops de mas de 570 ms (1480, 830, 692, 688 y 591 ms).

Por que no se cambia: 0,6 s cubre todas las ops del portatil y el 99,7 % de las de Willy. Cubrir la cola pediria mas de
3,3 s por op (hay un checkpoint cada 4,9 s) y 1,0 s solo cubriria la mitad de las ops lentas de mantenimiento (9 de 18
pasan de 1 s), a cambio de alargar la zona sin mantenimiento que mide el criterio (iii), cuyo primer sumando es esta
constante. Los dos FALLA de 01b6473, las partidas con mas ops lentas, no salen del presupuesto: son el checkpoint
final fuera de la ventana, que arreglo 6a5836b. Los demas FALLA de la muestra son de heads anteriores y de otras reglas.

No verificado: en Willy solo hay 1 partida con el runner actual. Ninguna partida real muestra una op guardada
solapando un checkpoint, asi que ese efecto no esta observado. Que la cola de Willy sea carga ajena de la caja
compartida es hipotesis: la tumbaria verla tambien con la caja libre.

### 6.3 Terminal censurado en `_analyze`: arreglado

Un terminal de gesto dentro de la ventana cuyo actor no vuelve a arrancar tiene la latencia de reinicio censurada: solo
se sabe que es mayor que `fin - terminal`. `_analyze` lo omitia. Ahora lo lista en `censored` (trabajo, actor,
terminal, cota y zona: `in`, `out` o `unrecoverable`) y cada p90 toma el peor de dos estimadores, con y sin las cotas
de su zona: `p90_in` el mayor y `p90_out` el menor (`_p90_with_bounds`). `_collect_sweep` hace lo mismo con el pool.
`lat_in`, `lat_out` y `d_in` siguen llevando solo muestras completas: los asertos de cobertura no cambian.

No es una cota superior del p90 real: solo garantiza que contar una cota nunca mejora el criterio (iii).

- Rojo antes, verde despues: los 6 tests de `TerminalCensuradoTests` dan `KeyError: 'censored'` con el
  `test_s_perf_guard.py` de `main` y pasan con el de la rama.
- Mutacion: 15 mutantes del estimador (mayor y menor cambiados, cotas fuera del p90, zonas cruzadas, pool sin cotas,
  censura de terminales posteriores al fin, arranque posterior de otro actor...), los 15 muertos.
- Efecto en el barrido de 10 fases del test: nuevo200 sin censurados (pool +628 ms) y nuevoWilly con 2, fuera de zona
  y con cota 500 ms (pool +726 ms); los dos pools quedan como en la ronda 7.

### 6.4 Tope por fase con 2 actores: 1,27 s por decision del Auditor

Hasta 4b81476 el test aplicaba 1,03 s al pool y a cada fase con `len(lat_in) >= 4`
(`qa/tests/test_s_perf_guard.py:44-46`, `:1944-1951`, `:1958-1964`). La derivacion de Neon6 §3 da 1,15 s por fase con
1 actor y 1,27 s con 2 ("CAMBIO DE CRITERIO (iii)"). `p90_in - p90_out` por fase con la politica nueva, via clasica,
con el estimador de 6.3:

| barrido | paginas | latencia | pool | fases con n_in >= 4 | mas de 750 ms | mas de 1030 | mas de 1150 | mas de 1270 | peor fase |
|---|---|---|---|---|---|---|---|---|---|
| 10 fases (el del test) | 1 | 200 ms | +628 | 9 | 2 | 0 | 0 | 0 | +977 |
| 10 fases | 1 | Willy | +726 | 7 | 1 | 0 | 0 | 0 | +831 |
| 10 fases | 5 | 200 ms | +620 | 9 | 1 | 0 | 0 | 0 | +808 |
| 10 fases | 5 | Willy | +742 | 5 | 3 | 0 | 0 | 0 | +1015 |
| 50 fases | 1 | 200 ms | +631 | 40 | 6 | 2 | 2 | 0 | +1172 |
| 50 fases | 1 | Willy | +681 | 34 | 10 | 0 | 0 | 0 | +984 |
| 50 fases | 5 | 200 ms | +692 | 40 | 4 | 0 | 0 | 0 | +873 |
| 50 fases | 5 | Willy | +821 | 28 | 19 | 4 | 1 | 0 | +1180 |

La politica vieja (8c82bc3), para comparar: en 10 fases tiene 1 o 2 fases por encima de 1030 ms en las cuatro
combinaciones (peor +1255 ms) y ninguna por encima de 1270; en 50 fases, 2 por encima de 1270 con latencias de Willy
(hasta +1786 ms). Su pool da +746 y +790 ms a 200 ms con 1 pagina, y entre +1023 y +1212 ms en el resto.

Lo que sale de la tabla:

- El pool pasa con 1,03 s en las ocho filas. Con los 0,75 s de antes fallaria una (+821 ms).
- El tope por fase de 1,03 s pasa en la rejilla de 10 fases del test en las cuatro filas (la peor, +1015 ms), pero no
  aguanta una rejilla mas fina: 2 de 40 fases a +1172 ms (1 pagina, 200 ms) y 4 de 28, hasta +1180 ms (5 paginas,
  Willy).
- Con 1,27 s no hay ninguna fase por encima en ninguna fila. Tampoco separa por si solo la politica vieja en 10
  fases: a esa la tumban los solapes con fotos de 5 paginas (6.5), la regla #12 y el pool con latencias de Willy.
- Las cuatro filas con latencias de Willy son de una sola semilla, la del e2e. Con otras, las de 5 paginas superan
  1,27 s: esta medido mas abajo ("Limite medido despues de la decision").

La pregunta al Auditor era doble: (a) si aceptaba 1,03 s como cota del criterio (iii) en lugar de 0,75 s; (b) si el
tope por fase, con 2 actores a la vez, se quedaba en 1,03 s o pasaba a 1,27 s.

Decision del Auditor (5-dic-2026): (a) acepta 1,03 s; (b) el tope por fase pasa a 1,27 s.

- (a) es lo que ya aplicaba el test: `POOL_LATENCY_CAP_S` no cambia.
- (b) cambia `PER_PHASE_LATENCY_CAP_S` a `LATENCY_BOUND_S + 0,10*2*(1,00 + 0,20)`
  (`qa/tests/test_s_perf_guard.py:46`): la derivacion de Neon6 §3 con N = 2, los actores con gesto de inc2, que es el
  paso que corre el barrido.

`TopePorFaseTests` (`qa/tests/test_s_perf_runner41.py`) lo fija sobre la rejilla de 50 fases:

- Las dos constantes valen lo derivado, 1,03 y 1,27 s.
- La politica nueva pasa el aserto completo del e2e (`_assert_sweep`) con fotos de 1 pagina a 200 ms, el barrido sin
  sorteo de latencias que superaba 1,03 s (peor fase, +1172 ms; pool, +631 ms). Y las dos cotas muerden: 1 ms por
  debajo de la peor fase, o del pool, ese mismo barrido ya no pasa.
- Control: la politica vieja, con latencias de Willy y 1 pagina, deja 2 fases por encima de 1,27 s (+1786 y
  +1717 ms).

Rojo antes, verde despues: con el tope en 1,03 s fallan el test de las constantes y el barrido ("diff por fase
1172 ms > 1030 ms"); con 1,27 s pasan. De los otros tres barridos de 50 fases de la tabla, dos ya pasaban el aserto
completo con 1,03 s (1 pagina con Willy y 5 paginas a 200 ms) y no se anaden. El tercero, 5 paginas con latencias de
Willy (+1180 ms), estuvo en el test hasta 9f28a8f y salio por depender de la semilla (abajo).

Mutacion: 11 mutantes de las dos constantes y de los dos asertos de `_assert_sweep` (tope por fase en 1,03, 1,15,
1,25, 1,39 y 5 s; pool en 0,75 y 1,27 s; sin el aserto por fase, con el por fase solo desde 40 muestras, y cada
aserto comparado con la cota del otro), los 11 muertos, tambien con el barrido de 1 pagina solo. El ultimo vivia
hasta anadir la comprobacion de que el pool muerde: con las dos cotas iguales no se distinguia.

Limite medido despues de la decision: la semilla. Las filas "Willy" de la tabla de arriba sortean las latencias con
una sola semilla, la del e2e (20261130, la misma en cada fase). Repetidas con esa semilla y con las semillas 1 a 20,
21 por fila, con la politica nueva y la via clasica:

| paginas | fases | pasan `_assert_sweep` | lo pasaban en `main` | semillas con fase > 1270 | fases > 1270 | semillas con pool > 1030 | peor fase | peor pool |
|---|---|---|---|---|---|---|---|---|
| 1 | 10, las del e2e | 20 de 21 | 11 | 0 | 0 de 145 | 0 | +1194 | +882 |
| 1 | 50 | 20 de 21 | 6 | 1 | 1 de 745 | 0 | +1422 | +802 |
| 5 | 10 | 13 de 21 | 10 | 5 | 6 de 143 | 1 | +1961 | +1062 |
| 5 | 50 | 12 de 21 | 4 | 9 | 14 de 705 | 1 | +1961 | +1069 |

"Lo pasaban en `main`" es con el estimador de antes de 6.3 y 1,03 s por fase.

- Con fotos de 1 pagina, el caso para el que se derivo la cota y el que corre el e2e, la decision aguanta: ninguna
  fase por encima de 1,27 s en la rejilla del e2e y 1 de 745 en la de 50 fases (semilla 16, +1422 ms, con 4
  muestras). La semilla que no pasa en 10 fases, la 16, cae por la cobertura del barrido ("sin muestras en d"), no
  por la cota.
- El tope de 1,03 s por fase de `main` solo lo pasaban 11 de las 21 semillas en la configuracion del e2e: el e2e de
  `main` pasaba por su semilla.
- Con fotos de 5 paginas, las de inc2 en las partidas reales, 1,27 s no aguanta. En 50 fases, 9 de 21 semillas tienen
  alguna fase por encima (14 fases de 705, hasta +1961 ms) y en 1 el pool pasa de 1,03 s (+1069 ms). Con la semilla
  del e2e pasa con poco margen: en 250 fases la peor da +1255 ms. A 200 ms constantes no hay exceso: +910 ms en 250
  fases.
- No lo trae la rama. Con la condicion del sondeo de `main` (la de antes de 6.6) salen las mismas 84 filas. Con el
  estimador de `main` tambien hay excesos con 5 paginas y 50 fases: 6 de 21 semillas, 8 fases de 705, peor +1512 ms.
  El estimador de 6.3, que cuenta los terminales censurados, las sube a 9 y lleva la peor a +1961 ms.
- No sale de ops lentas. El fichero de latencias de Willy tiene 1064 valores: p50 de 196 ms, p99 de 215 ms y 2 por
  encima de 250 ms (max 508). Recortando esos dos a 250 ms siguen 7 de 21 semillas (5 paginas, 50 fases; peor
  +1877 ms).
- El control no depende de la semilla en lo medido: con las 21, la politica vieja deja entre 1 y 9 fases por encima
  de 1,27 s (84 de 497; la nueva, 1 de 745). El margen mas corto es de 6 ms (semilla 4, peor fase +1276 ms).
- Todo es la via clasica, la que mide el e2e del criterio (iii). La cadena de gestos por tiempo no se midio.

Causa sin diagnosticar. La derivacion de Neon6 §3 cuenta una sola pagina de foto antes de volver a mantener los
gestos. Que el exceso salga de las 4 paginas de mas es una hipotesis: la tumbaria una traza en la que el retraso no
sean las paginas.

Decision del Auditor (5-dic-2026, con esta tabla delante): el barrido de 5 paginas con latencias de Willy sale de
`TopePorFaseTests` y se queda el de 1 pagina a 200 ms, que no sortea nada. Las cotas no cambian.

Queda sin test y sin cota derivada el tope por fase con fotos de varias paginas y latencias sorteadas: hay que
derivar su cota y ver por que se retrasa el reinicio. Sigue en la issue #52. Los barridos de este limite salen de
scripts sueltos, fuera del repo; el de las 21 semillas va entero en la issue #52 y en el cuerpo de la PR #51.

Cerrado en 7 (issue #52): el retraso era sobre todo un defecto del runner, ya arreglado, y el criterio (iii) del
barrido con latencias sorteadas se juzga con las muestras de 21 semillas juntas, con las mismas cotas.

### 6.5 El e2e a 200 ms no distingue la politica nueva de la vieja: arreglado

Con fotos de 1 pagina y 200 ms constantes la politica vieja (8c82bc3) no cae por ningun criterio. Con 5 paginas, como
las de inc2 en las partidas reales, si:

| barrido de 10 fases a 200 ms | solapes de checkpoint | pool (iii) | rojo |
|---|---|---|---|
| 1 pagina, politica nueva | 0 | +628 ms | no |
| 1 pagina, politica vieja | 0 | +746 ms | no |
| 5 paginas, politica nueva | 0 | +620 ms | no |
| 5 paginas, politica vieja | 11, en 6 de las 10 fases | +1023 ms | si |

`ControlCincoPaginasTests` corre ese barrido con el puente de 5 paginas: la politica nueva pasa los asertos del e2e
(`_assert_sweep`) y la vieja solapa checkpoints en 3 fases o mas. Con 1 pagina, ese mismo aserto de solapes falla
(segunda fila): es el rojo que faltaba. Con 50 fases, la vieja da 49 solapes en 25 fases y la nueva ninguno.

### 6.6 El sondeo ordinario frente a `window_end_min`: arreglado

El oraculo cierra la instancia en la primera lectura que da la ventana por acabada (`qa/s_perf_eval.py:2640-2645`) y
una pagina de foto posterior ya no cuenta como checkpoint (`qa/s_perf_eval.py:2668-2673`). Con la ultima foto
pendiente, eso es un checkpoint perdido o incompleto: FALLA (`qa/s_perf_eval.py:3595-3602`, `:3630-3632`).

- Desde 6a5836b `_poll_if_due` ya no sondea entre `window_end_min` y `window_end_min + FINAL_CP_LATE_S` con uno de los
  dos ultimos checkpoints pendiente, pero ningun test lo exigia: sin esa guarda pasan los 8 modulos de S-perf de
  `main` (guard, runner11, runner12, fix5, fix5b, pages_n, fotos y gestos; `test_s_perf_offline` no se corrio contra
  ese mutante). `test_poll_due_after_the_window_end_waits_for_the_last_photo` la fija.
- Quedaba el sondeo emitido justo ANTES del fin: sale con la ventana abierta y el servidor lo contesta con la ventana
  acabada. Repro (`test_slow_poll_issued_just_before_the_window_end_cannot_close_it`): la penultima foto se retrasa
  1,83 s y toca un sondeo 170 ms antes del fin; a 507 ms, el maximo de §1, se contesta 337 ms despues, lee `done` y las
  5 paginas de la ultima foto salen tras el cierre. Rojo en `main`, verde en la rama.
- Arreglo (`qa/s_perf_run.py:1172-1180`): la franja sin sondeo empieza `MAINT_OP_GUARD_S` antes de `window_end_min`,
  la misma reserva que ya usaba el pre-sondeo del checkpoint final (`qa/s_perf_run.py:1397-1398`).
- Mutantes: sin reserva, con reserva de 0,1 s y sin guarda. Mueren los tres.
- Alcance: de 634 partidas simuladas (400 semillas de `test_s_perf_fotos`, el e2e a 200 ms y con latencias de Willy
  en 50 fases con 1 y 5 paginas, 32 de gestos y los 2 finales de ventana), 632 dan la misma traza de ops en `main` y en
  la rama. Cambian el repro y la semilla 322 de fotos (hueco de sondeo de 1756 a 2231 ms, dentro de PRF-03).
- Coste, solo cuando la ultima foto ya va tarde: en 366 partidas con latencias de Willy y la penultima foto retrasada
  de 0 a 3 s, `main` pierde la ultima foto en 5 y la rama en ninguna; a cambio, las partidas con un hueco de sondeo de
  mas de 2,5 s (PRF-03 `missing`, INCONCLUSO) pasan de 154 a 169. Es el orden que ya fijo la ronda 11: PRF-02 `pass`
  antes que PRF-03 `missing`.

Decision del Auditor (5-dic-2026): el arreglo se queda, con ese coste a la vista.

No cubierto: un sondeo emitido antes de la franja y mas lento que 0,6 s. En Willy 6 de 3707 sondeos de ventana pasan
de 570 ms (max 2031 ms); para perder la foto hace falta ademas que la ultima vaya tarde.

### 6.7 Visto de paso, sin tocar

- Con paginas de foto sostenidas de 0,4-0,5 s y 2 actores con gestos (el fixture de `test_s_perf_gestos`, inc2) la
  cadencia de fotos no aguanta: una foto dura hasta 7,7 s por las ops que se intercalan entre sus paginas, solo 9 de
  las 13 acaban dentro de la ventana y la ultima empieza 14 s despues del fin. Igual en `main`. En las partidas reales
  una pagina tarda 200 ms (p99 de 252 ms en Willy): no es un caso observado.
- En ese mismo fixture hay huecos de gesto de mas de 900 ms fuera de la unica fase que prueba `test_s_perf_gestos`
  (hasta 1,3 s en el barrido de 72 fases de 6.1).
- `test_s_perf_fotos` corre las semillas 0..59. Con 400, la 93 da un hueco entre fotos de 6045 ms, igual en `main`.

## 7. Issue #52: el reinicio que se quedaba para otro pase y el criterio (iii) con varias semillas

6.4 dejo abierto por que, con fotos de 5 paginas y latencias de Willy, alguna fase supera 1,27 s segun la semilla. La
hipotesis de 6.4 (las 4 paginas de mas) no se sostiene: en las trazas, el retraso no son las paginas.

### 7.1 Diagnostico

Trazas de las tres fases peores de 6.4 en `main` (77dd74d): fotos de 5 paginas, rejilla de 50 fases, tiempos en ms
desde el terminal (los dos actores acaban a la vez).

- A, defecto del runner (semilla 4, fase 2,45; +1423 ms). El pase de +571 lee y registra el terminal de a1 hasta
  +750 y el de a3 hasta +868. El gesto siguiente no puede pedirse hasta `EMOTE_RESTART_DELAY_S` (200 ms) despues de
  ver el terminal, +771 y +950, y el pase solo arrancaba si ese instante ya habia llegado
  (`qa/s_perf_run.py:1002` en 77dd74d). Los dos arranques se quedan para otro pase, que llega con la foto: salen a
  +2456 y +2655. De esas latencias, 1508 ms son sin ninguna op y 82 ms de pagina de foto.
- B, lo que ya cuenta la derivacion (semilla 19, fase 0,75; +1512 ms). El pase de +915 solo tiene presupuesto para
  una op antes del checkpoint (`MAINT_OP_GUARD_S`) y los arranques salen en el pase de la foto, a +2259 y +2865:
  1256 ms sin op y 197 ms de paginas (solo la 0).
- C, el ultimo checkpoint (semilla 20, fase 1,75; +1961 ms). El pase de +744 deja a1 y a3 a 51 y 75 ms de poder
  arrancar (A). El ultimo checkpoint cae en +2050, la foto final de 5 paginas no deja mantener gestos (su pase tiene
  el limite en +36 ms) y la ventana acaba antes: los dos terminales quedan censurados con cota de 3250 ms, que entra
  en `p90_in` por el lado malo (6.3).

Con el arreglo, esas tres fases dan +917 ms (A), ninguna muestra completa en zona (B: no se juzga) y +867 ms (C).

A pasaba en todos los cierres rapidos con presupuesto. `ArranqueAplazadoBarridoTests` lo cuenta en `main` con 21
semillas: con 1 pagina, 953 de 953 arranques que cabian en el pase de su cierre salieron despues, 654 mas de 0,5 s
tarde (7 de ellos sin arranque hasta el fin de la ventana) y el peor 1833 ms; con 5 paginas, 928 de 928, 537 (8) y
1966 ms.

### 7.2 Arreglo del runner (35e087b)

En `_ActorDriver.maintain` (`qa/s_perf_run.py:1004-1020`): tras un cierre limpio, si al acabar de registrarlo
falta como mucho `EMOTE_RESTART_DELAY_S` para poder pedir el gesto siguiente, el pase espera ese resto y lo pide en
el mismo pase, si la espera y la op caben en su presupuesto (`_fits`, `:716`, con el limite adelantado lo que dura
la espera). Si no caben, sigue con el actor siguiente, como antes. Un arranque mas lejano (reinicio sucio,
`EMOTE_UNCLEAN_WAIT_S`) no se espera ni corta el pase. El precedente de una espera dentro del pase es
`_timed_start` (`:752`).

Lo implemento DeepSeek (GX10) contra `ArranqueTrasCierreRapidoTests` y `ArranqueAplazadoBarridoTests`
(`qa/tests/test_s_perf_runner52.py:77` y `:326`), escritos antes: 7 fallos en 77dd74d, verde en 35e087b.
Mutacion del arreglo: 10 mutantes, 10 muertos (9 por `test_s_perf_runner52`, 1 por `test_s_perf_guard`).
`test_s_perf_offline` en 35e087b, en un worktree limpio aparte: 370 de 370.

### 7.3 El criterio (iii) con el arreglo

Remedicion con 101 semillas (la del e2e y de la 1 a la 100), via clasica y el estimador de 6.3. Juzgado semilla a
semilla, como hacia el e2e:

| fotos | fases | semillas con alguna fase > 1270 (main / arreglo) | peor fase (main / arreglo) | semillas con pool > 1030 (main / arreglo) |
|---|---|---|---|---|
| 1 | 10 | 0 / 3 | +1237 / +1401 | 0 / 0 |
| 1 | 50 | 5 / 9 | +1422 / +1454 | 0 / 0 |
| 5 | 10 | 13 / 20 | +1961 / +1647 | 7 / 6 |
| 5 | 50 | 31 / 49 | +1961 / +1904 | 3 / 1 |

Semilla a semilla, el tope por fase falla mas con el arreglo, no menos, aunque los reinicios van antes en zona y
fuera de ella. Con las 101 semillas juntas, `p90_in` baja de 2135 a 2058 ms con 1 pagina y de 2204 a 2124 con 5;
`p90_out`, de 1456 a 1339 y de 1352 a 1264. Baja mas `p90_out` y el criterio mide la diferencia. Ademas una fase de
una semilla tiene pocas muestras completas en zona (mediana 12, maximo 26), y su p90 es casi su peor muestra.

Con las 21 semillas del e2e juntas (la del e2e y de la 1 a la 20; la peor fase, con su fase):

| fotos | politica | pool | peor fase | fases juzgadas |
|---|---|---|---|---|
| 1 | nueva, `main` | +657 | +763 | 10 |
| 1 | nueva, arreglo | +726 | +854 (2,00) | 10 |
| 5 | nueva, `main` | +853 | +978 | 10 |
| 5 | nueva, arreglo | +848 | +1000 (2,25) | 10 |
| 1 | vieja (8c82bc3) | +1153 | +1434 (0,50) | 10 |
| 5 | vieja (8c82bc3) | +1157 | +1303 (0,75) | 10 |

- Con el arreglo y otros grupos de 21 semillas (21-41, 42-62 y 63-83): pool de +695 a +743 ms con 1 pagina y de +845
  a +869 con 5; peor fase de +806 a +865 y de +937 a +1105 (fase 1,00, con 24 muestras). En 2 de los 4 grupos una
  fase se queda con menos de 4 muestras y no se juzga.
- En la rejilla de 50 fases: peor fase de +885 a +936 ms con 1 pagina y de +986 a +1208 con 5 (fase 0,90 del grupo
  63-83, con 72 muestras). Es el margen mas corto medido: 62 ms.
- Con 2, 3 y 8 paginas (21 semillas, 10 fases): pool +699, +708 y +751 ms; peor fase +804, +844 y +836.
- Con las semillas juntas las dos cotas aguantan en todo lo medido, con 1, 2, 3, 5 y 8 paginas: no hace falta una
  cota por fase propia para fotos de N paginas. La politica vieja sigue por encima del pool en todos los casos
  (+1153 a +1190 ms).

### 7.4 Decision del Auditor y tests

Pregunta al Auditor (5-dic-2026, con 7.3 delante): como se juzga el criterio (iii) del barrido con latencias
sorteadas. Respuesta: «Juntas, y también el e2e». Las muestras de las 21 semillas se juntan, tambien en el e2e de
Willy, y las cotas no cambian: 1,03 s el pool y 1,27 s cada fase.

- `_criterion_iii` (`qa/tests/test_s_perf_guard.py:1929`) da los numeros del criterio con las muestras de varias
  fases juntas, por fase de la rejilla y en el pool, con el estimador de `_analyze`. `_assert_sweep` (`:1967`) lo usa
  con las fases de un barrido y aserta lo mismo que antes: el criterio, en `_assert_iii` (`:1993`); lo demas, en
  `_assert_phase_invariants` (`:1973`).
- `test_e2e_willy_empirical` (`:2022`) corre las 21 semillas de `WILLY_SEEDS` (`:34`): los invariantes, en cada fase
  de cada semilla; el criterio, con las muestras de las 21 juntas.
- `CriterioVariasSemillasTests` (`qa/tests/test_s_perf_runner52.py:406`) hace lo mismo con fotos de 1 y de 5
  paginas. Las dos cotas muerden: 1 ms por debajo de la peor fase juzgada, o del pool, el aserto falla con su
  mensaje. Control: con las mismas semillas, la politica vieja supera la cota del pool (+1153 y +1157 ms).
- Mutacion, con la guarda por op del runner cambiada como en `MutantTests` y el aserto `_assert_iii` sobre las 21
  semillas: con 0,8 s pasa con 1 pagina (pool +983, peor fase +1146) y cae con 5 por el pool (+1100); con 1,0 y
  1,3 s cae con 1 y con 5 paginas por el tope por fase (de +1289 a +1453 ms). El e2e de `test_s_perf_guard`, solo
  con 1 pagina, no mata el de 0,8 s; `CriterioVariasSemillasTests` mata los tres.
- Se juzgan, como antes, las fases con 4 muestras completas en zona o mas. Exigir las 10 dependeria de las
  semillas: con las del test se juzgan todas (la que menos tiene, 14), pero no en 2 de los 4 grupos medidos.
- El control de una semilla con la politica vieja (`ControlOldPolicyTests`) y `TopePorFaseTests` no cambian.

### 7.5 Sin verificar

- La cadena de gestos por tiempo: todo lo medido es la via clasica, la del e2e del criterio (iii).
- El juego real: nada de esto corrio contra DayZ.
- Semilla a semilla, el tope por fase sigue fallando con fotos de 5 paginas (20 de 101 semillas en la rejilla de 10
  fases): por la decision de 7.4 ya no se juzga asi.
- B y la censura de C se describen con una traza cada uno: no se midio cuanto pesa cada uno en el total.
- Las mediciones de 7.1 y 7.3 salen de scripts sueltos, fuera del repo; van en la issue #52.
