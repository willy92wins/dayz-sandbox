# product-spec.md — DayZ Sandbox

> **Definición de Producto Final (DPF)** — el contrato de "qué es terminado".
> Lo lee toda sesión al entrar (referenciado desde `CLAUDE.md`). Es el target estable;
> el progreso vivo va en handoffs (`30_Sessions/`) y `HANDOFF.md`, NO aquí.
> Se cierra/actualiza con el Grill de producto (workflow.md §"Grill — Modo A").
> Cambiar el alcance = entrada en el Changelog, no deriva silenciosa.

**Estado: CONFIRMADO con Guillermo el 2026-10-24 (Grill Modo A).** Sale del research fase 0 (`research/2026-10-23-dayz-sandbox-consolidado.md`) y de sus decisiones del 2026-10-23 (consolidado §11).

## Qué es "terminado" (alcance acordado)

DayZ Sandbox es un estudio local de escenas para DayZ: desde el navegador, un creador prepara, aplica, rueda, resetea y repite escenas en un servidor que corre en su PC, sin tocar JSON ni scripts. El producto final es standalone: un mod gratuito (servidor + cliente) y una app web con su backend local, sin depender de mods de terceros. Prioridad: cine/machinima.

- **M1 — MVP de cine (Chernarus; Expansion AI como adaptador opcional para los NPC):**
  1. Escena como documento versionado: objetos, infectados, animales, actores NPC con vestuario, marcas y gestos, hora y clima. Guardar, cargar, aplicar, resetear y repetir sin tocar nada ajeno.
  2. Rodaje: cámaras guardadas y caminos de cámara con claves (posición, orientación, FOV y enfoque), sin HUD. Una toma lanza a la vez cámara y actores, y se puede parar.
  3. Web: mapa 2D, árbol de escena, inspector, biblioteca de plantillas (objetos, vestuario, gestos), cola con estados observados y layouts personalizables.
  4. Todo local y funcionando con el MCP apagado.
  5. Co-edición en vivo (decidido el 2026-11-10): la persona y una IA editan el mismo borrador a la vez, cada una ve los cambios de la otra al momento y la IA nunca pisa un cambio humano. La IA entra por la fachada MCP sobre la misma API y solo toca el documento: aplicar, rodar, parar y quitar del juego siguen siendo de la persona (H1).
- **M2 — Standalone:** IA propia de cine en lugar de Expansion: una "marioneta de ruta" (el actor recorre una ruta con tiempos, trazada en el mapa o grabada del pase del creador, igual en cada toma), más ir a marca y gesto, con las mismas escenas guardadas; cambio de mapa con reinicio de sesión entre los mapas instalados.
- **M3 — IA opcional:** la IA que propone y coordina escenas enteras (H2), siempre con aprobación humana. La fachada MCP y la co-edición se adelantan a M1 (bloque I).

Supuestos confirmados el 2026-10-24: M1 es para uso propio (sin instalador); las tomas se graban con OBS u otra herramienta externa; eventos/RP queda fuera de esta versión. **Desde el 2026-12-24 la versión 1.0 es pública** (ver Changelog de alcance): lleva instalador (F4) y ya no es solo para uso propio.

## Cláusula de desafío (el criterio sirve a la intención)

Cada criterio de aceptación de abajo es la forma *verificable* de una **intención** (el `Intent` declarado en su sección). El criterio binario es el gate de aceptación y **no se cumple a la letra rompiendo el espíritu**. Si al planificar o implementar una fase detectas que:

- (a) un criterio **choca** con su `Intent`,
- (b) hay un camino **más simple** que satisface el `Intent` igual o mejor, o
- (c) el `Intent` revela un **criterio que falta**,

estás **obligado** a surfacearlo en el **Grill de plan (Modo B)** ANTES de implementar — no como justificación a posteriori. El usuario adjudica; todo cambio de criterio se anota en el *Changelog de alcance*. La intención **no sustituye** al criterio binario: lo explica y autoriza a renegociarlo con visto bueno.

