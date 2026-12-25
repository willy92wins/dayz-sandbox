import { useEffect } from 'react';
import { formatAgo } from '../coedit';
import { StatusStateIcon } from '../icons';
import { applyAndPrepareTake, prepareTake, takeControls, useStudioStore, watchEnvLive } from '../store';
import type { CheckResult, RepeatMotivo, TakeCheckAll, TakeLiveSnapshot, TakeLiveTake, TakeLiveState } from '../types';
import { motivosTexto, takeErrorText } from './TakesPanel';

const HEAD: Record<TakeLiveState, string> = {
  preparando: 'Leyendo el juego…', armada: 'Armada', rodando: 'Rodando', parando: 'Parando…',
  terminada: 'Terminada', parada: 'Parada', fallida: 'Fallida',
};
const BLOCKED = ['checks', 'cam_not_ready', 'scene_not_observed', 'doc_changed', 'no_director'];
const ICON = { ok: 'observado', bad: 'fallido', pending: 'pendiente', neutral: 'pendiente' };

function checkResult(
  take: TakeLiveTake | null,
  id: TakeCheckAll,
  reason: string | null,
  live: TakeLiveSnapshot | null
): CheckResult {
  if (id === 'scene' && (reason === 'scene_not_observed' || reason === 'doc_changed')) return 'bad';
  if (id === 'cam' && reason === 'cam_not_ready') return 'bad';
  // La lectura de ambiente existe aunque todavia no haya toma; las demas solo
  // valen para la toma que las produjo (sin take no se hereda la de la anterior).
  if (take || id === 'env') {
    const measured = live?.checks?.[id];
    if (measured) return measured;
  }
  if (!take) return 'pending';
  if (take.checks && id in take.checks) {
    const legacy = take.checks[id as keyof typeof take.checks];
    if (legacy) return legacy;
  }
  if (take.bad?.includes(id)) return 'bad';
  return 'pending';
}

interface CheckRow {
  id: string;
  title: string;
  result: CheckResult | 'neutral';
  text?: string;
  repair?: 'Aplicar y preparar' | 'Reaplicar y preparar' | 'Volver a preparar';
}

