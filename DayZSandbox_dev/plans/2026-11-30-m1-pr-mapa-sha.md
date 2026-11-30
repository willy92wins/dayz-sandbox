# M1: mapa de SHA viejo -> nuevo (reescritura de autoria unica)

Reescritura unica, al cierre de M1: autor y committer de todos los commits pasan a una sola identidad (la direccion noreply de GitHub de la cuenta del repo). Mensajes, fechas, orden y estructura (incluidas las fusiones internas) intactos; **el arbol de cada commit es identico al original** (272 commits, 0 arboles distintos). Por eso los sellos del Auditor ligados a SHA+arbol se transfieren al SHA nuevo.

## Puntas (cabezas de cada linea de trabajo)

| Linea | SHA viejo | SHA nuevo | Arbol (identico) |
|---|---|---|---|
| S3 (fix20) | `eb196b4` | `380043e` | `b57e086380d70ddd37ac9c3cfb750a20becf5c6a` |
| S-mapa (R4fix) | `7c1b98c` | `a3c184d` | `9016003d996cb8b7463ca16bb349b405ff2182ec` |
| S-cam (SCAM-S0 fusion) | `9f192c3` | `5fda129` | `0280ca5cdb1370f00f40b4290012f773efed6964` |
| S-perf (B) | `4025b5f` | `a37f868` | `02b41e33669541ae2360855e3efb46fcf3979462` |
| S-toma | `09a87ed` | `61ef7b3` | `cecc74836e6f2674e7d1d6a405312c3b5bb1486a` |
| S-tiempo | `302038a` | `42736e6` | `7627d8b5043753b4795d8b99c9bc77c386b6413f` |

## Todos los commits (272)

