# RECIBO fix13 — Grok (offline)

No me declaro PASS. El sello de la sonda sigue en `"unstamped"`; RP recalcula y empaqueta.

## Causa raiz

El oráculo S3-09 (`s3_eval.py:3293-3302`) exige `can_play_emote_b == 1.0` en todas las filas del job desde `cleanup_pos` (incluido). Si no: `_miss("S3-09", f"{kind}:hands_still_blocked")` (INCONCLUSO, no FALLA).

fix12 (`TickCancelling`) ponía `m_CleanupTick` al vencer `1000+post_watch` aunque `CleanupConditions` fuera false, y `CleanupConditions` ignoraba `IsProcessing` tras `m_InvDeadlineMs`. En el fake, `never_starts.cancel()` llamaba `clear_hands(..., processing=True)` y **en el mismo tick** ponía `cleanup_tick = now`. `can_play()` leía `inv_busy` → 0. La fila de cleanup mentía (tick de limpieza con manos/inv ocupados). El mutante `no_clear_on_stop_after_start` caía en el mismo `_miss` (can_play 0) antes que `_fail` (`emote_still_playing` / `pending_request_not_cleared`).

## Cambios

1. `CleanupConditions` (`DSBX_QA_X_Actor.c:3307-3315`): manos vacías (`ClearHands` si no) y `InventoryBusy` sin atajo por deadline. `cleanup_tick` solo cuando esas condiciones (y el resto) se cumplen.
2. Tope de `TickCancelling` (`:3647-3658`): no escribe `m_CleanupTick` si hay ítem en manos o inventario ocupado; la fila se emite igual (verdad).
3. Fake: `cleanup_tick` solo con `_cleanup_ready()` (manos vacías e inv libre); `hands_empty_b` / `can_play()` leen el slot real; `cancel()` hace DropHeavy (`clear_hands` si hay ítem) también en `interrupt_between_samples`.
4. Tests de espera de `never_starts`: avanzan `INV_BUSY_MS` + ticks de clear. No toqué `s3_eval.py`, umbrales ni fixtures.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
......................................................                   [100%]
54 passed in 0.33s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
.............                                                            [100%]
13 passed, 259 deselected in 11.51s
```

Gate equivalente a `diag_fix12.py` apuntando a este árbol (`E:\dsbx-tmp\temp-grok-s3fix13\run_diag.py` → `m1_gate spike S3 --both --build offline`, evidence `C:\tmp\dsbx-m1-noche\s3_partida\diag_fix13_evidence`). El script del encargo inserta `E:\dsbx-tmp\s3impl-fix12` y no vería este fix.

```
RC 0
...\diag_fix13_evidence\verdict.json None [] []
...\diag_fix13_evidence\run\verdict.json None [] []
...\mut-no_clear_on_stop_after_start\verdict.json ... ('S3-09', 'fail', 'cancel_after_start:pending_request_not_cleared') ...
```

Run honesto: checks S3-00..S3-12 `pass`, `error` null, `exit_code` 0 (`run/verdict.json`). Mutante `no_clear_on_stop_after_start`: FALLA S3-09, no INCONCLUSO.

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `B4DE198F869D9589E3D54FFF9C0F57A616719032C5A78A1B96245F5422567F15` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `03375AF3F87E09666354B111A2B9016EDDFDFFBFCA9A7532B2BACB0F313265FA` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `4417CE713CA2A91B8B2DE888EB09C7A085B0E0B01360BCC872C71D34802A3B65` |

## LO QUE NO PUDE VERIFICAR

Comportamiento in-game (`IsProcessing` real tras `ObjectDelete`, que `CanPlayEmote` pase a 1 en ≤1000 ms de drain). Compilación Enforce. Partida 10 en el portátil con 18302a3. No ejecuté `diag_fix12.py` tal cual (apunta al checkout fix12). No commits.