export function PreparationPanel() {
  const st = useStudioStore();
  useEffect(watchEnvLive, []);
  const { camera, canPrepare, stopping } = takeControls(st);
  const last = st.takeLive?.take ?? null;
  // Un rechazo del POST puede no crear una toma. No mezclarlo con la lectura anterior.
  // 'checks' es el rechazo del prepare por repetibilidad y el fallo de repeatTake.
  const rejected = st.takeError && ['no_director', 'scene_not_observed', 'doc_changed', 'checks'].includes(st.takeError.code)
    && (!last || ['terminada', 'parada', 'fallida'].includes(last.state));
  const take = rejected ? null : last;
  const reason = (rejected ? st.takeError?.code : take?.reason) ?? null;
  const lastNumber = Number(last?.take_id.match(/-(\d+)$/)?.[1] ?? 0);
  const number = Math.max(1, lastNumber + (rejected ? 1 : 0));
  let head = take ? HEAD[take.state] : 'Lista para preparar';
  if (rejected || (take?.state === 'fallida' && BLOCKED.includes(reason ?? ''))) head = 'No se puede armar';
  if (stopping) head = HEAD.parando;

  const inWorld = st.takeLive?.in_world;
  const match = st.envLive?.match;
  const differences = st.envLive?.diffs?.join(', ');
  const envDiffs = (st.takeLive?.checks_motivos?.env ?? []).join(', ') || differences;
  // Sin take (prepare rechazado) no se arrastran los motivos de la toma anterior.
  const wardrobeMotivos: RepeatMotivo[] = (take ? st.takeLive?.checks_motivos?.wardrobe : []) ?? [];
  const marksMotivos: RepeatMotivo[] = (take ? st.takeLive?.checks_motivos?.marks : []) ?? [];
  const sceneFix = reason === 'scene_not_observed' || reason === 'doc_changed';
  const camName = st.doc?.cameras.find((c) => c.id === take?.cam_id)?.name;
  const scene = checkResult(take, 'scene', reason, st.takeLive);
  const cam = checkResult(take, 'cam', reason, st.takeLive);
  const marks = checkResult(take, 'marks', reason, st.takeLive);
  const wardrobe = checkResult(take, 'wardrobe', reason, st.takeLive);
  const envCheck = checkResult(take, 'env', reason, st.takeLive);
  const director = checkResult(take, 'director', reason, st.takeLive);
  const connection = inWorld === true ? 'ok' : inWorld === false || reason === 'no_director' ? 'bad' : 'pending';
  const wardrobeText = wardrobe === 'ok' ? 'El vestuario coincide con el documento'
    : wardrobe === 'bad' ? `Vestuario distinto${wardrobeMotivos.length ? ': ' + motivosTexto(wardrobeMotivos) : ''}`
      : 'Pendiente de lectura de actores';
  const envText = envCheck === 'ok' ? 'Hora y clima coinciden con el documento'
    : envCheck === 'bad' ? `${envDiffs ? 'Diferencias: ' + envDiffs : 'No coinciden con el documento'}`
      : 'Pendiente de lectura de ambiente';
  const rows: CheckRow[] = [
    { id: 'scene', title: 'Escena aplicada y leída', result: scene,
      text: scene === 'bad' ? 'Aplica la escena del documento antes de rodar.' : undefined,
      repair: sceneFix ? 'Aplicar y preparar' : 'Reaplicar y preparar' },
    { id: 'in_world', title: 'Tu juego conectado', result: connection,
      text: connection === 'ok' ? 'Estás en el servidor local con el mod' : connection === 'bad'
        ? 'Tu juego no está en el servidor. Entra al servidor local con el mod cargado.' : undefined,
      repair: 'Volver a preparar' },
    { id: 'cam', title: 'Cámara cargada en tu juego', result: cam,
      text: cam === 'bad' ? 'Tu juego no confirmó la carga de la cámara.'
        : camName && cam === 'ok' ? `«${camName}» cargada` : undefined,
      repair: 'Volver a preparar' },
    { id: 'wardrobe', title: 'Vestuario leído', result: wardrobe, text: wardrobeText },
    { id: 'marks', title: 'Actores en su marca inicial', result: marks,
      text: marks === 'bad'
        ? `Hay actores fuera de su marca inicial.${marksMotivos.length ? ' ' + motivosTexto(marksMotivos) : ''}`
        : undefined,
      repair: 'Reaplicar y preparar' },
    { id: 'env', title: 'Hora y clima del documento', result: envCheck, text: envText },
    { id: 'director', title: 'Sin HUD y tu personaje protegido', result: director,
      text: director === 'ok' ? 'Barra rápida oculta y tu personaje sin daño durante la toma' : undefined,
      repair: 'Volver a preparar' },
  ];
  const failed = rows.filter((r) => r.result === 'bad');
  const rest = rows.filter((r) => r.result !== 'bad');
  const done = rows.filter((r) => r.result === 'ok' || r.result === 'bad').length;
  // Antes de la primera toma ya puede haber lectura de ambiente: no la tapa el texto vacío.
  const preTakeEmpty = !take && !rejected && envCheck === 'pending';
  const reading = take?.state === 'preparando' && !stopping;
  const summary = failed.length && !reading
    ? `${failed.length === 1 ? 'Falla 1' : 'Fallan ' + failed.length} de ${rows.length} comprobaciones`
    : `${reading ? 'Leyendo el juego: ' : ''}${done} de ${rows.length} comprobaciones`;

  function row(r: CheckRow) {
    return (
      <div key={r.id} className="prep-check" data-check={r.id} data-result={r.result}>
        <StatusStateIcon state={ICON[r.result]} />
        <div>
          <strong>{r.title}</strong>
          <small>{r.text ?? (r.result === 'ok' ? 'Comprobado' : r.result === 'bad' ? 'Falla' : 'Pendiente')}</small>
          {r.result === 'bad' && r.repair && (
            <button type="button" className="btn sm" disabled={!canPrepare} onClick={() => {
              if (!camera) return;
              if (r.repair === 'Volver a preparar') void prepareTake(camera.id);
              else void applyAndPrepareTake(camera.id);
            }}>{r.repair}</button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="panel" data-panel="preparacion">
      <div className="panel-header">
        <span>Preparación · Toma {String(number).padStart(2, '0')} · {head}</span>
        <button type="button" className="btn sm" disabled={!canPrepare}
          title={camera ? `Preparar «${camera.name}»` : 'Elige una cámara con un camino en Tomas'}
          onClick={() => camera && void prepareTake(camera.id)}>Preparar</button>
      </div>
      <div className="panel-body">
        {st.takeApplyOpId && <p className="worldline" role="status">Esperando la lectura de la escena…</p>}
        {st.takeError && <p className="worldline" role="status">{takeErrorText(st.takeError)}</p>}
        {preTakeEmpty ? (
          <div className="empty"><p>Preparar lee el juego antes de armar: escena, tu juego, cámara, vestuario, marcas, ambiente y HUD. Solo se arma si todo cuadra.</p></div>
        ) : (
          <>
            <div className="prep-summary" data-failed={failed.length > 0}>
              <span>{summary}</span>
              {!reading && take?.checks_at != null && <small>{formatAgo(Date.now() - take.checks_at)}</small>}
            </div>
            {failed.map(row)}
            <details className="prep-details" open={reading || undefined}>
              <summary>{failed.length ? 'Las otras comprobaciones' : 'Ver las comprobaciones'}</summary>
              {rest.map(row)}
            </details>
          </>
        )}
      </div>
    </div>
  );
}