| SHA viejo | SHA nuevo | Arbol | Asunto |
|---|---|---|---|
| `eeb29286fa` | `ef6245334d` | `f405fb1a9016` | S-tiempo: oraculo (eval, mutantes, tests, fixture) de Argon desde el brief (E9) |
| `149c84a925` | `084ff68eb5` | `addfae447207` | S-tiempo oraculo: arreglo del integrador, adaptador _pack() a la firma real de wire.pack_p |
| `34a2e70e58` | `8a7f6e0bda` | `bb56329d39e1` | S-tiempo oraculo: arreglos de Nemotron y retoques del integrador |
| `e60b9448c1` | `31fbf77fe7` | `866e289d9162` | S-tiempo oraculo: Nemotron arregla los BLOQ 1-6 de Sol r1 |
| `ba7ac69de4` | `521e05aee6` | `3ce3c5945662` | S-tiempo oraculo: arnes de registro independiente para los e2e (en curso) |
| `75eea27098` | `daded5801c` | `3fe4db74a51e` | S-tiempo oraculo: e2e con registro independiente y BLOQ 3 de verdad (Sonnet) |
| `4ed76113e0` | `942a90120d` | `e46b4e7be607` | S-tiempo oraculo: identidad sintetica con los parametros D12 del nucleo final |
| `eeef0f1263` | `d685d81f22` | `4caf5ee3b167` | Merge de main (90c6d6b) en el oraculo de S-tiempo: base con el testigo comun (#17) |
| `fe34542245` | `51dc0d327a` | `efc4a8228e97` | S-tiempo oraculo: los e2e adoptan el testigo comun (Claude, familia del oraculo) |
| `7a5a5be3f4` | `06ef0dac8d` | `26d9bc3ed667` | S-tiempo oraculo r3 (subagente Claude): los BLOQ de la revision final de Sol sobre fe34542 |
| `1fd7b899e6` | `fb9976f7e8` | `9319eef5a1e2` | S-tiempo oraculo r4 (subagente Claude): las dos revisiones de 7a5a5be (Sol 4 BLOQ; Claude  |
| `cf1bffc06f` | `eed6abcc68` | `9632da55dee2` | S-tiempo oraculo r5 (subagente Claude) y enmienda del brief: ancla del contador antes de S |
| `7b90449f3e` | `7f4736bc59` | `cdd413e62321` | S-tiempo oraculo r6 (Claude): confirmacion acotada sobre cf1bffc (Sol 2 BLOQ + MEN 3; Clau |
| `4b36f2f1c1` | `4fb81a132b` | `41d744460ab7` | S-tiempo oraculo r7 (subagente Claude): confirmacion acotada sobre 7b90449, la rodaja fina |
| `02cde61926` | `724660e807` | `6b0b304e0b61` | S-tiempo oraculo r8 (subagente Claude): confirmacion acotada sobre 4b36f2f (Sol 5 BLOQ + 1 |
| `7573d0d728` | `0424b5372e` | `244dbf1c72b0` | S-tiempo oraculo r9 (subagente Claude), la ultima del tope: confirmacion acotada sobre 02c |
| `1b3c34c831` | `4977987935` | `ff701b8a51c0` | S-tiempo oraculo r10 (subagente Claude), minironda aprobada por Guillermo: la fase de los  |
| `6cdccdc393` | `1b778d26a2` | `4ee598ddec7c` | WIP sin verificar: S-tiempo oraculo r11 (subagente Claude), microronda de microsegundos en |
| `c92cae4ff0` | `bbd1dfe7f8` | `45859a0dbee6` | S-tiempo oraculo r12 (subagente Claude): empates del puente en us enteros y el 5 % de ENV- |
| `fd64aaad4a` | `baf3657302` | `1b609f56c6eb` | S-tiempo brief: enmienda del orquestador (24-nov), la hora de GetDate en minutos enteros |
| `341a01c701` | `eb616de39f` | `1394bec80f65` | S-tiempo brief: punto de ENV-05 (c.5) en la enmienda del orquestador del 24-nov |
| `ccc1c84d37` | `aa3b66b745` | `586e03f24034` | S-tiempo oraculo r13 (subagente Claude): la hora de GetDate en minutos enteros, en las sei |
| `ee86a40e1c` | `162c1eebdd` | `f1a083d90df4` | S-tiempo impl (Muse, 24-nov): la extension Env del probe, su fake y el runner, contra el o |
| `08d7c946cf` | `b3ac5e1e52` | `6f67cb07d4b7` | S-tiempo oraculo r14 (enmienda del orquestador): el testigo worst_* puede compartir el ms  |
| `302038aa75` | `42736e64ab` | `7627d8b50437` | Fusion del oraculo de S-tiempo enmendado (08d7c94, r14) en la implementacion |
| `6510b11115` | `da7f08123b` | `1bf3e9408597` | S-toma: oraculo de Argon desde el brief (E9), con 3 arreglos del integrador |
| `9ab48c6ffc` | `8c1e5d9d71` | `634e3eba8211` | S-toma oraculo: arreglos de Nemotron en el test (la corrida sana pasa) |
| `c4c498e3aa` | `53bed381b8` | `e65503679e88` | S-toma oraculo: ronda 2 de Sonnet sobre los 17 BLOQ de Sol r1 |
| `03167eabc9` | `125a1fd2ea` | `0f4da32df90d` | Merge de main (90c6d6b) en el oraculo de s-toma: base con el testigo comun (#17) |
| `cb4ee042a2` | `b546eb9bf2` | `dddc59fcc874` | S-toma oraculo: ronda final de Muse sobre el arbitraje de Sol r2 (14 puntos y el MEN) |
| `f66d77a782` | `616c54e84b` | `a6e183a4134e` | S-toma oraculo: los e2e adoptan el testigo comun (Claude, familia del oraculo) |
| `8a1fccda18` | `87f7461e1c` | `9d21a21da90c` | S-toma oraculo: ronda de arreglo de Muse sobre las dos revisiones de f66d77a (Sol 11 BLOQ; |
| `d842d125ee` | `1657f19cf7` | `9c8a32635b82` | S-toma oraculo 2b (Muse): parada web con orden cruda en S1 y S1c, pendiente de rechazos y  |
| `1efdeb7e32` | `644a0c2915` | `a14833ba8e36` | S-toma brief: enmienda T14 del orquestador, que cierra el pendiente por par (#33 y T4) |
| `a380916496` | `445f7a5d77` | `ba4bae965e62` | S-toma oraculo r3 (Muse, 3 + 3b): confirmacion acotada sobre d842d12 (Sol 13 BLOQ + 2 MEN; |
| `43c35cebc5` | `414f5ddf31` | `dfc321ec3f0b` | S-toma oraculo r4 (Muse): confirmacion acotada sobre a380916, los 13 puntos y la sana |
| `0a7db32fc6` | `0b86582c52` | `bd7f01510d95` | WIP sin verificar: S-toma oraculo r5 (Muse), salida de la corrida del 23-nov |
| `f6136f8b85` | `de02fbf1ab` | `8b08aa14fa6e` | S-toma: enmienda del orquestador "Aligerar S-toma" (plan v2 :72 y :161, y brief de S-toma) |
| `895275eeba` | `f4ad39c8f6` | `51a83d50e0a1` | S-toma oraculo r6 (Muse), la ultima del tope: los 6 BLOQ de Sol conf7 (N10-N15), TOM-07 fu |
| `6b52c40561` | `adda7cf342` | `fdb6e8106718` | WIP sin congelar: S-toma brief, decision de Guillermo sobre Q4 (FTO 0 con precarga) |
| `0c45b68ddb` | `b36885ee61` | `a1a7a397f2a3` | S-toma oraculo r7 (Muse) + r8 (Neon): N20, N21, N22, N24, desfase en tres partes y Q4 con  |
| `dfe941296e` | `e732356478` | `849370ea9c4c` | S-toma brief: contrato de evidencia de Q4 (enmienda del orquestador; copia de _encargo/r7/ |
| `cb5c470eca` | `c2e26237a2` | `3729c2e55040` | S3: oraculo parcial de DS4.1 (eval, mutantes y fixtures; faltan los tests, cortado por el  |
| `8ddc90fff0` | `0a398233ab` | `367899a938cd` | S3 oraculo: constructor de evidencias y test de la corrida sana (DS4.1, parcial) |
| `32723f5c14` | `fb0c77409f` | `217374f8a73c` | S3 oraculo r3 (DS4.1): negativas por check, los 10 BLOQ de Sol, mutantes y e2e |
| `100ef505db` | `30c4b89ab0` | `430a790077b1` | S3 oraculo r4 (DS4.1, cortada a los 90 min): BLOQ 3-9 y 11-13 de Sol r1 |
| `6a5164144f` | `5e1b283878` | `f86310d16995` | Merge de main (90c6d6b) en el oraculo de S3: base con el testigo comun (#17) y la #21 |
| `c6db7e35fa` | `8a23db873b` | `4a2a2f9d3cd9` | S3 oraculo r5 (Muse): testigo comun en los e2e, E1 con lease caducado, BLOQ 14, MEN 15 y l |
| `3a748a8675` | `e838398acf` | `e781f9a88d53` | S3 oraculo r6 (Muse): los PASA falsos y los rechazos a un honesto de las revisiones de c6d |
| `0b4361a612` | `1c2b84fe16` | `e0f5bf10b9d2` | S3 oraculo r7 (Muse): las dos revisiones de 3a748a8 (Sol 10 BLOQ y 1 MEN; Claude 8 BLOQ y  |
| `acfce059f9` | `133fb22889` | `117b4b271eac` | S3 oraculo r7b (Muse): marcas en (x, z), asentamiento muestreado y posicion inicial solo l |
| `a7c10b6d45` | `39f345cb6b` | `e7b1b104da63` | S3 oraculo r8 (Muse): las dos revisiones de acfce05 (Sol 10 BLOQ; Claude 11 BLOQ) |
| `b0e6e06f12` | `e541b5997d` | `27f43de022bc` | S3 oraculo r8b (Muse): altura real coherente y el epsilon del asentamiento de ONCE |
| `6208d4c68d` | `0ee7660f4f` | `3741ca69eb0b` | S3 oraculo r9 (Muse): confirmacion acotada sobre b0e6e06 (Sol 6 BLOQ del delta; Claude 11  |
| `9edf4b84b9` | `c2296624f3` | `cc08a37271eb` | S3 oraculo r10 (Muse): confirmacion acotada sobre 6208d4c (Sol 7 BLOQ; Claude 6 BLOQ y 1 M |
| `9a5b74cf8c` | `f5ec6ed8d5` | `7e892322b4c7` | WIP sin verificar: S3 oraculo r11 (Muse), salida de la corrida del 23-nov |
| `7a81bed0e3` | `09a9b4e24d` | `d8dc073bfd90` | S3 oraculo r12 (Muse), la ultima del tope: los 4 BLOQ de Sol conf7 y la reescritura E9; ve |
| `d2b51f5194` | `f1c91d0d58` | `2405d200e696` | S3 brief: enmienda del orquestador (24-nov), lo que midio la sonda combinada |
| `ff73004fab` | `a93deed3aa` | `54378555c276` | WIP sin congelar: S3 oraculo r13 (Muse), la minironda tras la sonda |
| `f01378d163` | `4d932cbb56` | `38a0ad5970b9` | S3 brief: aclaracion del orquestador (24-nov), reposo, ancla y tolerancia de posicion |
| `c31fda4680` | `ca42e9ac46` | `936b69aad347` | WIP sin congelar: S3 oraculo r14 (Muse), los 18 puntos ciegos de la r13, E9 en dos sitios  |
| `0673ba12d1` | `79bcb62380` | `8baa94babcc1` | S3 brief: aclaracion del orquestador (24-nov, noche), como se leen (ii) y (iii) |
| `b333f54298` | `d9127bd37b` | `562273a94ee6` | S3 brief: aclaracion del orquestador (25-nov), la Negativa 1 se apoya en reach_timeout_ms  |
| `a875debd99` | `fb5bea2727` | `02325da97d8e` | WIP sin congelar: S3 oraculo r15 (Muse), la Negativa 1 en mar abierto (provisional) |
| `3d66d0bcdc` | `d4081f27ed` | `10991669eafb` | WIP sin congelar: S3 oraculo r16 (Muse), la lectura en reposo en el end_tick del trabajo |
| `88346e8661` | `b2ab9845c3` | `cfecfc6a58cd` | WIP sin congelar: S3 oraculo r17 (Muse), pruebas para los mutantes vivos de la r14 y reesc |
| `ea2036c5ae` | `01ab08cc90` | `e8e9e0c2be33` | WIP sin verificar: S3 implementacion (Claude Sonnet por agy) contra el oraculo congelado 8 |
| `6cfd947cba` | `51c83a94c9` | `07267edf5946` | WIP sin verificar: S3 implementacion, ronda 2 (Claude Sonnet por agy): post_watch y el pee |
| `742aa8ef3f` | `78f9165772` | `c8d3b86e2fab` | WIP sin verificar: S3 implementacion, ronda 3 (Claude Sonnet por agy): sin trabajos de ges |
| `2ed2c44f6b` | `701b0b26a5` | `d05edc6a4a80` | WIP sin verificar: S3 implementacion, ronda 4 (Claude Sonnet por agy): la corrida honesta |
| `0956e5c202` | `e224ee2210` | `880bab232e2a` | WIP sin congelar: S3 oraculo r18 (Muse), las filas de operador de await_operator (reapertu |
| `c7c744c5c3` | `55d30535ba` | `02699192dd99` | WIP sin congelar: S3 oraculo r19 (Muse), dos pruebas para los mutantes vivos de la r18 |
| `d2b67468a0` | `2ea04190df` | `5260f2671300` | Fusion del oraculo de S3 re-congelado (c7c744c) en la implementacion |
| `467f0f57f2` | `27ff4b2002` | `edda88de1fa2` | WIP sin verificar: S3 implementacion, ronda 5 (Claude Sonnet por agy): las cuatro e2e |
| `29bc4a378b` | `c87f083ace` | `d0a277e7dca3` | WIP sin verificar: S3 implementacion, ronda 6 (Claude Sonnet por agy): el lease caducado y |
| `68aa4d3e68` | `884e6f6a78` | `239ac3e5678d` | S3 implementacion: arreglo del orquestador, el salto de linea perdido en la ronda 6 |
| `be1ef2e415` | `e955cdb94f` | `42d34bd7db0f` | WIP sin verificar: S3 implementacion, ronda 7 (Claude Sonnet por agy): act_observe de un a |
| `a960df0eda` | `7e2d591203` | `41012531b8b3` | WIP sin verificar: S3 implementacion, ronda 8 (Claude Sonnet por agy): la traza del servid |
| `9c47195aab` | `e4ac772159` | `887e34a50bbf` | WIP sin congelar: S3 brief, aclaracion del orquestador (actor sin prendas e item 5 de §9) |
| `68e5674ff9` | `d08e57a81d` | `10f38daceb34` | WIP sin congelar: S3 oraculo r20 (Muse), el item 5 a la letra de :238 y la fila sin prenda |
| `5fb1d29c4e` | `21ee0fe4d5` | `0e190b3eced6` | Fusion del oraculo de S3 r20 (68e5674, WIP sin congelar) en la implementacion |
| `8a7af05503` | `03d55d5294` | `d68960c5b2d7` | WIP sin congelar: S3 brief, decision de Guillermo sobre S3-06 (la Negativa 1, opcion (a),  |
| `129c6d2476` | `3a200d5246` | `e5393a009238` | S3 oraculo r21 (Muse): una prueba para el mutante vivo M20a2 (la fila vacia antes de las p |
| `e92fab7a85` | `814e56373d` | `3ec24bb22521` | Fusion del oraculo de S3 congelado (129c6d2, r21) en la implementacion |
| `3c212f4675` | `74851beedd` | `a1bbb6dae59c` | Fusion de la implementacion de S3 (e92fab7, gate offline en verde) en la base de la implem |
| `5e7679c52e` | `1b46ad0326` | `193ba4c162ea` | S-toma implementacion tanda 1 + piezas 5 (DS4.1 en GX10): fault hasta take_arm, S2c, reset |
| `6b730c6adb` | `211b4be0b7` | `e39876b34ba2` | S-toma ronda extra (Grok 4.6, OK de Guillermo, cortada por el tope): TOM-05 perturbacion a |
| `09a87ed586` | `61ef7b3168` | `cecc74836e6f` | S-toma ronda 7 (Grok 4.6, continuacion): cobertura posterior al terminal en conn_drop_no_e |
| `e42f705b7c` | `9e5043822b` | `1baf7f814361` | S3 implementacion ronda 9 (Grok 4.6, tras la partida diag del portatil): ItemFitsSlot sube |
| `87b717b99a` | `0dfb8970bc` | `cb318f47492a` | S3 implementacion ronda 9: test del hallazgo de la partida (ItemFitsSlot por herencia y te |
| `550e30a336` | `45279029a7` | `2a505c8ab9de` | S3 implementacion ronda 10 (Grok 4.6, extra con OK de Guillermo): motivos bad_args por ram |
| `5147d5f3b4` | `5376b0a45e` | `e61912906a3a` | S3 implementacion ronda 11 (Grok 4.6, extra): GetNum/GetStr no machacan el default cuando  |
| `fd1ba79306` | `74021df686` | `bc942bc641bf` | S3 implementacion ronda 12 (Grok 4.6, extra): manos libres antes de cada caso con hold (sp |
| `e1ff079e3e` | `751d33d1ee` | `d733fd7e5075` | S3 implementacion ronda 13 (Grok 4.6, extra): retirada del pesado con espera a manos vacia |
| `5822bb0726` | `06e57b5839` | `8ebc6a0c3f52` | S3 implementacion ronda 14 (Grok 4.6): stop de cancel_after_start en cuanto el gesto esta  |
| `f92ea1249f` | `8b24c4caa8` | `b67999ef13d1` | S3: step_s5 no revienta con require_combat cerrado en agotado/cancelado (IndexError s3_run |
| `b7da90b493` | `b5ab415823` | `d92d566ee3a8` | S3: S6 espera el ROAM completo (600 s + margen; 120 s cortaban el job vivo en la partida 3 |
| `da90e8c38b` | `c7d7e905dd` | `f2119ff714a5` | S3 fix5 (partida 4 del 29-nov, b7da90b FALLA S3-01/03/04/05/11): DressItem con fallback Cr |
| `60a26bdd05` | `2bccfae10e` | `7655548a44f0` | S3 fix6: clap FINISH, urban dtsum dup skip, combat FSM, cancel retry, LocalTakeToTarget |
| `4c7cb29597` | `1b8e49ae2f` | `2cade39318f7` | S3 fix6b: fake require_combat espera al FSM de combate antes de pedir (req_tick), como la  |
| `e7fa3616e3` | `ac1c6f8602` | `3afe93587360` | S3 fix7: move sticky additive, fighting FSM tras AddTarget, limpieza de leftover |
| `6ca6300d55` | `54a7aa781d` | `5ac91b2fc1d2` | S3 fixture oraculo (PENDIENTE Auditor): swap centros urbano/abierto en s3_marks.json por c |
| `e571cd3f5b` | `08628a70d4` | `9870d39eaf08` | S3 brief: adenda RP WoodenCrate en lugar de Land_Chair_1 (:198) |
| `2f9c1d08b1` | `e3a54a4266` | `eb236400f544` | S3 fix9: tests WoodenCrate sin objetos ajenos (reset #10/A3), fake registra props; probe s |
| `53bb478865` | `155ad9aaac` | `ca38f7a0c623` | S3 fix10: sin ServerRequestEmoteCancel al arrancar job; solo FINISH del leftover sticky +  |
| `e79b597b08` | `5a14bfc11d` | `506172feb5c0` | S3 fix11: wait_clear acotado (2500 ms + ForceClearSticky), FINISH reenviado cada 500 ms co |
| `e62123883d` | `473db9c440` | `5bbfd7c75d27` | S3 fix11 (codigo): wait_clear acotado 2500 ms + ForceClearSticky, FINISH cada 500 ms con P |
| `18302a3837` | `3136284ad9` | `49a9891c8403` | S3 fix12: sticky down/come/tauntthink, diagnostico can_play_false, wait_inv tras ClearHand |
| `f4294f2f85` | `2f023d0dbc` | `c556f74a542f` | S3 fix13+fix14: cleanup veraz, liberar command modifier, FINISH gestos finitos |
| `e54e3be8d8` | `72194f917b` | `062930465985` | S3 fix15: lectura GetCargo() de la caja in-game (Print crate_cargo) tras CreateObjectEx y  |
| `7c68c3a16c` | `69c9e5f6db` | `b541d8b643ba` | S3 brief: adenda e571cd3 cita sha256 del zip b7da90b (Auditor) |
| `dda2b179a4` | `5be070bb0d` | `bf9dd7837f92` | S3 fix16 (Grok): liberar GetCommandModifier_Action con INTERRUPT/END/DeleteCommandModifier |
| `2bf7c320ed` | `1d1dca427d` | `68fee4348403` | S3 fix16: entregables del encargo (arnes S9 run_s3_partida_portatil.ps1 y lib_reinicio_caj |
| `2503e554c1` | `2333175d12` | `e24306b24c25` | S3 fix17 (partida 12 FALLA S3-04/05/07/09): INTERRUPT solo para clap (regresion fix16 en m |
| `738c0e4de6` | `db6cbc2fc0` | `569bcdfa139a` | S3 fix18 (DeepSeek): move cierra con END solo (sin CMD_ACTIONINT_FINISH; INTERRUPT solo cl |
| `289c9aeb60` | `ad32576834` | `a019c10a067d` | S3-04 oraculo: finished_after_cancel (cb_normal con cancelacion pedida antes o en el mismo |
| `5b2d3248c4` | `06fb5c192b` | `6eaba5401226` | S3 fix19b (DeepSeek): wakeup de actores eAIBase dormant (StartDefault), END fail-closed, c |
| `2e3e0735ab` | `13cf68e790` | `c6c460905f4f` | S3 fix19c (DeepSeek): detector END del fake ignora comentarios/literales y exige EndCallba |
| `1c47dba03a` | `fbd735cd1f` | `fe2f43e8d8f7` | S3 fix19d: fake lee la sonda con UnicodeDecodeError -> invalid (Sol caso 7) |
| `aa2ee55596` | `7c76237fcc` | `a4bf6bc51e2b` | S3 fix19e: la clase E2E de fix19 sale de test_s3_offline.py (oraculo congelado) a test_s3_ |
| `eb196b47ec` | `380043e4d8` | `b57e086380d7` | S3 fix20: despertar del actor por tick mientras el gesto esta activo (eAIState_Dormant ree |
| `c21c907526` | `99206535a1` | `c7b1b9dd7a47` | S-cam oraculo: fixtures de DS4.1 desde el brief (parte 1, parcial) |
| `f4f5f78db1` | `c4cdaad452` | `1afaa23490a2` | S-cam oraculo, etapa A (DS4.1): esquema de evidencias y CAM-01 y CAM-04 |
| `94dc9e7ee5` | `d6203672d2` | `99d455ec0273` | S-cam oraculo, etapa B (DS4.1, cortada a los 90 min): avance en s_cam_eval.py |
| `a530e07a65` | `752a577cb2` | `942055baa618` | Merge de main (90c6d6b) en el oraculo de S-cam: base con el testigo comun (#17) y el nucle |
| `762a4b1b89` | `09225e686f` | `39ae9d53c309` | S-cam oraculo, etapa C (DS4.1): CAM-06, CAM-07 y CAM-08 (foco y DOF) |
| `a5e6de2496` | `d437f5dba8` | `bd01b5a798b5` | S-cam oraculo, etapa D (DS4.1): CAM-09 (HUD, quickbar y auxiliares) y CAM-10 (parada a mit |
| `50cf0c1068` | `2ad33e446d` | `52ba452ff99d` | S-cam oraculo, parte 2a (DS4.1, con el renombrado de Muse): mutantes, corrida sana sinteti |
| `25931dd455` | `658b5d7964` | `dec03bd8a5c3` | S-cam oraculo, parte 2b (DS4.1): negativas E9, una negativa por check, slow_stop, E1 y los |
| `d16f256a48` | `5a62d8a3c4` | `89ec6dcb1fd7` | S-cam brief: las filas del recorrido llevan las 9 celdas crudas m00..m22 (36 columnas, pag |
| `f096dc03d7` | `df3b8bb5cd` | `130612200cbf` | S-cam oraculo r1 (Muse): las dos revisiones de 25931dd (Sol 16 BLOQ; Claude 14 BLOQ, 8 MEN |
| `b30f7b72ee` | `76c6886521` | `f2f614ea4002` | WIP sin verificar: S-cam oraculo r2 (Muse), salida de la corrida del 23-nov |
| `59592eb69b` | `74753cc74d` | `f730b7729191` | WIP sin congelar: S-cam oraculo r3 (Muse), con la pasada de mutacion del orquestador |
| `10ae427adc` | `aeba0332c1` | `4c5f4bee87d6` | S-cam brief: enmienda del orquestador (24-nov), los hechos de motor de la sonda de cliente |
| `824fcc7c83` | `f8143a82e6` | `d6cd600ee02b` | WIP sin congelar: S-cam oraculo r4 (Muse), los puntos ciegos de la mutacion, los FALLA fal |
| `6c38ab26e1` | `c40c55e8e4` | `80af1a4fd918` | S-cam brief: decision de la principal (25-nov), las cotas de captura se rederivan de lo me |
| `b1d56d4737` | `9eadd11599` | `6d2621d2c616` | WIP sin congelar: S-cam oraculo r5 (Muse), las cotas de captura rederivadas, la YPR de 17  |
| `05198036f8` | `56ccd87651` | `8abcb252d495` | S-cam oraculo: el fichero YPR de la v5 pasa a qa/fixtures (enmienda del orquestador, 27-no |
| `27665add06` | `07c36599f0` | `a8c6bb015b66` | S-cam oraculo r6 (DS4.1) y precision del brief: el roll sale de M1 (decision de Guillermo, |
| `010599179e` | `9369c6033f` | `bdfa5ce39fbd` | S-cam implementacion r1 (Neon por agy) contra el oraculo congelado 27665ad |
| `df6b63a539` | `f4506275db` | `f7b86b999c15` | S-cam implementacion r2 (Grok 4.6, cortada por el tope): espera de input en tramos, dt aco |
| `56a2fbf27e` | `7a8696c43a` | `e7474eb4edec` | S-mapa: oraculo (eval, mutantes, tests, fixture) de Argon desde el brief (E9) |
| `c26e0a47ae` | `4378da5a66` | `f6c4cc6f1774` | S-mapa oraculo: ronda de arreglos de DS4.1 (tests en verde salvo e2e) |
| `df134b2f9b` | `9cfaadf2fb` | `94c25741ead3` | S-mapa oraculo: ronda de DS4.1 con los BLOQ de Sol r1 (en curso) |
| `c8421d8e9e` | `9cb3fd9707` | `ad7911c80879` | S-mapa oraculo: las 4 negativas que fallaban (DS4.1) |
| `7a646630a6` | `06b1c372fd` | `a68fdbf23cbf` | S-mapa oraculo: identidad sintetica con los parametros D12 del nucleo final |
| `8a7a969c02` | `f7c447e2dc` | `e9490f72fb7d` | S-mapa oraculo, ronda final (DS4.1, cortada a los 90 min): 7 de 9 regresiones de Sol r2 |
| `3d25c29de0` | `271f61a0d2` | `f97c4f764b19` | S-mapa oraculo: cierre de la ronda final (DS4.1): r1-5, r1-7 y el MEN |
| `e64c0d1f5b` | `3ce74ba42e` | `fde8c56c7f9a` | S-mapa oraculo: los e2e adoptan el testigo comun del nucleo (DS4.1) |
| `d518d3d212` | `a9d8f84a05` | `95e86080454d` | Merge de main (90c6d6b) en el oraculo de S-mapa: base para la reapertura de e64c0d1 |
| `723d08cd28` | `fc96cbd438` | `2d1842bac218` | S-mapa oraculo, reapertura (DS4.1): MAP-03 contra la superficie interpolada de las muestra |
| `d92f7985a0` | `fd868ed87c` | `c5c137a6f8e5` | S-mapa oraculo r5 (DS4.1): las dos revisiones de 723d08c (Sol 4 BLOQ + 1 MEN) |
| `2ea05564b0` | `4bf08bef5a` | `e648b0169224` | S-mapa oraculo r6 (DS4.1): confirmacion acotada sobre d92f798 (Sol 4 BLOQ + MEN 5; Claude  |
| `093515c64a` | `d29647d9f8` | `a212bc9d67cf` | S-mapa brief: enmienda del orquestador con los seis puntos reales (r7) y su procedencia |
| `dadc1ec934` | `200e7328f2` | `94e30140b884` | S-mapa brief: enmienda del orquestador con el P_GROUND real (r7) |
| `efe577a059` | `bf10c5f4d7` | `089896d3d535` | WIP sin verificar: S-mapa oraculo r7 (DS4.1), fixture real y cierre de Sol conf6 |
| `17a9f2f56c` | `044c394df6` | `2d98351f67d4` | S-mapa brief: enmienda del orquestador (24-nov), lo que midio la sonda combinada |
| `ae4da9ff6a` | `f7cc1f711b` | `c4b60edef032` | S-mapa brief: adenda del orquestador (24-nov), el mar a 1,0 m |
| `e6cd3fcf0f` | `75c98c48af` | `47e9b51d9c1e` | WIP sin congelar: S-mapa oraculo r8 (DS4.1), la minironda tras la sonda |
| `1b72a9488a` | `a4f3df30fb` | `9964f192a639` | S-mapa brief: adenda del orquestador (25-nov), el puente de S-mapa-1, medido |
| `e82da3a7c8` | `c176b04df5` | `7b6024818a17` | WIP sin congelar: S-mapa oraculo r9 (DS4.1), el puente medido y el mar a 1,0 |
| `cc8fbfffc0` | `8379f72a5f` | `a662da5319ea` | WIP sin congelar: S-mapa oraculo r10 (DS4.1), seis tests en rojo de la suite vuelven a ver |
| `9e8cc4ed4a` | `75ff2766dd` | `185818be9b1e` | WIP sin congelar: S-mapa oraculo r11 (DS4.1), cuatro pruebas para M02, M06, M09 y M11 (M07 |
| `eebb2d6f6e` | `0d6bf32ce9` | `75e57eded8a7` | WIP sin congelar: S-mapa oraculo r12 (DS4.1), M07 con motivo propio cleanup_count_mismatch |
| `279597c4be` | `d9a7a452ad` | `737e7980fc44` | S-mapa implementacion desde cero (Grok 4.6) contra el oraculo congelado eebb2d6; DSBX_QA_F |
| `c564cbd857` | `d15dcd9ca3` | `ec301ca92522` | Fusion LOCAL (sin push) de S-cam df6b63a y S-mapa 279597c para la partida diag de dia agru |
| `c11265b82f` | `d830669121` | `1d8ceda26473` | S-cam r3: runner DPI-aware, linea base de overlay en S0 + ovl_vis_src, SCAM-S0 de confirma |
| `a36ed578ad` | `33cf1d5d96` | `39e749474c28` | S-mapa opcion A r15 (WIP para adversarial, SIN congelar): mar fijo 1,0 en sonda/fake/oracu |
| `4297059f13` | `a81d770758` | `d3710c00047a` | S-mapa r16 WIP (no congelado): cierre hallazgos Opus ronda 2 |
| `d0df157a3d` | `c7892eef50` | `06500781214f` | S-mapa r17 WIP (no congelado): cierre hallazgos Opus ronda 3 |
| `82d5021715` | `31b8dfe3b5` | `6171be6a3618` | S-mapa r18/r19 candidato (opcion A): fixture derivada 1,0 con procedencia, recert C2/V3 re |
| `22e406f3eb` | `2931c32ca3` | `8d5c8244d226` | S-mapa r20 candidato: procedencia por ventana vigente, certificadora intacta, rev-parse +  |
| `fb223c2763` | `b23e2c0526` | `efaa7bcaa1e3` | S-mapa r21+r22: ancla de ejecucion E9, cotejo global, overflow, MAP-01 observado, mutantes |
| `70bba559e7` | `aaec962cf1` | `2171854d6589` | S-mapa r23: E9 estructural, normalize_height compartida runner/eval, exit code recert, pro |
| `1402a42c3f` | `8093f30443` | `5a8d0ecb0705` | S-mapa r24: lista blanca de sellos de ejecucion + E9 endurecido, wire.py revertido a 22e40 |
| `d77da87df9` | `7367bf2c8f` | `870b7cc13ab6` | S-mapa r24b: lista blanca con referencias fijas (70bba559, a36ed578) y recert regenerado ( |
| `b24a634b6f` | `b4c4874ed2` | `c240ff4c5789` | S-mapa r25: guarda raster en runner, test SHA aislado, E9 Handles activo, limite int binar |
| `b473de4f48` | `a7e4f2934f` | `8c01ba4d9c17` | S-mapa r25b: recert_C2V3_r18.json regenerado (script_sha256 del recert actual; punto fijo) |
| `9aba8f5cfe` | `32e7773652` | `0e3d66a9456d` | Fusion LOCAL (sin push): S-cam 9f2db6f (via c11265b) + S-mapa sellado b473de4 |
| `a2eea32c6f` | `23e1ed0831` | `57c6655e53f1` | S-cam r4 (Grok): CAM-02 LocalValue, CAM-03 warmup path, CAM-06/09 crosshair, CAM-07 Overri |
| `d22b1fd538` | `fd520e948c` | `187bb1c08011` | S-cam SCAM-S0 desacoplado sobre fusion a2eea32 (DeepSeek ds/scam-s0 438e7cb): DSBX_QA_SCAM |
| `69e6f3abfc` | `0d8424c620` | `9c9e36687282` | S-cam scamr1 (DeepSeek): foco real de DayZ (SendInput/PrintWindow), CAM-09 barrido HUD, CA |
| `c87d51ba44` | `0f37da3277` | `2c92e66cf42e` | S-cam scams0b (DeepSeek, Sol NO APTO): captura S0 prescindible ante GetClientRect (except  |
| `231e937273` | `ea6b44e4c1` | `09d398acc70f` | S-cam: capture_window sin PrintWindow por defecto (PW_RENDERFULLCONTENT cuelga al cliente  |
| `fdc806340c` | `3303cc34cd` | `6c6a7332b711` | S-cam: capture_window reintenta la ventana DayZ 10 s y lista ventanas visibles si falta (p |
| `374787736a` | `d7511acf3c` | `e394135ad5bc` | S-cam: localizar el cliente por proceso (sin titulo ni visibilidad) y restaurarlo si esta  |
| `cc56c19fcd` | `8398782d86` | `f8a81ba29068` | S-cam: CAM-09 pareja de state-reads consecutivos con medio en 1880-2120 y ancho <=245 ms ( |
| `40c6d35b5c` | `0b157ee046` | `8371f3339020` | S-cam: ventana del cliente al frente antes de capturar (capture_diag.jsonl), foco por proc |
| `9f192c3014` | `5fda129cbc` | `0280ca5cdb13` | S-cam: detecta cuadro de cliente blanco/negro liso y fuerza re-presentacion (minimizar/res |
| `1f45df6e94` | `158f799204` | `ddf193c6950b` | S-mapa fix1 (DeepSeek): censo posterior diferido al frame siguiente real en DoPlaceGround  |
| `6b6103bf76` | `ed9e29feab` | `8dd492e2b075` | S-mapa fix1b (DeepSeek, Sol NO APTO sobre fix1): continuacion diferida con propietario (Be |
| `372a0788cb` | `04ef37effa` | `06c4e4389c91` | S-mapa fix2 (DeepSeek): censo diferido K=10 (sonda+fake), diag_del_*, R0 V3/P_GROUND, r1_c |
| `685a20ba5a` | `9382280827` | `7fbf30ef0876` | S-mapa fix2b (DeepSeek): AbortExtJob consume m_OpIndex, tests de barrera ext_wait/TTL y de |
| `66dcaaa7bb` | `51b73c3d81` | `f46dbad2c57e` | S-mapa fix2c (DeepSeek, Neon smapa3): test estatico de la guarda de AbortExtJob y test din |
| `e5af606dc6` | `8c2f18409b` | `3c15345a26e9` | S-mapa diag (DeepSeek): modo DSBX_QA_MAPA_DIAG=1 del runner para la Ronda 1 (centro +-2 ce |
| `86399c62e8` | `4841799f71` | `819c65d11358` | S-mapa recert V1/V2 con Ronda 1 real (DeepSeek smaparecert): V1=R2A31 k*=8, V2=R2A03 (rese |
| `d4bf66003e` | `2ba5fff54f` | `5beb16ad0c35` | S-mapa recert: datos diag de la Ronda 1 (entrada del recert y del test (a)) |
| `644d2865fa` | `e2d7e928e0` | `b6372faef5f2` | M1: certificado +-2 celdas V1/V2 (2 sesiones diag solo servidor) |
| `a737c97bef` | `ab526edd41` | `df4ea75d5c7d` | S-mapa recert V1/V2: req centrado en el certificado (M2), _allowed cerrado (M3) y BAJOs |
| `aea401a32f` | `a250d1190e` | `252cbd8b22ac` | S-mapa recert V1/V2 r2: cierra los PASA falsos de Sol r1 (duplicados, offset fuera, huerfa |
| `506a4f5deb` | `ea3eee2804` | `0592d3d86933` | Merge aea401a (Auditor: tests M2/M3/BAJOs recert V1/V2) en ds/smapa-recert con M1 (644d286 |
| `242168d153` | `23edfff2f8` | `39ea74892057` | S-mapa recert: cablea M1 (m1a/m1b) en los 2 tests M1 sin xfail, SESSIONS_ROOT=m1_sessions, |
| `7c1b98cf38` | `a3c184db32` | `9016003d996c` | S-mapa: acredita sello de ejecucion 88d63c963d68af46 (DEC Auditor opcion A); certifying_pr |
| `2761d646ac` | `aa63429fb1` | `373c07bc6175` | S-perf: oraculo parcial de Argon desde el brief (E9), sin tests |
| `759db865f0` | `1fe4d8b372` | `4c857b294e72` | S-perf oraculo: tests de Nemotron, con arreglos del integrador |
| `8b1de0eb97` | `805c6ae309` | `19babe779422` | S-perf oraculo: arreglos mecanicos del integrador (86 errores, check_12) |
| `cd6361b8c0` | `a86fa9d5a5` | `48b2ed5eac02` | S-perf oraculo: ronda de logica de Nemotron, cortada por el tope diario (en curso) |
| `8c3932b451` | `eca732ff66` | `ac5401f72e97` | S-perf oraculo: Nemotron (NIM) cierra los fallos de logica |
| `7659ada3dd` | `21cda82e8a` | `511ca0208ce9` | S-perf oraculo: repaso y endurecimiento con Sonnet |
| `d3b8b1c29d` | `dc9b66343d` | `626828846a9a` | S-perf oraculo: ronda 2 de Sonnet sobre los 14 BLOQ y 2 MEN de Sol r1 |
| `09444b7179` | `460fb901f5` | `05c60aa83760` | Merge de main (90c6d6b) en el oraculo de s-perf: base con el testigo comun (#17) |
| `90658b1a69` | `9a21510124` | `84b35f107d6c` | S-perf oraculo: ronda final de Muse sobre el arbitraje de Sol r2 (12 puntos y el MEN) |
| `81d9994d43` | `df1e1749cc` | `2ca5bcc65dee` | S-perf oraculo: los e2e adoptan el testigo comun (Muse, familia del oraculo) |
| `d738e98e98` | `270fbd4419` | `2d913276cd9c` | S-perf oraculo: ronda de arreglo de Muse sobre las dos revisiones de 81d9994 (Sol 7 BLOQ;  |
| `a54a752a54` | `82db4ac41a` | `7999413b9865` | S-perf oraculo 2b (Muse): el escaneo de identidades corre dentro de evaluate() |
| `227446c950` | `985c8b6680` | `bc1dd200a1b2` | S-perf oraculo r3 (Muse): las dos revisiones de a54a752 (Sol 8 BLOQ; Claude 8 BLOQ) |
| `cced4017dc` | `5cdda8919f` | `a437aa3c6084` | S-perf oraculo 3b (Muse): sello real del adaptador de S3, checkpoints desde la primera fil |
| `e843f12b2c` | `a5b8d5797f` | `ede1c4221952` | S-perf oraculo r4 (Muse): confirmacion acotada sobre cced401 (Sol 8 BLOQ + 1 MEN; Claude 7 |
| `08c73cd10b` | `7941a84705` | `cf4dc954999f` | S-perf brief: enmienda del orquestador sobre el vaiven de las criaturas (7 s) y el desplaz |
| `6fecceace3` | `cbbcde10df` | `325b75c5da88` | S-perf oraculo r4b (Muse): sin la regla de cuerda de 5 s en las criaturas (FALLA falso de  |
| `4ad753dde4` | `378f74b210` | `403bd275172f` | S-perf brief: correccion de la enmienda del vaiven (cadencia de snapshots de 4000 a 6000 m |
| `d3c5d4b238` | `16a6160c0b` | `4c988475c836` | S-perf brief: cada actor conducido necesita su propia fila de act_observe; ningun id se en |
| `ef5009bca1` | `3a2955b43f` | `ac939172785d` | S-perf oraculo r5 y r5b (Muse): confirmacion acotada sobre 6feccea y el PASA falso de iden |
| `1c1be075ac` | `bc2d282230` | `d68aff53129a` | S-perf brief: el enlace de la observacion propia, por zona y en el instante de la fila (co |
| `6f74aabab2` | `1bc20805c7` | `c990078a322c` | WIP sin verificar: S-perf oraculo r6 (Muse), salida de la corrida del 23-nov |
| `6ee6f13b80` | `6b79449ee5` | `54d25f3c095d` | S-perf oraculo r7 (Muse), la ultima del tope: los 6 BLOQ de Sol conf7 y la etiqueta de b09 |
| `ba48ddd3d8` | `2b75988d9f` | `160add06b3b0` | S-perf brief: enmienda del orquestador (24-nov), lo que midio la sonda combinada |
| `7a3e015840` | `0bea9b582c` | `4744c369ca1a` | WIP sin congelar: S-perf oraculo r8 (Muse), la minironda tras la sonda |
| `5450799c4d` | `f4e90f005c` | `f091e1e28652` | WIP sin congelar: S-perf oraculo r9 (Muse), cinco pruebas para los cinco mutantes vivos de |
| `570ede612d` | `2fb4cfcd4f` | `9102ed5bea06` | S-perf impl tanda 1 (DS4.1 en GX10, piezas 1-4): X_Perf.c, fake_ext_perf.py, s_perf_run.py |
| `6129f01492` | `fcbc320100` | `efe4c78028f5` | Fusion de la implementacion de S3 (e92fab7, gate offline en verde) en la base de la tanda  |
| `7a94dc8f38` | `52cab57e83` | `f6e32106d0c8` | S-perf impl tanda 2 (DS4.1 en GX10 + Grok 4.6): conduccion de actores por S3, --part run P |
| `fbaf61d097` | `f344fdf525` | `a9a75d1a3363` | S-perf implementacion tanda 3 (Grok 4.6, cortada por el tope): polls y cadena de snaps, de |
| `b74e3b434d` | `9cc7bf3dde` | `9cfca6faa9df` | S-perf ronda extra (Grok 4.6, OK de Guillermo): ventana de clustered_samples medida de ver |
| `4ed91460dd` | `772b88132c` | `a6d70add7152` | S-perf arreglo de compilacion (Grok 4.6): GetEmoteManager por PlayerBase, no DayZPlayerImp |
| `408656edc0` | `1eaccf5b75` | `73ef73b56eff` | S-perf: tope del paso de operador N6 (bench_reset_foreign) de 120 a 300 s; ni el oraculo n |
| `a2313a3f3e` | `b1153d533e` | `cd7527dc67b5` | S-perf fix PRF-01 (partida Willy 12:15): Fingerless_Gloves_Brown no existe en vanilla (mis |
| `bd854075ea` | `bacad37d26` | `73ef73b56eff` | Revert "S-perf fix PRF-01 (partida Willy 12:15): Fingerless_Gloves_Brown no existe en vani |
| `0894836259` | `8547f5f17e` | `cd7527dc67b5` | Reapply "S-perf fix PRF-01 (partida Willy 12:15): Fingerless_Gloves_Brown no existe en van |
| `4aca25b86d` | `bc290ffd48` | `ff976cbb6506` | S-perf fix PRF-01 (partida Willy 12:43): perf_window_start devolvia has [payload,payload]  |
| `ec52e1cd56` | `b9633f88a3` | `a5976372e612` | S-perf runner: S0 espera acotada al jugador director (preflight_rejected_no_director_playe |
| `a2d3c3da55` | `2aa17e6740` | `5c291e9693d6` | S-perf fix3: infectado ZmbM_CitizenASkinny_Blue (la Base es scope=0), preflight exige scop |
| `3724e3b1f2` | `dd8fb0f888` | `d425aa5e8631` | S-perf fix4 (DeepSeek): PRF-02 args opcionales con temporal (bad_args), PRF-03 warmup por  |
| `a0a9f6a8aa` | `d40844e4b7` | `e9ce2bc80a3a` | S-perf fix4-real: fix4 3724e3b con test_s_perf_offline.py restaurado al congelado (es fich |
| `7bd068298e` | `c9fa9d9a4a` | `c9bf43763775` | S-perf: rebase de fix4-real (a0a9f6a) sobre el oraculo sellado bc5b31a (solo s_perf_eval.p |
| `62b00c8660` | `4f01af5ff1` | `72f3716433ad` | Doc: brief S-perf page_size=20 -> 8 (adenda C1 del sello bc5b31a; solo documento) |
| `4c3cb2443c` | `2964132ffe` | `82f7cef061d8` | S-perf fix5: despertar de actores por tick (todo modo de TickBehaviour), borrado diferido  |
| `2bbaa3e10e` | `d035c45a14` | `9acaf5b88e1e` | S-perf fix4b integrado: lecturas con temporal, rechazos del fake, cierre N6 exige confirma |
| `46bd27a2a8` | `fa5808c05a` | `fd271e122675` | S-perf (premortem Neon): contadores N6 tolerantes a float/str ('0.0') en el censo final; t |
| `79a6f57879` | `4b4b09c059` | `9d581b082916` | S-perf: arregla Syntax error de Enforce (// al inicio de linea) en X_Perf.c:1006 hallado p |
| `a44104dd6b` | `1ea0655516` | `eb91c41b62eb` | S-perf (partida real 02:48): act_observe por actor con 3-4 actores (payload_overflow), ult |
| `da849f9bd2` | `5a32624948` | `133bfb22755c` | fix5b: cadena de gestos continua (poll 0.4, asentamiento, maintain en snapshots) y adelant |
| `d3157a82a5` | `3c6bfbc686` | `b2a437f502fc` | fix5c: sondeo predictivo del gesto (primer sondeo 2.0 s, luego 0.15 s) |
| `97c1e98f39` | `872e46fcd7` | `b9fd589ef5ff` | fix5d: prioridad al sondeo de ventana, reinicio de gesto con retardo y escalonado entre ac |
| `754f6d7fdf` | `3ddff412e4` | `26ef8dca7ac1` | fix5e: desfase de fase entre actores de gesto via finish_timeout del primer job; guardia d |
| `8845e19fac` | `6f2aa18b08` | `6ae796811ee8` | fix5f S-perf: mutantes empty_req_classes (preflight con clases vacias) y obs_class_mismatc |
| `db7732fa63` | `9fb5fb2617` | `146d13358798` | S-perf PRF-02 variante B: runner publica marcas de ciclo (ultima pagina del job de gesto,  |
| `928a13613e` | `8e22073773` | `110303c3995b` | s_perf_eval_b: cada marca valida excusa una unidad de deficit por fila (con 2 actores de g |
| `6c5dd4e709` | `d9d52363cf` | `0174f07a701d` | S-perf: wp_legs de roam por ancla de desplazamiento (>=2 m) en vez de esquinas (ROAM real  |
| `2ee7a86449` | `ef6f6866c5` | `d07956a38717` | s_perf_eval_b: marca valida solo en job de gesto (recurso actor:*) con cadena req<=start<= |
| `5e74aab9a2` | `cac2e964d5` | `47b6123df129` | S-perf: finish() para el gesto vivo antes de job_free (busy dejaba sin cubrir el ultimo ch |
| `b436d399f3` | `66fabbf6c0` | `408bf6ccf79f` | S-perf variante C (runner): un job de gesto por actor y escalon con finish_timeout 300 s ( |
| `b8dcc1c10a` | `9504a17940` | `47b6123df129` | Revert "S-perf variante C (runner): un job de gesto por actor y escalon con finish_timeout |
| `2d6c739fde` | `517e4e76c9` | `7bc80ed528b1` | S-perf sonda: +1 ms de guarda en el paso de muestreo (PRF-03 base span 59999.97 en la part |
| `0106c46453` | `2368274d97` | `e8439c907431` | S-perf runner: finish_timeout del gesto 15 s -> 6 s (>=1 completion por cuarto de 15 s exi |
| `458435cd81` | `9b33a69389` | `1d2249f7479d` | S-perf sonda: wp_legs_n = dest_reached del ROAM (X_Actor.RoamDestReached), sin ancla de 2  |
| `b829ee13e4` | `7028f9386c` | `674e82f7f08b` | S-perf #11 (lane DeepSeek GX10 por consejo; implementa RP): cancel acotado opt-in en la so |
| `0da68e5cc8` | `bc13aa8ac3` | `95ac53a16e46` | S-perf #11: reintentos de cancel con EndCallbackCommand/InterruptCallbackCommand/Cancel al |
| `b9c6e4aca9` | `28d4eee56f` | `8d788eca9492` | S-perf #12: job_free tras pedir el gesto siguiente (menos hueco entre claps); EMOTE_RESTAR |
| `8c82bc3ff3` | `2caf63c7ef` | `c8932ca3302f` | S-perf #13: guard de checkpoint para maintain en el bucle principal (cadencia de snapshots |
| `d9d308c419` | `597ed1d504` | `bc7c061aa392` | S-perf B: eval_b cruza completions con terminales OnFinish reales y wp_legs con filas ROAM |
| `4025b5f9e5` | `a37f8687c6` | `02b41e336695` | S-perf B: terminales OnFinish con emparejamiento 1:1 global y cruce ROAM no concluyente cu |
