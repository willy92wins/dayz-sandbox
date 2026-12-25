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
  const kind = a.kind === 'gesture' ? 'gesto' : 'movimiento';
  const span = a.lo_ms === null || a.hi_ms === null ? 'sin medir' : `${a.lo_ms}\u2013${a.hi_ms} ms`;
  return `${a.actor_id} \u00b7 ${kind} \u00b7 ${span}`;
}

function variacionFilaText(a: TakeVariacionActor): string {
  const span = a.lo_ms === null || a.hi_ms === null ? 'sin medir' : `${a.lo_ms}\u2013${a.hi_ms} ms`;
  let ver = 'sin decidir';
  if (a.veredicto === 'pasa') ver = 'cumple \u2264 100 ms';
  else if (a.veredicto === 'falla') ver = 'no cumple';
  return `${a.actor_id} \u00b7 ${span} \u00b7 ${ver}`;
}

const BAD_LABELS: Record<string, string> = {
  scene: 'escena distinta',
  marks: 'actores fuera de marca',
  wardrobe: 'vestuario distinto',
  env: 'hora o clima distintos',
  director: 'sin director',
};

function camName(cameras: SceneCamera[], camId: string): string {
  const named = cameras.find((c) => c.id === camId);
  return named ? named.name : camId;
}

export function motivoTexto(m: RepeatMotivo): string {
  const actor = m.actor ? `${m.actor}: ` : '';
  if (m.tipo === 'conteo') {
    if (m.actor) return `${m.actor}: ${m.detalle === 'falta' ? 'falta' : 'sobra'}`;
    const faltan = (m.faltan ?? []).join(', ') || '-';
    const sobran = (m.sobran ?? []).join(', ') || '-';
    return `conteo (faltan ${faltan}, sobran ${sobran})`;
  }
  if (m.tipo === 'personaje') return `${actor}personaje distinto`;
  if (m.tipo === 'vestuario') return `${actor}vestuario distinto`;
  if (m.tipo === 'marca') {
    const d = typeof m.distancia_m === 'number' ? ` (${m.distancia_m.toFixed(2)} m)` : '';
    return `${actor}fuera de marca${d}`;
  }
  if (m.tipo === 'lectura') return `lectura no válida${m.detalle ? ` (${m.detalle})` : ''}`;
  if (m.tipo === 'muerto') return `${actor}muerto`;
  return `${actor}${String(m.tipo)}`;
}

export function motivosTexto(motivos: RepeatMotivo[] | undefined): string {
  if (!motivos || motivos.length === 0) return '';
  const seen: string[] = [];
  for (const m of motivos) {
    const t = motivoTexto(m);
    if (!seen.includes(t)) seen.push(t);
  }
  return seen.join(' · ');
}

function conjuntoTexto(rep: Repetibilidad | undefined): string {
  const tomas = rep?.tomas?.length ?? 0;
  const min = rep?.min_tomas ?? 3;
  const v = rep?.conjunto ?? 'INCONCLUSO';
  if (v === 'PASA') return `Veredicto conjunto: PASA (${tomas} tomas)`;
  if (v === 'FALLA') return `Veredicto conjunto: FALLA (${tomas} tomas)`;
  if (tomas < min) return `Veredicto conjunto: INCONCLUSO (necesita ${min} tomas, hay ${tomas})`;
  return `Veredicto conjunto: INCONCLUSO (${tomas} tomas)`;
}

export function takeErrorText(error: TakeError): string {
  if (error.code === 'no_director') return 'Tu juego no está conectado';
  if (error.code === 'scene_not_observed') return 'Aplica la escena antes de preparar';
  if (error.code === 'take_busy') return 'Ya hay una toma en curso';
  if (error.code === 'checks' || error.code === 'repeat_timeout') return error.msg;
  return `No se pudo: ${error.msg}`;
}

function fallidaText(take: TakeLiveTake): string {
  if (take.reason === 'checks') {
    const parts = (take.bad ?? []).map((n) => BAD_LABELS[n] ?? n);
    return `No está lista: ${parts.join(', ')}`;
  }
  return `Falló (${take.reason ?? ''})`;
}

export function takeEstadoText(
  error: TakeError | null,
  live: TakeLiveSnapshot | null,
  cameras: SceneCamera[]
): string {
  if (error) return takeErrorText(error);
  const take = live?.take ?? null;
  if (!take) return 'Sin tomas todavía';
  const nombre = camName(cameras, take.cam_id);
  switch (take.state) {
    case 'preparando':
      return `Preparando ${nombre}`;
    case 'armada':
      return `Lista para rodar ${nombre}`;
    case 'rodando':
      return `Rodando ${nombre} · ${fmt1(take.t_ms / 1000)} / ${fmt1(take.dur_ms / 1000)} s`;
    case 'terminada':
      return 'Terminada';
    case 'parando':
      return 'Parando…';
    case 'parada':
      if (take.origin === 'web') return 'Parada desde la web';
      if (take.origin === 'juego') return 'Parada con la tecla del juego';
      if (take.origin === 'hombre_muerto') return 'Parada por hombre muerto';
      return 'Parada desde la web';
    case 'fallida':
      return fallidaText(take);
    default:
      return 'Sin tomas todavía';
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
        <span>Tomas</span>
      </div>
      <div className="panel-subbar">
        <select
          id="take-cam"
          disabled={eligible.length === 0}
          aria-label="Cámara de la toma"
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
          Preparar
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
          Rodar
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
          Parar
        </button>
        <button
          type="button"
          className="btn sm"
          id="take-repeat"
          disabled={!canRepeat}
          title={take && (take.state === 'terminada' || take.state === 'parada')
            ? takeCam
              ? 'Resetea la escena, la vuelve a aplicar y repite la toma'
              : 'La cámara de esta toma ya no está en el documento'
            : 'Solo se puede repetir con la toma anterior terminada o parada'}
          onClick={() => {
            if (!takeCam) return;
            void repeatTake(takeCam.id);
          }}
        >
          Repetir toma
        </button>
      </div>
      {eligible.length === 0 ? (
        <div data-take-vacio>Crea una cámara con un camino para rodar.</div>
      ) : null}
      <div className="worldline" data-take-estado>
        {stopping || st.repeatingTake ? (st.repeatingTake ? 'Repitiendo…' : 'Parando…') : takeEstadoText(takeError, takeLive, cameras)}
      </div>
      <div data-take-repetibilidad>
        <div>Repetibilidad</div>
        <table>
          <thead>
            <tr>
              <th>Toma</th>
              <th>Veredicto</th>
              <th>Motivos</th>
            </tr>
          </thead>
          <tbody>
            {tomasRep.length === 0 ? (
              <tr data-take-repetibilidad-vacia>
                <td colSpan={3}>Sin tomas para este documento</td>
              </tr>
            ) : (
              tomasRep.map((t) => (
                <tr key={t.take_id} data-take-repetibilidad-fila data-veredicto={t.veredicto}>
                  <td>{t.take_id}</td>
                  <td>{t.veredicto}</td>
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
            ? 'Desfase sin medir'
            : desfase.actores.map((a) => (
                <div key={a.actor_id} data-take-desfase-fila>
                  {desfaseFilaText(a)}
                </div>
              ))}
        </div>
      ) : null}
      {desfase && variacion ? (
        <div data-take-variacion>
          <div>{`Variación en ${variacion.tomas} tomas`}</div>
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
