# Protección de quien dirige fuera de la toma (27-12-2026)

Mod del commit `211c79c`, DayZ normal (servidor y cliente), en el portátil de pruebas. Una sonda aparte, que no se
publica, crea tres infectados a 2,5 m de quien dirige y anota cada 0,5 s si admite daño, su vida, si sangra y cuántos
infectados están en alerta o atacando. El corte se hace congelando `server.py`, sin tocar el mod.

| Fase | Admite daño | Infectados en alerta | Vida | Sangra |
|---|---|---|---|---|
| Estudio conectado, 25 s | no | 0 de 3 | 100 → 100 | no |
| Control: visible para la IA, sin daño, 20 s | no | 3 de 3 | 100 → 100 | no |
| Estudio cortado | sí | 3 de 3 | 100 → 66 | sí |
| Estudio de vuelta, 20 s | no | 0 de 3 | 66 → 66 | sigue |

- La protección se retiró unos 5 s después del primer dato de la fase del corte y volvió sola al recuperar la conexión.
- Sin errores de script ni volcados.
- En una partida anterior del mismo día, con el mismo mod, la escena del tráiler se aplicó y la toma acabó `terminada`.
- No probado: otros daños (caídas, disparos, frío) ni más de una persona conectada.