## Criterios de aceptación verificables (R26)

> Estado: ✓ hecho · ⏳ en curso · ❓ sin empezar · [verify] correcto offline, falta validación final. Repasado el 2026-12-26: qué prueba tiene cada criterio y qué le falta, en `DayZSandbox_dev/evidence/2026-12-26-criterios-1.0.md`. Marcado el 2026-12-14 tras el cierre de M1 (#37), con la evidencia de `DayZSandbox_dev/plans/` y `evidence/`: la mayoría de los [verify] se probaron en partida con DayZDiag y les falta la pasada en retail (E4); B6 sigue abierto (reset entre tomas). D5 pasó a [verify] el mismo día: el mapa de la web ya coloca por clic; la alineación del satélite con las coordenadas del juego queda contrastada con los 6 puntos certificados de Chernarus (evidencia en `DayZSandbox_dev/evidence/2026-12-14-mapa-georref.json`) y falta la medición en partida del apoyo en el suelo.
> Salvo que se diga otra cosa, cada criterio se mide en DayZServer y cliente retail (no solo DayZDiag), en Chernarus y con el modset fijado.

### A — Escena como documento (M1)

> **Intent**: el creador describe una escena una vez y puede aplicarla, resetearla y recargarla idéntica; nada fuera de la escena se toca.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| A1 | Documento de escena versionado con JSON Schema publicado; 5 fixtures inválidas (clase desconocida, fuera del mapa, presupuesto excedido, campo extra, versión errónea) se rechazan con la ruta JSON del error | Test del backend con fixtures pos y neg (exit 0); el log del bridge no recibe ninguna orden de las inválidas | ✓ |
| A2 | Aplicar `escena-basica-cine.json` (20 objetos, 10 infectados, 3 animales, 2 actores NPC con vestuario) da conteos exactos por clase y error de posición < 0,5 m | Lectura en servidor de las entidades registradas en la escena; infectados y animales, en un checkpoint al crearlos y antes de soltar su IA | ✓ |
| A3 | Reset: borra el 100 % de lo suyo y nada ajeno; nunca mueve lo ajeno ni toca la persistencia. Si un contenedor suyo guarda algo ajeno, el contenedor se queda con ese contenido, lo ajeno conserva su clase, pose e inventario y el reset termina `parcial` con su motivo `[intent: el riesgo crítico del research es borrar lo ajeno]` | Fixture negativa: un objeto colocado a mano sobrevive; un objeto ajeno dentro de un contenedor suyo sigue dentro, con su pose, el contenedor sigue en pie y el reset sale `parcial` con su motivo; conteos antes y después | ✓ |
| A4 | Recargar: guardar, cerrar, cargar y aplicar repite los conteos y las posiciones (< 0,5 m); sin cambios, el documento guardado conserva el hash | Test E2E de ida y vuelta | ✓ |
| A5 | Deshacer y rehacer del documento como transacciones con nombre: deshacer 20 operaciones devuelve el hash inicial y rehacerlas, el final | Test del backend | ✓ |
| A6 | Presupuestos con tope duro: una escena que lo excede se rechaza antes de llegar al juego y la web muestra el uso frente al tope | Fixture negativa; los topes salen de medir E5 | [verify] |

### B — Rodaje: cámaras y tomas (M1)

> **Intent**: planos repetibles y limpios, sin HUD, con movimientos de cámara suaves dirigidos desde la web.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| B1 | La pose sale de una cámara libre mínima dentro del juego (mover, mirar y velocidad; sin cámara editorial completa). Guardar esa pose y volver a ella: error < 0,05 m y < 0,5° | Lectura de la cámara en el cliente | [verify] |
| B2 | Camino de 3 claves en 6 s: posiciones muestreadas a < 0,5 m de las esperadas; termina entre 6,0 y 6,3 s; pose final igual a la última clave (< 0,05 m, < 0,5°); sin saltos: ningún paso entre frames consecutivos supera 3 veces la mediana | Muestreo de la pose en el cliente | ✓ |
| B3 | Enfoque por cámara y por clave: con el actor a 2 m y el fondo a 50 m, el desenfoque del fondo baja al menos un 30 % la varianza del laplaciano frente a sin desenfoque | Captura y medida sobre un recorte del fondo | ✓ |
| B4 | Sin HUD durante toda la toma | Estado del HUD leído en el cliente y capturas sin barra rápida | ✓ |
| B5 | Una toma arranca cámara y actores a la vez y se puede parar, desde la web o con una tecla dentro del juego: parar devuelve el control en < 1 s y deja la escena coherente. "A la vez" quiere decir que cámara y actores reciben su orden en el mismo tick del servidor; el desfase real de cada actor se mide, se muestra en la web y varía ≤ 100 ms entre las tomas de B6 | Test en partida con parada a mitad desde la web y con la tecla; desfase de cada actor medido en cada toma | [verify] |
| B6 | Repetibilidad: 3 tomas con reset entre ellas dan los mismos conteos, el mismo personaje en cada actor, actores en su marca (< 1,5 m), vestuario idéntico y camino a < 0,5 m en los mismos instantes | Test en partida con las 3 tomas; infectados y animales se cuentan en un checkpoint al crearlos y no se les exige repetir trayectoria | ✓ |
| B7 | Cada toma arranca con la hora y el clima del documento (hora leída ±1 min; cada valor de clima leído a ±0,01 del pedido), y con `nieve` si el documento la trae (leída a ±0,01 de `GetSnowfall().GetActual()`; si no la trae, la nevada del servidor no cambia) | Lectura en servidor al empezar la toma, del valor actual del clima y no del previsto | [verify] |

### C — Actores NPC (M1 con Expansion, M2 con IA propia)

> **Intent**: un creador solo tiene reparto: con una cuenta de Steam hay un solo cliente, así que el resto de actores son NPC que se visten, van a su marca y actúan. Cambiar de motor de IA no cambia las escenas guardadas.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| C1 | Personaje y vestuario: el actor es el personaje del preset (la misma clase de superviviente cada vez que se aplica) y su equipo leído es el del preset (mismo multiconjunto de clases) | Lectura en servidor | [verify] |
| C2 | Ir a marca: llega a < 1,5 m y se queda quieto (< 0,5 m en 10 s) | Lectura de posición en servidor | [verify] |
| C3 | Gesto: se observa que empieza y termina; si no puede, el estado es rechazado o agotado, nunca terminado | Estado observado del gesto, con fixture negativa (actor en combate) | [verify] |
| C4 | El documento usa un vocabulario propio de comportamiento (HOLD, ONCE, LOOP, ROAM; HOLD es quieto observable y ROAM es deambular sin salir de un radio de su posición inicial, que fija el spike de Expansion): la misma escena da C1-C3 con Expansion (M1) y con la IA propia (M2) | La misma fixture contra los dos motores | [verify] |
| C5 | Sin Expansion cargado en M1, una escena con actores se rechaza entera (`expansion_unavailable`) antes de aplicar nada | Fixture negativa | [verify] |
| C6 | M2: sin Expansion, la IA propia cumple C1-C3 y recorre por navmesh una ruta con tiempos entre marcas (trazada o grabada del pase del creador) de forma repetible: en 3 tomas con reset pasa por sus puntos de control a < 1 m. Puerta: los probes de locomoción de supervivientes de servidor (ficha 15) y de ruta (ficha 14) pasan antes de construirla; si fallan, M2 se replantea en un Grill | Test en partida `[verify]`: la locomoción de supervivientes de servidor no está probada | ❓ |

### D — Web e interfaz (M1)

> **Intent**: intuitiva y personalizable; el creador nunca edita JSON y siempre sabe qué está aplicado de verdad.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| D1 | El flujo completo (preparar, aplicar, rodar, resetear, recargar) se hace desde el navegador sin editar JSON | Test E2E (Playwright) que no abre ningún editor de JSON | ✓ |
| D2 | Cada operación muestra su estado observado (pendiente, ejecutando, aplicado, observado, fallido, parcial) y la edad del dato; nada pendiente aparece como hecho | Test con el bridge desconectado: la operación queda pendiente o fallida, nunca aplicada | [verify] |
| D3 | Layout personalizable: paneles movibles, guardados por usuario y restaurados al recargar la página | Test E2E | ✓ |
| D4 | Las acciones principales (colocar, aplicar, toma, parar) tienen atajo reasignable y alternativa al arrastre | Test E2E solo con teclado | [verify] |
| D5 | Mapa 2D de Chernarus con imagen propia (sin teselas de iZurvive ni xam.nu); colocar por clic con ajuste al suelo | Revisión de licencias de la imagen; el punto de contacto de la plantilla colocada queda a < 0,2 m del terreno (puentes y tejados, fuera de M1) | [verify] |

### E — Local y robusto (M1)

> **Intent**: todo corre en el PC del creador sin abrir la administración del servidor a nadie, y lo que se pide al juego llega rápido y comprobado.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| E1 | Bridge y API solo en 127.0.0.1 y con credencial; credencial inválida, sesión equivocada o conexión perdida no ejecutan órdenes | Fixtures negativas | ✓ |
| E2 | Latencia web → juego → confirmación con p95 < 1 s en local (N = 100) | Medida del navegador a la confirmación observada en el juego, con una mezcla fija de 100 operaciones cortas (25 lecturas del servidor, 25 consultas de suelo, 25 cambios de pose de la cámara y 25 cambios de ambiente); los timeouts cuentan | [verify] |
| E3 | Todo A-D funciona con el MCP apagado y sin LLM | Test E2E sin el proceso MCP | [verify] |
| E4 | A-D pasan en DayZServer retail, no solo en DayZDiag | Mismo test en las dos builds | [verify] |
| E5 | FPS de servidor por encima del umbral con el presupuesto máximo. La métrica se fija antes de medir: FPS medio del servidor por ventana de 60 s, con suelo provisional > 35 | Medida en servidor; el umbral definitivo y los topes de A6 salen de aquí | ✓ |

### F — Standalone y licencias (M2)

> **Intent**: el producto final se puede distribuir, y la app se puede vender, sin incumplir ninguna licencia.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| F1 | Expediente de licencias por componente; el núcleo no contiene código copiado de Expansion, COT, VPP, DayZ Editor ni de los scripts de BI | Auditoría de licencias y de procedencia del código | ❓ |
| F2 | El producto final pasa A-E sin Expansion ni otros mods de terceros | Test con solo los mods propios | ❓ |
| F3 | El mod se publica gratis y la app con su backend se instala aparte; Bohemia ha confirmado el modelo antes de cobrar `[intent: el EULA de DayZ Tools impide explotar comercialmente lo creado con ellas]` | Confirmación escrita de Bohemia archivada | ❓ |
| F4 | Instalación pública: un ZIP trae app, web y mod; el lanzador detecta DayZ y DayZ Server, prepara su carpeta sin tocar ninguna instalación, dice qué falta y cómo se arregla, y arranca con un clic, también con dayz-mcp abierto | Instalación desde cero en un PC sin el repo y primera escena aplicada en partida | [verify] |
| F5 | Distribución: mod firmado en Steam Workshop y app en GitHub Releases, bajo MIT, con los avisos de terceros | Firma comprobada con `verifySignatures=2`; ZIP reproducible con su sha256 | ⏳ |

### G — Mapas (M2)

> **Intent**: cargar distintos mapas, sabiendo que en DayZ cambiar de mapa reinicia la sesión.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| G1 | Cambiar de mapa desde la web avisa del reinicio, arranca la misión correcta y aplica la escena del mapa nuevo | Test en partida con dos mapas instalados `[verify]` | ❓ |

### H — IA opcional y MCP (M3)

> **Intent**: una IA puede proponer y coordinar escenas, pero nunca ejecuta sin aprobación humana y el producto no depende de ella.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| H1 | Fachada MCP sobre la misma API (validar, planificar, enviar, aplicar, estado); aplicar exige aprobación en la web ligada al hash del plan, o el permiso de sesión de I6 | Fixture negativa: una propuesta sin aprobar no llega al juego | ✓ |
| H2 | Primera IA útil: "prepara una escena con dos supervivientes y una cámara al amanecer" produce un borrador válido y editable, sin ejecutarlo | Test con el borrador validado por A1 | ❓ |

### I — Co-edición en vivo persona + IA (M1, decidido el 2026-11-10)

> **Intent**: la persona y la IA trabajan a la vez sobre la misma escena y cada una ve al momento lo que hace la otra, sin que la IA pise lo humano ni ejecute en el juego. Diseño: `plans/2026-11-10-coedicion-ia-plan.md`.

| # | Criterio | Cómo se verifica | Estado |
|---|----------|------------------|--------|
| I1 | Los cambios de los dos autores llegan a todos los clientes en el mismo orden y con el mismo hash; del envío al evento en el otro cliente, p95 < 200 ms en local | 100 operaciones cruzadas; negativa: un cliente que pinta lo que mandó y no lo que llegó acaba con otro hash (CO-1) | ✓ |
| I2 | La IA nunca pisa un cambio humano: conflicto por campo y entidad en uso por la persona → rechazo con el valor actual | Fixtures `conflict` y `busy_human` con 0 cambios (CO-2, CO-3) | ✓ |
| I3 | Deshacer por autor y «Deshacer tanda» de la IA, sin pérdida silenciosa de lo retocado después | CO-4 positiva y negativa | ✓ |
| I4 | Sin el permiso de I6, la credencial de la IA no puede aplicar, rodar, parar ni quitar del juego; «Pausar IA» corta al momento; con la toma armada no edita nadie | 403 y 0 órdenes en el bridge; `take_locked` (CO-5, CO-7, CO-8) | ✓ |
| I5 | Reconexión sin estado parcial: se repite lo que falta o llega una instantánea con aviso | Corte corto y corte más largo que el registro (CO-6) | ✓ |
| I6 | Permiso por sesión (1.0): apagado por defecto. La persona puede activar en la web «la IA puede aplicar y rodar» para esa sesión y cortarlo al momento; al reiniciar el backend vuelve a estar apagado, y la IA no puede activárselo | Apagado, I4 se cumple; activado, aplica; cortado, 403 y 0 órdenes nuevas; con ai_key, activar da 403 | ✓ |

## Fuera de alcance (explícito) — R25

- Replay completo con cámara libre a posteriori: es otro proyecto.
- Grabar vídeo dentro del producto: se graba con OBS u otra herramienta.
- Cambiar de mapa sin reiniciar la sesión, y editar el terreno.
- Animaciones propias o arbitrarias: solo el catálogo vanilla de gestos (un solo mod de animaciones a la vez).
- NPC conversacionales con LLM persistente.
- IA autónoma de actores (combate, decisiones propias) en M2: M2 se queda en la marioneta de ruta; la IA autónoma se reabre después con un Grill.
- Servidor alojado multiusuario, control de audiencia y streamers.
- Varios directores editando a la vez.
- Viewport 3D en la web.
- Monetizar servidores o dar ventajas de gameplay.
- Eventos y roleplay (patrullas exportables al JSON de Expansion, edición invisible a jugadores): fuera de esta versión; se reabre con un Grill Modo A.

## Referencia de paridad (PREREQUISITO si existe referente) — LL-030

- Referencia:
  - **Cámara de cine:** las cámaras cinematográficas de COT (CC BY-SA 4.0), VPPAdminTools y PCT (solo cliente) son referentes de funciones, no de paridad medida. El estudio S-cot compara sus funciones con B1-B5, sin partida, y de ahí salen ideas para F4 y F6. B1-B3 se aprueban con los números de Sandbox (cambio del 2026-11-15).
  - **Editor de escena:** Eden de Arma 3 y DayZ Editor, más la tabla "se da por hecho" del research (consolidado §2).
  - **NPC:** Expansion AI, que además es el motor de M1.
  - **Bridge:** dayz-mcp (bridge pull, lease, allowlist en la entrada, deadman con TTL, verbos medidos).
- Anatomía extraída:
  - Cámara (COT, VPP y PCT): waypoints con posición, orientación y FOV; duración o velocidad por tramo; easing; Catmull-Rom; shake; rutas guardadas en JSON; reproducir y parar; DOF (PCT: focal 8-400 mm y apertura). La matriz completa, con una cita por fila, sale del estudio S-cot; no se mide en partida.
  - Editor (Eden y §2): catálogo buscable, selección múltiple, mover y rotar con rejilla y ajuste al suelo, plantillas que guardan atributos e inventario, deshacer como transacciones, hora y clima en vivo, presupuestos con tope duro, probar y volver al estado inicial, guardar, versionar y exportar, espacio de trabajo personalizable. Medible en A y D.
  - NPC (Expansion): facciones, 12 formaciones, waypoints con comportamiento, loadouts en JSON y emotes que esperan a la FSM. Rendimiento: FPS de servidor > 60 máx. y > 35 medio; más de 30 IA degradan. Medible en C y E5.
  - Bridge (dayz-mcp): error de posición 0,0313 m frente a una marca independiente (umbral < 0,5 m); /poll retenido 600 ms con 4741 ticks en vuelo. Base de A2 y E2.
- Estado de extracción: hecha a nivel de funciones el 2026-10-23 (research §2 y anexos B y C). **Pendiente y gate de arranque:** verificar la API de Expansion en la versión fijada (spike S3). La medida en partida de la cámara de COT (B2) se retiró el 2026-11-15 (ver el Changelog). Se puede hacer ya: no necesita que Sandbox exista.

## Changelog de alcance

- 2026-10-23 — alcance inicial propuesto tras el research fase 0 y las decisiones de Guillermo (cine/machinima prioritario, local, uso comercial, Expansion en M1 con IA propia como meta, Chernarus). **Pendiente de confirmar en el Grill Modo A.**
- 2026-10-24 — **confirmado con Guillermo** sin cambios (tarjeta del Grill Modo A, opción "Ciérralo así"), con sus tres supuestos: uso propio sin instalador, grabación con OBS fuera del producto y eventos/RP fuera de esta versión.
- 2026-10-26 — **Grill Modo B del plan de M1** con Guillermo (tarjeta "Ciérralo así"; preguntas y porqués en `plans/2026-10-24-m1-cine-v1.md` §5 y §6). No entra ni sale ningún criterio. Cambian estos textos: B1 dice de dónde sale la pose, una cámara libre mínima dentro del juego (Q2); B6 y C1 piden el mismo personaje en cada toma (Q3); B5 define "a la vez" (Q4); B3 se mide con la profundidad de campo activada y sale de M1 si ni así desenfoca (Q5); y A2, B6, B7, C4, D5, E2 y E5 aclaran cómo se miden (Q9).
- 2026-10-27 — **C6 reorientado a "marioneta de ruta"** con el visto bueno de Guillermo en el hilo del council post-v1 (`backlog-post-v1.md`, T17; votos en `reviews/2026-10-27-council-post-v1/`). Cambian el texto de M2 y C6: la IA propia de M2 es una ruta con tiempos repetible (trazada o grabada del pase del creador), con los probes de las fichas 14 y 15 como puerta; la IA autónoma pasa a Fuera de alcance. C4 no cambia: el vocabulario HOLD, ONCE, LOOP y ROAM debe dar lo mismo con los dos motores. No afecta a M1 ni a F0.
- 2026-11-05 — **Parada desde el juego** con el visto bueno de Guillermo (tarjeta del hilo de UI, punto abierto C-16 de `ui/2026-10-28-ui-m1-consolidado.md`). Entra en M1: B5 se puede parar también con una tecla del mod de cliente, con el mismo < 1 s y la escena coherente. Cambian el texto de B5 y, en el plan v2, #33, F5, S-toma y la fila B5 de §4. No sale ningún criterio.
- 2026-11-14 — **A3: el reset deja el contenedor propio que guarda algo ajeno**, decisión de Guillermo al preparar F0.3 (pregunta: «if something of yours is inside a Sandbox container, does the reset take it out to the ground or leave the container?»; respuesta: «Leave the container»). El reset nunca mueve lo ajeno: ese contenedor no se borra, lo ajeno conserva su clase, pose e inventario y la operación termina `parcial` con su motivo. Sustituye la extracción al suelo de #10 del plan v2, que chocaba con conservar la pose (hallazgo H11 de la revisión de Sol del brief de F0.3). Cambian el texto de A3 y, en el plan v2, #10 y la fila A3 de §4. No entra ni sale ningún criterio.
- 2026-11-15 — **S-cot pasa a ser un estudio de funciones, sin partida**, por decisión de Guillermo al preparar F0.3. Eligió «Sin partida, coger ideas (Recomendado)» y preguntó: «aparte de COT no puedes usar VPP?». COT y PCT dejan de ser referentes medidos en partida, y B1-B3 no exigen paridad en el juego: se aprueban con los números de Sandbox. COT, VPPAdminTools y PCT pasan a ser una fuente de ideas. Un estudio compara sus funciones de cámara con B1-B5, con una cita por fila y sin copiar código, y propone qué adoptar y en qué fase (F4, F6 o backlog). Cambian el texto de B2 (sale la prueba contra COT) y la referencia de paridad de la cámara. En el plan v2 cambian la fila de S-cot, la dependencia de F4 (ahora solo F1 y S-cam), la fila B2 de §4, Q8, la trazabilidad de CX-10 y GK-06 y la lista de lo pendiente de verificar. No entra ni sale ningún criterio.
- 2026-12-02 — **B7 gana `nieve` opcional**, decisión de Guillermo (tarjeta del hilo del tráiler de NexoBases: «Mantenerla opcional»). El tráiler es el primer rodaje de uso real de M1; la nieve del suelo la pone el mapa de Chernarus de invierno y `nieve` regula la nevada por plano. Omitida, el Studio no toca la nevada. Esquema: `ambiente.nieve` opcional en [0, 1]. Decorado, actuación, segunda cuenta, captura y montaje siguen fuera del producto. Consolidado y revisión en `trailer-council/` (project files).
- 2026-12-24 — **1.0 pública**, decisiones de Guillermo al preparar la release: licencia MIT para todo el repo (sustituye a PolyForm Noncommercial); el mod se publica firmado en Steam Workshop y la app con instalador en GitHub Releases (entran F4 y F5); la IA puede aplicar y rodar solo con un permiso que la persona activa por sesión (entra I6 y cambia H1; I4 sigue siendo lo que pasa por defecto). Los actores NPC siguen necesitando Expansion AI en 1.0. Nada de esto está hecho por estar escrito aquí: lo dice la columna Estado.
- 2026-12-26 — **Repaso de estados para la 1.0.** No entra ni sale ningún criterio. I6 pasa a ✓, F4 a [verify] y F5 a ⏳. La copia `DayZSandbox_dev/product-spec.md` tenía todos los estados sin marcar y se iguala a esta.
- 2026-12-27 — **B3 pierde el aviso de la web**, decisión de Guillermo («Sí, quítalo»). El criterio pedía avisar si la profundidad de campo estaba apagada, pero el menú de DayZ no permite apagarla y, medido en retail, el fondo se desenfoca igual en Baja, Media y Alta. Sale también la cláusula que sacaba B3 de M1 si el juego no desenfocaba. No cambia el límite del 30 %.
