# RECIBO fix9 — WoodenCrate vacío y reset #10/A3

Worker: Grok. Worktree `C:/tmp/dsbx-sp-s3-impl24`. Sin commits. Probe bajo `DayZSandbox_dev/qa/probe/` no tocado.

## Qué hice

- `DayZSandbox_dev/qa/fake_ext_actor.py`: el decorado de `act_scene_apply` queda en `tracked_props` con `PropClass` (índice 0 = `WoodenCrate`, resto `Barrel_Green`) y `cargo=[]`. `put_foreign` mete un objeto ajeno al lado o en cargo. `act_reset` borra solo `tracked_props` (homólogo de `m_Props`); no recorre cargo ni `foreign_objects`.
- `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py`: clase `TestS3WoodenCrateResetA3`.

## Tabla test → qué demuestra

| Test | Qué demuestra |
|---|---|
| `test_fake_woodencrate_created_empty_reset_deletes_two_own_props` | Tras `props_n=2` el fake tiene `WoodenCrate` + `Barrel_Green` con cargo vacío. Un `SewingKit` ajeno al lado sigue vivo tras `act_reset`. `deleted_props_n == 2`. |
| `test_fake_foreign_inside_crate_not_counted_in_deleted_props` | Un `StoneKnife` metido en cargo de la caja no entra en `deleted_props_n` y sigue en `foreign_objects` (el fake no borra lo que no está en el registro). |
| `test_c_spawnprops_creates_crate_without_cargo` | En `SpawnProps` (`DSBX_QA_X_Actor.c`) hay `CreateObjectEx(PropClass(i), …)` y no hay `CreateInInventory` / `CreateEntityInCargo` / `GetInventory`. `PropClass(0)` es `"WoodenCrate"`. |
| `test_c_doreset_objectdelete_tracked_props_without_cargo_walk` | `DoReset` hace `g_Game.ObjectDelete(prop)` sobre `m_Props` y publica `deleted_props_n`. No hay `GetInventory`, `GetCargo`, `HasForeignDescendant` ni `retain_on_reset`. |
| `test_s3_10_class_mutant_woodencrate_still_dies` | `_eval_s3_10` con fixture sana → `pass`. Mutar `props[0].class` a `SeaChest` → `fail` / `props_classes`. |
| `S3CheckNegativeTests.test_neg_s3_10_fixture_contradicts_catalog` (existente) | Mutante de catálogo de gestos de S3-10 sigue muriendo (`emote_catalog_mismatch`). |

## Hallazgos sobre el probe (sin tocarlo)

1. **HALLAZGO — `ObjectDelete` de la caja no mira cargo.** `DoReset` (`DSBX_QA_X_Actor.c`, bloque `void DoReset`) recorre `m_Props` y llama `g_Game.ObjectDelete(prop)` sin inspeccionar inventario. Si el motor borra el árbol de cargo al borrar el contenedor, un objeto **ajeno** metido dentro de `WoodenCrate` desaparece del mundo y **no** se cuenta en `deleted_props_n` (ese contador es `delProps` = entradas de `m_Props` con `prop` no nulo). Eso viola #10/A3 («el reset solo toca lo propio») si hay cargo ajeno. El test de comportamiento sobre el **fake** no cascada el cargo; si el motor real cascada, ese mismo aserto **fallaría in-game**. No se midió in-game.
2. **Spawn:** `SpawnProps` no llena cargo. No acredita que el CE vanilla no deje loot dentro de `WoodenCrate` al `CreateObjectEx` (flags `ECE_PLACE_ON_SURFACE | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD`). Hipótesis: nace vacío; prueba que la tumbaría: spawn in-game y `GetInventory().GetCargo()`.
3. El fake replica el contrato de registro (`m_Props`), no el efecto de jerarquía del motor.

## Salida de tests

```
$ python -m pytest qa/tests/test_s3_impl_safety.py -q --tb=short
............................................                             [100%]
44 passed in 0.24s
```

```
$ python -m pytest qa/tests/test_s3_offline.py -k S3CheckNegativeTests -q --tb=short
.............                                                            [100%]
13 passed, 303 deselected in 14.32s
```

```
$ python -m pytest qa/tests/test_s3_impl_safety.py qa/tests/test_s3_offline.py -k "S3CheckNegativeTests or test_s3_impl_safety" -q --tb=line
.........................................................                [100%]
57 passed, 259 deselected in 23.54s
```

(cwd: `DayZSandbox_dev`)

## LO QUE NO PUDE VERIFICAR

- Comportamiento in-game de `ObjectDelete` sobre `WoodenCrate` con cargo ajeno (cascada sí/no). Solo parseo del `.c` y el fake.
- Si `CreateObjectEx("WoodenCrate", …)` deja loot CE dentro.
- Partida 7 / sello del probe en `6ca6300` (no toqué `qa/probe/`).
- Que `S3CheckNegativeTests` cubra el mutante de **clase de prop** (el existente es de catálogo de emotes; el de clase está en `test_s3_impl_safety.py`).

No me declaro PASS del criterio del Auditor.
