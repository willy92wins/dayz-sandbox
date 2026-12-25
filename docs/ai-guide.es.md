# Usar DayZ Sandbox con una IA

[In English](ai-guide.md)

Una IA puede trabajar en la misma escena que tú, en vivo, por MCP. Ves cada cambio cuando ocurre y, si tocáis lo mismo, se queda lo tuyo.

## Conectarla

1. Arranca el estudio una vez. Así se crea la clave de la IA, distinta de la tuya.
2. Abre `Connect AI.cmd`. Busca Claude Code y Codex y pregunta antes de añadir `dayz-sandbox` a cada uno. Para cualquier otro cliente MCP, muestra la configuración que hay que pegar.
3. Reinicia el cliente de IA si estaba abierto y deja el estudio en marcha mientras la usas.

Desde el repositorio: `python app/launcher/studio.py connect-ai`, en `DayZSandbox_dev/`. Con `--client claude` o `--client codex` no pregunta.

El registro guarda la ruta del `backend.json` del estudio, nunca una clave. Si mueves el estudio de carpeta, vuelve a abrir `Connect AI.cmd`. Para quitarlo:

```
claude mcp remove -s user dayz-sandbox
codex mcp remove dayz-sandbox
```

## Pruébala

> Monta un control de carretera al amanecer cerca de 6180, 7630: dos coches destrozados, una hoguera y dos supervivientes que se encuentran y se saludan. Añade un movimiento lento de cámara hacia ellos.

## Qué puede hacer

| | Siempre | Solo con tu permiso |
|---|---|---|
| Leer la escena, las clases permitidas y lo que dice el juego | sí | |
| Editar el borrador | sí | |
| Pedirte que lo apliques, con una tarjeta que apruebas tú | sí | |
| Aplicar la escena, quitarla y poner el tiempo | | sí |
| Mover la cámara; preparar, rodar, parar y repetir tomas | | sí |
| Darse permiso, reanudarse tras una pausa o leer tu perfil | nunca | nunca |

## El permiso de sesión

Está apagado cada vez que arranca el estudio. En la pestaña **IA**, pulsa **Permitir aplicar y rodar** y confírmalo. La barra de estado avisa de que la IA puede aplicar y rodar.

- **Quitar permiso** vale al momento: no entra ninguna orden nueva de la IA. La que el juego ya tenga se termina. Si hay una toma rodando, párala tú desde el panel de tomas o con la tecla del juego.
- **Pausar IA** bloquea las ediciones y las órdenes hasta que la reanudes. Al reanudarla recupera el permiso, si no se lo habías quitado.
- **Desconectar** anula la clave de la IA hasta reiniciar el estudio.
- Con una toma en curso, la IA solo puede rodarla o pararla.

La clave de la IA está en el `backend.json` de la carpeta de trabajo del estudio. El permiso limita lo que se puede hacer con esa clave. No es una barrera contra una IA a la que dejes leer tus ficheros o ejecutar comandos en tu PC, porque tu clave está en el mismo fichero.

## Junto a dayz-mcp

DayZ Sandbox dirige escenas. [dayz-mcp](https://github.com/willy92wins/dayz-mcp) arranca DayZ y prueba mods. Usan puertos distintos y se pueden registrar los dos, pero el juego que abre el estudio es del estudio: dayz-mcp no puede controlarlo.

## Si algo falla

| La IA dice | Qué hacer |
|---|---|
| `backend_unreachable` | Arranca el estudio. |
| `unauthorized` | La IA se desconectó. Reinicia el estudio. |
| `forbidden` | Le falta el permiso de sesión. |
| `ai_paused` | Reanúdala en la pestaña IA. |
| `take_locked` | Espera a que acabe la toma o párala. |
| `client_not_in_game`, `no_director` | Entra en el servidor con el juego que abrió el estudio. |
| `expansion_unavailable` | La escena lleva supervivientes y falta Expansion AI. |
