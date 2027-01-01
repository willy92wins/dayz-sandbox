import { tr, trMsg } from '../i18n';
import { SceneCamera, RepeatMotivo, TakeError, TakeLiveSnapshot, TakeLiveTake, Repetibilidad } from '../types';
import { goTake, prepareTake, repeatTake, setState, stopTake, takeControls, useStudioStore } from '../store';
import { fmt1 } from './CamerasPanel';

interface TakeDesfaseActor {
  actor_id: string;
  kind: 'move' | 'gesture';
  lo_ms: number | null;
  hi_ms: number | null;
}

type TakeDesfase =
  | { estado: 'sin_medir' }
  | { estado: 'medido'; actores: TakeDesfaseActor[]; q4_ok: boolean };

interface TakeVariacionActor {
  actor_id: string;
  lo_ms: number | null;
  hi_ms: number | null;
  veredicto: 'pasa' | 'falla' | 'inconcluso';
}

interface TakeVariacion {
  tomas: number;
  actores: TakeVariacionActor[];
}

type TakeWithSkew = TakeLiveTake & {
  desfase?: TakeDesfase | null;
  variacion?: TakeVariacion | null;
};

function desfaseFilaText(a: TakeDesfaseActor): string {
  const kind = a.kind === 'gesture' ? tr('gesto') : tr('movimiento');
  const span = a.lo_ms === null || a.hi_ms === null ? tr('sin medir') : `${a.lo_ms}\u2013${a.hi_ms} ms`;
  return `${a.actor_id} \u00b7 ${kind} \u00b7 ${span}`;
}

function variacionFilaText(a: TakeVariacionActor): string {
  const span = a.lo_ms === null || a.hi_ms === null ? tr('sin medir') : `${a.lo_ms}\u2013${a.hi_ms} ms`;
  let ver = tr('sin decidir');
  if (a.veredicto === 'pasa') ver = tr('cumple ≤ 100 ms');
  else if (a.veredicto === 'falla') ver = tr('no cumple');
  return `${a.actor_id} \u00b7 ${span} \u00b7 ${ver}`;
}

const BAD_LABELS: Record<string, string> = {
  scene: tr('escena distinta'),
  marks: tr('actores fuera de marca'),
  wardrobe: tr('vestuario distinto'),
  env: tr('hora o clima distintos'),
  director: tr('sin director'),
};

function camName(cameras: SceneCamera[], camId: string): string {
  const named = cameras.find((c) => c.id === camId);
  return named ? named.name : camId;
}

export function motivoTexto(m: RepeatMotivo): string {
  const actor = m.actor ? `${m.actor}: ` : '';
  if (m.tipo === 'conteo') {
    if (m.actor) return `${m.actor}: ${m.detalle === 'falta' ? tr('falta') : tr('sobra')}`;
    const faltan = (m.faltan ?? []).join(', ') || '-';
    const sobran = (m.sobran ?? []).join(', ') || '-';
    return tr('conteo (faltan {0}, sobran {1})', faltan, sobran);
  }
  if (m.tipo === 'personaje') return tr('{0}personaje distinto', actor);
  if (m.tipo === 'vestuario') return tr('{0}vestuario distinto', actor);
  if (m.tipo === 'marca') {
    const d = typeof m.distancia_m === 'number' ? ` (${m.distancia_m.toFixed(2)} m)` : '';
    return tr('{0}fuera de marca{1}', actor, d);
  }
  if (m.tipo === 'lectura') return tr('lectura no válida{0}', m.detalle ? ` (${m.detalle})` : '');
  if (m.tipo === 'muerto') return tr('{0}muerto', actor);
  return `${actor}${String(m.tipo)}`;
}

export function motivosTexto(motivos: RepeatMotivo[] | undefined): string {
  if (!motivos || motivos.length === 0) return '';
  const seen: string[] = [];
  let seenSet: Set<string> | undefined;
  for (const m of motivos) {
    const t = motivoTexto(m);
    if (seenSet) {
      if (seenSet.has(t)) continue;
      seenSet.add(t);
      seen.push(t);
    } else if (!seen.includes(t)) {
      seen.push(t);
      if (seen.length > 8) seenSet = new Set(seen);
    }
  }
  return seen.join(' · ');
}

function conjuntoTexto(rep: Repetibilidad | undefined): string {
  const tomas = rep?.tomas?.length ?? 0;
  const min = rep?.min_tomas ?? 3;
  const v = rep?.conjunto ?? 'INCONCLUSO';
  if (v === 'PASA') return tr('Veredicto conjunto: PASA ({0} tomas)', tomas);
  if (v === 'FALLA') return tr('Veredicto conjunto: FALLA ({0} tomas)', tomas);
  if (tomas < min) return tr('Veredicto conjunto: INCONCLUSO (necesita {0} tomas, hay {1})', min, tomas);
  return tr('Veredicto conjunto: INCONCLUSO ({0} tomas)', tomas);
}

export function takeErrorText(error: TakeError): string {
  if (error.code === 'no_director') return tr('Tu juego no está conectado');
  if (error.code === 'scene_not_observed') return tr('Aplica la escena antes de preparar');
  if (error.code === 'take_busy') return tr('Ya hay una toma en curso');
  if (error.code === 'checks' || error.code === 'repeat_timeout') return trMsg(error.msg);
  return tr('No se pudo: {0}', trMsg(error.msg));
}

function fallidaText(take: TakeLiveTake): string {
  if (take.reason === 'checks') {
    const parts = (take.bad ?? []).map((n) => BAD_LABELS[n] ?? n);
    return tr('No está lista: {0}', parts.join(', '));
  }
  if (take.reason === 'env') return tr('El juego no aplicó la hora y el clima.');
  return tr('Falló ({0})', take.reason ?? '');
}

