# Escenas con muchos actores y marcas repetibles (29-dic-2026)

Portátil (RTX 3070 Ti), DayZ normal con servidor dedicado, Expansion y cliente a la vista. Actores vestidos, la mitad andando 8 m hasta su marca. Una sola partida con el mod final, sin volcados.

| Actores | Aplicar | Toma 1 | Repetir | Toma 2 | Servidor, peor segundo | Cliente, media | Cliente, peor segundo |
|---|---|---|---|---|---|---|---|
| 32 | 8,5 s | pasa | pasa | un actor se movió más de 5 cm entre preparar y empezar | 549 FPS | 60 FPS | 60 FPS |
| 48 | 9,9 s | pasa | pasa | pasa | 501 FPS | 56 FPS | 49 FPS |
| 64 | 13,1 s | pasa | pasa | pasa | 225 FPS | 57-60 FPS | 50 FPS |

En las seis tomas todos los actores llegan a menos de 1,5 m de su marca y arrancan como mucho 167 ms después de la cámara. La cifra que se anuncia es 64: más no se ha probado.

## El actor acaba igual en cada toma

Escena del tráiler, seis tomas seguidas: Mirek acaba en (6186,984, 7637,975) con rumbo 83,205° en las seis, con 1 mm de diferencia como mucho.

Con muchos actores, el rumbo final queda a 1° del de llegada, salvo un mismo actor (el nº 27) que en tres de las seis tomas acabó girado entre 52° y 75°, a unos 0,3 m de su sitio. No se ha comprobado la causa.

Antes de este cambio, en la misma escena:

- el actor quedaba girado distinto en cada toma;
- Expansion lo dormía en cada vuelta y no llegaba: avanzaba unos 5 m de 25;
- sin dormirlo, echaba a andar al aplicar la escena y «Repetir» daba por mala la vuelta.
