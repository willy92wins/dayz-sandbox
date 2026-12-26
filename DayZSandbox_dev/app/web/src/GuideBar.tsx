import { useEffect, useRef } from 'react';
import { tr } from './i18n';
import { applyAndPrepareTake, fetchTakeLive, goTake, repeatTake, switchStudioMode, takeControls, useStudioStore } from './store';
import { fmt1 } from './panels/CamerasPanel';
import { takeErrorText, takeEstadoText } from './panels/TakesPanel';

// La escena que deja el lanzador la primera vez (fixtures/primera-escena.json).
export const FIRST_SCENE_ID = 'd-f1257000';

/** Guía de la primera toma: cuatro pasos y, en cada momento, un solo botón. */
export function GuideBar({ onClose }: { onClose: () => void }) {
  const st = useStudioStore();
  const { camera, canPrepare, canGo, canRepeat, stopping } = takeControls(st);
  const take = st.takeLive?.take ?? null;

  // En Rodaje ya lo lee App; la guía también lo necesita en Escena.
  useEffect(() => {
    if (st.mode === 'rodaje') return;
    void fetchTakeLive();
    const timer = window.setInterval(fetchTakeLive, 1000);
    return () => window.clearInterval(timer);
  }, [st.mode]);

  // Al cargar el mundo el juego se para unos segundos y se pierde la conexión: se reintenta solo, una vez.
  const retry = useRef(false);
  const lostTake = take?.state === 'fallida' && take.reason === 'conexion_perdida' ? take.take_id : null;
  const cameraId = camera?.id;
  useEffect(() => {
    if (!lostTake || !cameraId || !canPrepare || !retry.current) return;
    retry.current = false;
    void applyAndPrepareTake(cameraId);
  }, [lostTake, cameraId, canPrepare]);

  const busy = st.applying || !!st.takeApplyOpId || take?.state === 'preparando' || stopping || st.repeatingTake;
  let step = 1;
  let text = tr('Espera a que tu juego entre en el servidor local. La primera vez puede tardar unos minutos.');
  let action: { label: string; enabled: boolean; run: () => void } | null = null;

  if (st.takeLive?.in_world !== true) {
    // Sin juego no hay nada que pulsar todavía.
  } else if (busy) {
    step = 2;
    text = tr('Preparando la escena en tu juego…');
  } else if (take?.state === 'rodando') {
    step = 3;
    text = tr('Rodando: mira la ventana del juego. {0} / {1} s', fmt1(take.t_ms / 1000), fmt1(take.dur_ms / 1000));
  } else if (take?.state === 'armada') {
    step = 3;
    text = tr('Todo listo. Pulsa Rodar y mira la ventana del juego: la cámara se mueve sola.');
    action = { label: tr('Rodar'), enabled: canGo, run: () => void goTake(take.take_id) };
  } else if (take?.state === 'terminada' && take.rev === st.docInfo?.rev && !st.takeError) {
    step = 4;
    text = tr('Ya tienes tu primera toma. Repítela igual, o cambia algo en la escena y vuelve a prepararla aquí. El estudio no graba vídeo: usa tu programa de siempre sobre la ventana del juego.');
    action = { label: tr('Repetir toma'), enabled: canRepeat, run: () => void repeatTake(take.cam_id) };
  } else if (!camera) {
    step = 2;
    text = tr('Crea una cámara con un camino para rodar.');
  } else {
    step = 2;
    text = tr('Pone la escena en tu juego y prepara la cámara «{0}».', camera.name);
    if (st.applyError?.code === 'catalog_pending') {
      text = tr('El juego todavía está cargando. Vuelve a probar en unos segundos.');
    } else if (st.takeError) {
      text = takeErrorText(st.takeError);
    } else if (take?.state === 'fallida' || take?.state === 'parada') {
      text = takeEstadoText(null, st.takeLive, st.doc?.cameras ?? []);
    }
    action = {
      label: tr('Aplicar y preparar'),
      enabled: canPrepare,
      run: () => {
        switchStudioMode('rodaje'); // ahí se ve cada comprobación
        retry.current = true;
        void applyAndPrepareTake(camera.id);
      },
    };
  }

  const steps = [tr('Entra al juego'), tr('Prepara la escena'), tr('Rueda'), tr('Hecho')];
  return (
    <section className="guide-bar" aria-label={tr('Guía: tu primera toma')} data-guide-step={step}>
      <ol>
        {steps.map((name, i) => (
          <li key={name} aria-current={i + 1 === step ? 'step' : undefined} data-done={i + 1 < step || step === 4}>
            {name}
          </li>
        ))}
      </ol>
      <p role="status">{text}</p>
      {action ? (
        <button type="button" className="btn sm primary" id="guide-action" disabled={!action.enabled} onClick={action.run}>
          {action.label}
        </button>
      ) : null}
      <button type="button" className="btn sm" id="guide-close" onClick={onClose}>
        {tr('Cerrar la guía')}
      </button>
    </section>
  );
}
