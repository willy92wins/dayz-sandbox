import { tr } from '../i18n';
import { useEffect } from 'react';
import { formatAgo } from '../coedit';
import { StatusStateIcon } from '../icons';
import { applyAndPrepareTake, prepareTake, takeControls, useStudioStore, watchEnvLive } from '../store';
import type { CheckResult, RepeatMotivo, TakeCheckAll, TakeLiveSnapshot, TakeLiveTake, TakeLiveState } from '../types';
import { motivosTexto, takeErrorText } from './TakesPanel';

const HEAD: Record<TakeLiveState, string> = {
  preparando: tr('Leyendo el juego…'), armada: tr('Armada'), rodando: tr('Rodando'), parando: tr('Parando…'),
  terminada: tr('Terminada'), parada: tr('Parada'), fallida: tr('Fallida'),
};
const BLOCKED = ['checks', 'cam_not_ready', 'scene_not_observed', 'doc_changed', 'no_director', 'env'];
const ICON = { ok: 'observado', bad: 'fallido', pending: 'pendiente', neutral: 'pendiente' };

function checkResult(
  take: TakeLiveTake | null,
  id: TakeCheckAll,
  reason: string | null,
  live: TakeLiveSnapshot | null
): CheckResult {
  if (id === 'scene' && (reason === 'scene_not_observed' || reason === 'doc_changed')) return 'bad';
  if (id === 'cam' && reason === 'cam_not_ready') return 'bad';
  if (id === 'env' && reason === 'env') return 'bad';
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

const REPAIR = {
  aplicar: tr('Aplicar y preparar'),
  reaplicar: tr('Reaplicar y preparar'),
  preparar: tr('Volver a preparar'),
};

interface CheckRow {
  id: string;
  title: string;
  result: CheckResult | 'neutral';
  text?: string;
  repair?: keyof typeof REPAIR;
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
  let head = take ? HEAD[take.state] : tr('Lista para preparar');
  if (rejected || (take?.state === 'fallida' && BLOCKED.includes(reason ?? ''))) head = tr('No se puede armar');
  if (stopping) head = HEAD.parando;

  const inWorld = st.takeLive?.in_world;
  const match = st.envLive?.match;
  const differences = st.envLive?.diffs?.map((d) => tr(d)).join(', ');
  const envDiffs = (st.takeLive?.checks_motivos?.env ?? []).map((d) => tr(d)).join(', ') || differences;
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
  const wardrobeText = wardrobe === 'ok' ? tr('El vestuario coincide con el documento')
    : wardrobe === 'bad' ? tr('Vestuario distinto{0}', wardrobeMotivos.length ? ': ' + motivosTexto(wardrobeMotivos) : '')
      : tr('Pendiente de lectura de actores');
  const envText = take?.env_wait ? tr('Esperando a que la hora nueva se vea en tu juego…') : reason === 'env' ? tr('El juego no aplicó la hora y el clima.') : envCheck === 'ok' ? tr('Hora y clima coinciden con el documento')
    : envCheck === 'bad' ? `${envDiffs ? tr('Diferencias: ') + envDiffs : tr('No coinciden con el documento')}`
      : tr('Pendiente de lectura de ambiente');
  const rows: CheckRow[] = [
    { id: 'scene', title: tr('Escena aplicada y leída'), result: scene,
      text: scene === 'bad' ? tr('Aplica la escena del documento antes de rodar.') : undefined,
      repair: sceneFix ? 'aplicar' : 'reaplicar' },
    { id: 'in_world', title: tr('Tu juego conectado'), result: connection,
      text: connection === 'ok' ? tr('Estás en el servidor local con el mod') : connection === 'bad'
        ? tr('Tu juego no está en el servidor. Entra al servidor local con el mod cargado.') : undefined,
      repair: 'preparar' },
    { id: 'cam', title: tr('Cámara cargada en tu juego'), result: cam,
      text: cam === 'bad' ? tr('Tu juego no confirmó la carga de la cámara.')
        : camName && cam === 'ok' ? tr('«{0}» cargada', camName) : undefined,
      repair: 'preparar' },
    { id: 'wardrobe', title: tr('Vestuario leído'), result: wardrobe, text: wardrobeText },
    { id: 'marks', title: tr('Actores en su marca inicial'), result: marks,
      text: marks === 'bad'
        ? tr('Hay actores fuera de su marca inicial.{0}', marksMotivos.length ? ' ' + motivosTexto(marksMotivos) : '')
        : undefined,
      repair: 'reaplicar' },
    { id: 'env', title: tr('Hora y clima del documento'), result: envCheck, text: envText, repair: 'preparar' },
    { id: 'director', title: tr('Sin HUD y tu personaje protegido'), result: director,
      text: director === 'ok' ? tr('Barra rápida oculta y tu personaje sin daño durante la toma') : undefined,
      repair: 'preparar' },
  ];
  const failed = rows.filter((r) => r.result === 'bad');
  const rest = rows.filter((r) => r.result !== 'bad');
  const done = rows.filter((r) => r.result === 'ok' || r.result === 'bad').length;
  // Antes de la primera toma ya puede haber lectura de ambiente: no la tapa el texto vacío.
  const preTakeEmpty = !take && !rejected && envCheck === 'pending';
  const reading = take?.state === 'preparando' && !stopping;
  const summary = failed.length && !reading
    ? tr('{0} de {1} comprobaciones', failed.length === 1 ? tr('Falla 1') : tr('Fallan {0}', failed.length), rows.length)
    : tr('{0}{1} de {2} comprobaciones', reading ? tr('Leyendo el juego: ') : '', done, rows.length);

  function row(r: CheckRow) {
    return (
      <div key={r.id} className="prep-check" data-check={r.id} data-result={r.result}>
        <StatusStateIcon state={ICON[r.result]} />
        <div>
          <strong>{r.title}</strong>
          <small>{r.text ?? (r.result === 'ok' ? tr('Comprobado') : r.result === 'bad' ? tr('Falla') : tr('Pendiente'))}</small>
          {r.result === 'bad' && r.repair && (
            <button type="button" className="btn sm" disabled={!canPrepare} onClick={() => {
              if (!camera) return;
              if (r.repair === 'preparar') void prepareTake(camera.id);
              else void applyAndPrepareTake(camera.id);
            }}>{REPAIR[r.repair]}</button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="panel" data-panel="preparacion">
      <div className="panel-header">
        <span>{tr('Preparación · Toma')} {String(number).padStart(2, '0')} · {head}</span>
        <button type="button" className="btn sm" disabled={!canPrepare}
          title={camera ? tr('Preparar «{0}»', camera.name) : tr('Elige una cámara con un camino en Tomas')}
          onClick={() => camera && void prepareTake(camera.id)}>{tr('Preparar')}</button>
      </div>
      <div className="panel-body">
        {st.takeApplyOpId && <p className="worldline" role="status">{tr('Esperando la lectura de la escena…')}</p>}
        {st.takeError && <p className="worldline" role="status">{takeErrorText(st.takeError)}</p>}
        {preTakeEmpty ? (
          <div className="empty"><p>{tr('Preparar lee el juego antes de armar: escena, tu juego, cámara, vestuario, marcas, ambiente y HUD. Solo se arma si todo cuadra.')}</p></div>
        ) : (
          <>
            <div className="prep-summary" data-failed={failed.length > 0}>
              <span>{summary}</span>
              {!reading && take?.checks_at != null && <small>{formatAgo(Date.now() - take.checks_at)}</small>}
            </div>
            {failed.map(row)}
            <details className="prep-details" open={reading || undefined}>
              <summary>{failed.length ? tr('Las otras comprobaciones') : tr('Ver las comprobaciones')}</summary>
              {rest.map(row)}
            </details>
          </>
        )}
      </div>
    </div>
  );
}
