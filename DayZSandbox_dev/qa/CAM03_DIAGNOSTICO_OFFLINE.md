# CAM-03: diagnóstico de un frame largo

Apoyo para [#55](https://github.com/willy92wins/dayz-sandbox/issues/55), no un cambio del criterio. Este diagnóstico usa únicamente datos sintéticos. No demuestra qué pasa en DayZ ni si un tirón resulta aceptable en el tráiler.

En `s_cam_eval.py`, la pose de motor de la fila `i` corresponde a la orden de la fila `i-1`. Para comparar las poses de motor de `i-1` e `i`, hay que restar las referencias a los tiempos de las órdenes `i-2` e `i-1`. La fila 0 precede al recorrido; el diagnóstico solo compara pares cuyos dos extremos serían admitidos por el bucle de pose del evaluador. No cambia qué filas usa el cálculo histórico del mayor paso entre poses.

Tres datos deben mantenerse separados:

- **Paso histórico:** mayor distancia observada entre filas consecutivas, incluidas las que usa el evaluador actual fuera de la ventana.
- **Trayectoria:** vector de avance observado menos vector de avance de referencia. Se usa una diferencia, no una división, para que también tenga sentido cuando la referencia se para o invierte.
- **Cadencia:** mayor intervalo de reloj entre capturas, solo si se midió por separado. El tiempo acumulado del recorrido puede estar recortado y no sustituye al reloj real. Si no hay datos de reloj, la cadencia es desconocida.

Con tiempos ordenados `[0,10,20,60,70,80]` y posiciones de motor `[0,0,10,20,60,70]` el recorrido lineal se sigue bien: la diferencia alineada es cero. Dividir cada paso por el intervalo de su fila de llegada da `[1,.25,4,1]`, aunque la comparación de distancias alineadas es perfecta. Ello no borra el tirón de 40 ms cuando consta en los datos de reloj.

Ejecutar desde la raíz con `python DayZSandbox_dev/qa/s_cam03_offline_diagnostics.py`. El comando solo imprime un informe de controles sintéticos: ritmo fijo, frame largo, salto de posición, pausa con filas de fuera de ventana, deriva al detenerse y reloj no medido. En la pausa el reloj del recorrido sigue avanzando, pero dos posiciones de referencia seguidas son iguales. Los controles no son trazas completas del juego. No cambia CAM-03 o CAM-10 ni recomienda un criterio de aceptación. Esa decisión queda para el Auditor.