export function takeEstadoText(
  error: TakeError | null,
  live: TakeLiveSnapshot | null,
  cameras: SceneCamera[]
): string {
  if (error) return takeErrorText(error);
  const take = live?.take ?? null;
  if (!take) return tr('Sin tomas todavía');
  const nombre = camName(cameras, take.cam_id);
  switch (take.state) {
    case 'preparando':
      if (take.env_wait) return tr('Esperando a que la hora nueva se vea en tu juego…');
      return tr('Preparando {0}', nombre);
    case 'armada':
      return tr('Lista para rodar {0}', nombre);
    case 'rodando':
      return tr('Rodando {0} · {1} / {2} s', nombre, fmt1(take.t_ms / 1000), fmt1(take.dur_ms / 1000));
    case 'terminada':
      return tr('Terminada');
    case 'parando':
      return tr('Parando…');
    case 'parada':
      if (take.origin === 'web') return tr('Parada desde la web');
      if (take.origin === 'juego') return tr('Parada con la tecla del juego');
      if (take.origin === 'hombre_muerto') return tr('Parada por hombre muerto');
      return tr('Parada desde la web');
    case 'fallida':
      return fallidaText(take);
    default:
      return tr('Sin tomas todavía');
  }
}

export function TakesPanel() {
  const st = useStudioStore();
  const { doc, takeLive, takeError } = st;
  const cameras = doc?.cameras ?? [];
  const { cameras: eligible, camera, canPrepare, canGo, canStop, canRepeat, takeCam, stopping } = takeControls(st);
  const take = (takeLive?.take ?? null) as TakeWithSkew | null;
  const desfase = take?.desfase ?? null;
  const variacion = take?.variacion ?? null;
  const repetibilidad = takeLive?.repetibilidad ?? null;
  const tomasRep = repetibilidad?.tomas ?? [];

  return (
    <div className="panel" data-panel="tomas">
      <div className="panel-header">
        <span>{tr('Tomas')}</span>
      </div>
      <div className="panel-subbar">
        <select
          id="take-cam"
          className="f"
          disabled={eligible.length === 0}
          aria-label={tr('Cámara de la toma')}
          value={camera?.id ?? ''}
          onChange={(e) => setState({ takeCamId: e.target.value })}
        >
          {eligible.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn sm"
          id="take-prepare"
          disabled={!canPrepare}
          onClick={() => camera && void prepareTake(camera.id)}
        >
          {tr('Preparar')}
        </button>
        <button
          type="button"
          className="btn sm primary"
          id="take-go"
          disabled={!canGo}
          onClick={() => {
            if (!take) return;
            void goTake(take.take_id);
          }}
        >
          {tr('Rodar')}
        </button>
        <button
          type="button"
          className="btn sm"
          id="take-stop"
          disabled={!canStop}
          onClick={() => {
            if (!take) return;
            void stopTake(take.take_id);
          }}
        >
          {tr('Parar')}
        </button>
        <button
          type="button"
          className="btn sm"
          id="take-repeat"
          disabled={!canRepeat}
          title={take && (take.state === 'terminada' || take.state === 'parada')
            ? takeCam
              ? tr('Resetea la escena, la vuelve a aplicar y repite la toma')
              : tr('La cámara de esta toma ya no está en el documento')
            : tr('Solo se puede repetir con la toma anterior terminada o parada')}
          onClick={() => {
            if (!takeCam) return;
            void repeatTake(takeCam.id);
          }}
        >
          {tr('Repetir toma')}
        </button>
      </div>
      {eligible.length === 0 ? (
        <div data-take-vacio>{tr('Crea una cámara con un camino para rodar.')}</div>
      ) : null}
      <div className="worldline" data-take-estado>
        {stopping || st.repeatingTake ? (st.repeatingTake ? tr('Repitiendo…') : tr('Parando…')) : takeEstadoText(takeError, takeLive, cameras)}
      </div>
      <div data-take-repetibilidad>
        <div>{tr('Repetibilidad')}</div>
        <table>
          <thead>
            <tr>
              <th>{tr('Toma')}</th>
              <th>{tr('Veredicto')}</th>
              <th>{tr('Motivos')}</th>
            </tr>
          </thead>
          <tbody>
            {tomasRep.length === 0 ? (
              <tr data-take-repetibilidad-vacia>
                <td colSpan={3}>{tr('Sin tomas para este documento')}</td>
              </tr>
            ) : (
              tomasRep.map((t) => (
                <tr key={t.take_id} data-take-repetibilidad-fila data-veredicto={t.veredicto}>
                  <td>{t.take_id}</td>
                  <td>{tr(t.veredicto)}</td>
                  <td>{motivosTexto(t.motivos) || '—'}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        <div data-take-repetibilidad-conjunto data-veredicto={repetibilidad?.conjunto ?? 'INCONCLUSO'}>
          {conjuntoTexto(repetibilidad ?? undefined)}
        </div>
      </div>
      {desfase ? (
        <div data-take-desfase>
          {desfase.estado === 'sin_medir'
            ? tr('Desfase sin medir')
            : desfase.actores.map((a) => (
                <div key={a.actor_id} data-take-desfase-fila>
                  {desfaseFilaText(a)}
                </div>
              ))}
        </div>
      ) : null}
      {desfase && variacion ? (
        <div data-take-variacion>
          <div>{tr('Variación en {0} tomas', variacion.tomas)}</div>
          {variacion.actores.map((a) => (
            <div key={a.actor_id} data-take-variacion-fila>
              {variacionFilaText(a)}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
