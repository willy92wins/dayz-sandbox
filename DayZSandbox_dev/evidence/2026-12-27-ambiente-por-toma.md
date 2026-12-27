# Hora y clima de cada toma, en el juego (27-12-2026)

DayZ normal (servidor y cliente) en el portátil de pruebas, escena del tráiler, `cam-02`. Cada toma cambia el
ambiente del documento, se prepara, se rueda y se lee el servidor al armarse y unos 3 s después de empezar.

## Antes del arreglo (`main` con la PR 92)

- 06:25 (dos veces), 17:45 y 23:30, con viento, lluvia y niebla al máximo en una: armadas y rodadas con lo pedido.
- 13:00 con cinco climas: las cinco `fallida` (`env`) a los 10 s. El mod aplicaba la orden, pero el backend devolvía 400
  a su lectura.
- Causa, leída en bruto en la segunda partida: tras poner las 13:00, `GetDate` devuelve `12, 60`. No pasa a las 00:00,
  06:00, 12:00 ni 20:00.

## Con el arreglo (el minuto 60 cuenta como la hora siguiente)

- 10 de 10 tomas armadas y `terminada`: 00:00, 06:00, 12:00, 20:00 y seis a las 13:00 (lluvia, seco, lluvia con pocas
  nubes, nieve 0,3, nieve 0 y la misma repetida). Al armarse, las diez leen lo pedido.
- Durante la toma, nueve siguen igual. **Una no:** con nubes 0,1 y lluvia 0,5, la lluvia había bajado a 0,364.
  Hipótesis: el motor retira la lluvia cuando hay pocas nubes; el mod fija ese umbral para la nieve, no para la lluvia.
- Sin errores de script ni volcados. Lo visto en pantalla no se revisó: solo la lectura del servidor.

## Lluvia con pocas nubes (tercera partida)

El mod fija ahora `SetRainThresholds(0, 1, 30)`, como ya hacía con la nieve. Cuatro tomas `terminada`; la lluvia se lee
ocho veces, entre 28 y 63 s después de pedir la toma:

| Nubes | Lluvia pedida | Lluvia leída, las ocho veces |
|---|---|---|
| 0,1 | 0,5 | 0,5 (antes caía a 0,364) |
| 0 | 0,3 | 0,3 |
| 0,9 | 0,8 | 0,8 |
| 0,1 | 0 | 0 |

Sin errores de script ni volcados. Tampoco aquí se miró la imagen, solo la lectura del servidor.
