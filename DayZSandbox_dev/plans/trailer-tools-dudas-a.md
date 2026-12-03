# Dudas lane A (ambiente + F4 parte 2)

- Sensibilidad del ratón en modo libre: el brief no da grados por píxel. Usado `GetMouseState(MouseState.X/Y)` con factor `0.15`.
- Texto «Pose N marcada»: el brief no da layout ni API. Se crea un `TextWidget` por `Workspace.CreateWidget` (sin fichero `.layout`, el árbol M1 no admite más archivos).
- Teclas `+` y `-` en `inputs.xml`: `kAdd` y `kSubtract`. El brief no nombra el identificador vanilla.
- Año de `e_date`: el brief solo acota mes/día/hora/minuto. El año no se acota.
- `ReadJson` de ambiente sin `GetWeather()`: se escribe ceros y `frozen` 0.
- D6 burbuja: H0, no se llama a `UpdateSpectatorPosition`.
