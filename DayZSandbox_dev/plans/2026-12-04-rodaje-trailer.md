# Rodaje del tráiler NexoBases con el Studio (v0.1)

2026-12-04. Lo que se puede preparar sin partida. Las herramientas están en main (#43, #44 y #46): ambiente con nieve, cámara libre con marcas de pose, desenfoque medido, GO sincronizado y burbuja de red. Las partidas del rodaje van en cola detrás de M1, en Willy. Plan y A/B: el doc «Trailer NexoBases con DayZ Studio».

## 1. Documentos de escena

Tres documentos en `fixtures/trailer/`, válidos con el catálogo M1 (`app/tests/test_trailer_docs.py`). Se agrupan por ambiente, porque el ambiente es del documento:

| Documento | Planos | Ambiente |
| --- | --- | --- |
| `trailer-a-aereos.json` | 01, 02, 03 | 15-dic 10:30, nubes 0,6, niebla 0,1, viento 4 m/s, nieve 0,6 |
| `trailer-b-base-dia.json` | 04-09 | 15-dic 13:00, igual con nieve 0,2 |
| `trailer-c-noche.json` | 10 | 15-dic 22:30, nubes 0,3, viento 2 m/s, nieve 0,2 |

Las claves son un primer encuadre, no el definitivo:

- Stary Sobor sale de la fixture probada en partida. Krasnostav, NWAF, Tisy y Kamensk son coordenadas aproximadas de memoria.
- La base es una marca provisional en (6400, 7800), a fijar donde se construya.
- `y` es la altura sobre el terreno en la `x, z` de la clave (F4 D1). El cabeceo se calculó suponiendo el blanco a la misma cota.
- En el ensayo, cada cámara se reencuadra con la cámara libre: «Marcar pose» y «Añadir a la cámara seleccionada». Las duraciones y el número de claves se quedan.

Cada camino lleva alrededor de 1 s de margen a cada lado para el montaje.

## 2. Plano a plano

| Plano | Doc · cámara | Toma | Quién actúa |
| --- | --- | --- | --- |
| 01 Aéreo hacia pueblo nevado | A · cam-01, 3 claves, 7 s | Una, nieve cayendo | Nadie |
| 02 Órbita Krasnostav + NWAF | A · cam-02 (7 claves, 6 s) y cam-03 (2 claves, 4 s) | Una por cámara | Nadie |
| 03 Rasante Tisy + Kamensk | A · cam-04 (4 claves) y cam-05 (3 claves) | Una por cámara; vigilar que no corte la ladera | Nadie |
| 04 Bandera T1/T2/T3 | B · cam-01, 1 clave, contrapicado | Tres, mismo encuadre; cambia la bandera | Nadie (banderas puestas a mano) |
| 05 Constructor | B · cam-02 por detrás, 5 claves | NPC `act-01` (ONCE por 4 marcas) + dos recogidas con persona | NPC y persona |
| 06 Obra | B · cam-03, 1 clave fija | Tres fases, misma pose; primeros planos de herramienta a mano | Persona |
| 07 Puerta, alejarse y subir | B · cam-04, 3 claves, 7 s | Una | Nadie |
| 08 Cajas T1-T3 | B · cam-05, travelling lateral 8 s | Una; el inventario se graba en el cliente de la persona | Persona |
| 09 Gunracks | B · cam-06, 1 clave frontal | Tres; la mano coge el rifle en la T3 | Persona |
| 10 Noche, saco y hoguera | C · cam-01, 1 clave fija | Una; fundido y reaparición | Persona |
| 11 Logo | — | Montaje | — |

Plano 05: el NPC hace de constructor en el plano de espaldas, y una persona en las dos recogidas (decisión por defecto; Guillermo la puede cambiar al verlo). El NPC lleva el vestuario `civil` hasta que el catálogo tenga la mochila de construcción. La cámara sigue las marcas a unos 2 m/s, a ajustar con el paso real del NPC en el ensayo.

## 3. Servidor del rodaje

- DayZDiag en Willy, `chernarusplus`, con el mapa de invierno (Workshop 3303988563, copia en `E:\DayZ-Preserve\earlywinter-3303988563`) y `cfgweather.xml` con `enable="0"`.
- `serverDZ.cfg` con `networkRangeFar = 6000;` y `networkRangeDistantEffect = 6000;` para los aéreos (S-burbuja H2). Antes de rodar, una medida de CPU y FPS del servidor con esos rangos.
- Mod del Studio y adaptador de Expansion (plano 05). Si llegan los ficheros de NexoBases, también su modset y su mapeado.
- Repetir en retail el ambiente y FC1 si DayZDiag pasa (riesgo N6 de la tanda).

## 4. Orden de la sesión

1. **Ensayo** (sin grabar): cargar los documentos A, B y C, reencuadrar cada cámara con la cámara libre y guardar. Medir el paso del NPC del 05.
2. **Aéreos**: documento A, «Llevar el ambiente al juego», tomas 01, 02 y 03.
3. **Base de día**: documento B, tomas 04 (tres niveles de bandera), 05, 07, 08 y 09. La fase de obra del 06 se graba cuando esté construida.
4. **Noche**: documento C, toma 10.

## 5. Lo que falta y de quién

- **Guillermo**:
  - Los ficheros del servidor NexoBases (modset y mapeado). Sin ellos se rueda con objetos vanilla de sustituto.
  - Una persona o una segunda cuenta de Steam para 05 (las recogidas), 06, 08, 09 y 10.
  - IP, Discord y fecha de apertura para el 11.
- **Base construida**: la bandera en tres niveles, las cajas, los gunracks y la obra en tres fases. Se construye a mano en el servidor local, porque el reset del Studio no toca la base (A3).
- **Catálogo del modset** (T6/T7): cuando lleguen los ficheros. Va a DeepSeek en la GB10 contra pruebas congeladas.
