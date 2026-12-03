import { useEffect, useState } from 'react';
import { SceneCamera, TakeError, TakeLiveSnapshot, TakeLiveTake } from '../types';
import { fetchTakeLive, goTake, prepareTake, stopTake, useStudioStore } from '../store';
import { fmt1 } from './CamerasPanel';

const LIVE_STATES = new Set(['preparando', 'armada', 'rodando']);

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

function eligibleCameras(cameras: SceneCamera[]): SceneCamera[] {
  return cameras.filter((c) => (c.keys ?? []).length >= 2);
}

function camName(cameras: SceneCamera[], camId: string): string {
  const named = cameras.find((c) => c.id === camId);
  return named ? named.name : camId;
}

function takeErrorText(error: TakeError): string {
  if (error.code === 'no_director') return 'Tu juego no está conectado';
  if (error.code === 'scene_not_observed') return 'Aplica la escena antes de preparar';
  if (error.code === 'take_busy') return 'Ya hay una toma en curso';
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
  const { doc, takeLive, takeError } = useStudioStore();
  const cameras = doc?.cameras ?? [];
  const eligible = eligibleCameras(cameras);
  const [camId, setCamId] = useState('');
  const chosen = eligible.some((c) => c.id === camId) ? camId : eligible[0]?.id ?? '';
  const take = (takeLive?.take ?? null) as TakeWithSkew | null;
  const viva = take ? LIVE_STATES.has(take.state) : false;
  const desfase = take?.desfase ?? null;
  const variacion = take?.variacion ?? null;

  useEffect(() => {
    void fetchTakeLive();
    const id = window.setInterval(() => {
      void fetchTakeLive();
    }, 500);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div className="panel" data-panel="tomas">
      <div className="panel-header">
        <span>Tomas</span>
      </div>
      <div className="panel-subbar">
        <select
          id="take-cam"
          disabled={eligible.length === 0}
          value={chosen}
          onChange={(e) => setCamId(e.target.value)}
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
          disabled={!chosen || viva}
          onClick={() => {
            if (!chosen) return;
            void prepareTake(chosen);
          }}
        >
          Preparar
        </button>
        <button
          type="button"
          className="btn sm primary"
          id="take-go"
          disabled={!take || take.state !== 'armada'}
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
          disabled={!viva || !take}
          onClick={() => {
            if (!take) return;
            void stopTake(take.take_id);
          }}
        >
          Parar
        </button>
      </div>
      {eligible.length === 0 ? (
        <div data-take-vacio>Crea una cámara con un camino para rodar.</div>
      ) : null}
      <div className="worldline" data-take-estado>
        {takeEstadoText(takeError, takeLive, cameras)}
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
