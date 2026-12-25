import { decimal, tr, trMsg } from '../i18n';
import { useEffect, useRef } from 'react';
import { CameraKey, CameraLiveCam, CameraLiveSnapshot, CameraPlayError, SceneCamera } from '../types';
import {
  commitSceneOps,
  fetchCameraLive,
  freeCamera,
  getDockviewApi,
  getState,
  NO_CHANGE,
  playCamera,
  setState,
  stopCamera,
  useStudioStore,
} from '../store';
import { openOrFocusPanel } from '../layout';

const DEFAULT_KEY = {
  t: 0,
  x: 7680,
  y: 2,
  z: 7680,
  yaw: 0,
  pitch: 0,
  fov: 50,
  focus: 10,
};

export function fmt1(n: number): string {
  return decimal(n.toFixed(1));
}

function cameraSummary(cam: SceneCamera): string {
  const keys = cam.keys ?? [];
  if (keys.length <= 1) return tr('Fija');
  const lastT = keys[keys.length - 1]?.t ?? 0;
  return tr('Camino · {0} claves · {1} s', keys.length, fmt1(lastT));
}

export function juegoLabel(
  error: CameraPlayError | null,
  live: CameraLiveSnapshot | null,
  cameras: SceneCamera[]
): string {
  if (error) {
    if (error.code === 'client_not_in_game') return tr('Tu juego no está conectado');
    if (error.code === 'camera_busy') return tr('Hay una orden de cámara en curso');
    return tr('No se pudo: {0}', trMsg(error.msg));
  }
  const last = live?.last;
  if (last && (last.status === 'rejected' || last.status === 'error')) {
    return tr('El juego no la aceptó ({0})', last.reason);
  }
  if (last && last.status === 'dropped') return tr('La orden no llegó al juego');
  const cam = live?.cam;
  if (cam && cam.mode === 'free') return tr('Cámara libre en el juego');
  if (!cam || cam.active === 0) return tr('Sin cámara del estudio en el juego');
  const named = cameras.find((c) => c.id === cam.cam_id);
  const nombre = named ? named.name : cam.cam_id;
  if (cam.playing === 1) {
    return tr('Reproduciendo {0} · {1} / {2} s', nombre, fmt1(cam.t_ms / 1000), fmt1(cam.dur_ms / 1000));
  }
  return tr('Quieta en {0}', nombre);
}

export function keyFromGameCam(cam: CameraLiveCam, focus: number, t: number): CameraKey {
  const pose = cam.pose ?? [0, 0, 0, 0, 0, 0];
  const ground = cam.ground_mm ?? 0;
  return {
    t,
    x: pose[0] / 1000,
    y: (pose[1] - ground) / 1000,
    z: pose[2] / 1000,
    yaw: pose[3] / 1000,
    pitch: pose[4] / 1000,
    fov: pose[5] / 1000,
    focus,
  };
}

function markLabel(mark: number[]): string {
  const x = Math.round(mark[1] / 1000);
  const z = Math.round(mark[3] / 1000);
  const h = (mark[2] - mark[7]) / 1000;
  const fov = Math.round(mark[6] / 1000);
  return tr('{0}, {1} · altura {2} m · FOV {3}°', x, z, fmt1(h), fov);
}

export function CamerasPanel() {
  const { doc, selectedIds, sinBackend, mode, camLive, camPlayError } = useStudioStore();
  const cameras = doc?.cameras ?? [];
  const selectedCam =
    selectedIds.length === 1 ? cameras.find((c) => c.id === selectedIds[0]) : undefined;
  const baselineRef = useRef<number | null>(null);

  useEffect(() => {
    void fetchCameraLive();
    const id = window.setInterval(() => {
      void fetchCameraLive();
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  if (baselineRef.current === null && camLive) {
    const marks = camLive.cam?.marks ?? [];
    baselineRef.current = marks.reduce((m, item) => Math.max(m, item[0] ?? 0), 0);
  }
  const markBaseline = baselineRef.current ?? 0;
  const marks = [...(camLive?.cam?.marks ?? [])].reverse();

  const addMarkToSelected = (mark: number[]) => {
    if (sinBackend || !selectedCam) return;
    const camId = selectedCam.id;
    void commitSceneOps(tr('Añadir clave desde el juego'), () => {
      const cur = (getState().doc?.cameras ?? []).find((c) => c.id === camId);
      if (!cur || !cur.keys.length) return NO_CHANGE;
      const list = cur.keys.map((k) => ({ ...k }));
      const last = list[list.length - 1];
      const poseCam: CameraLiveCam = {
        active: 1,
        playing: 0,
        cam_id: '',
        t_ms: 0,
        dur_ms: 0,
        pose: mark.slice(1, 7),
        ground_mm: mark[7],
      };
      list.push(keyFromGameCam(poseCam, last.focus, last.t + 1));
      return [{ name: 'camera.set', target: camId, args: { keys: list } }];
    });
  };

  const selectCam = (id: string) => {
    setState({ selectedIds: [id] });
    const api = getDockviewApi();
    if (api) openOrFocusPanel(api, mode, 'propiedades');
  };

  const addCamera = () => {
    if (sinBackend || !doc) return;
    const n = doc.next.cam;
    void commitSceneOps(tr('Nueva cámara'), [
      {
        name: 'camera.add',
        args: { name: tr('Cámara {0}', n), keys: [{ ...DEFAULT_KEY }] },
      },
    ]);
  };

  return (
    <div className="panel" data-panel="camaras">
      <div className="panel-header">
        <span>{tr('Cámaras')}</span>
      </div>
      <div className="panel-subbar">
        <button type="button" className="btn sm" id="cam-new" disabled={sinBackend} onClick={addCamera}>
          {tr('Nueva cámara')}
        </button>
        <button
          type="button"
          className="btn sm primary"
          id="cam-play"
          disabled={sinBackend || !selectedCam}
          onClick={() => {
            if (!selectedCam) return;
            void playCamera(selectedCam.id);
          }}
        >
          {tr('Reproducir en el juego')}
        </button>
        <button
          type="button"
          className="btn sm"
          id="cam-stop"
          disabled={sinBackend}
          onClick={() => {
            void stopCamera();
          }}
        >
          {tr('Parar la cámara')}
        </button>
        <button
          type="button"
          className="btn sm"
          id="cam-free"
          disabled={sinBackend}
          onClick={() => {
            void freeCamera();
          }}
        >
          {tr('Cámara libre en el juego')}
        </button>
      </div>
      <div className="worldline" data-cam-juego>
        {juegoLabel(camPlayError, camLive, cameras)}
      </div>
      <div className="panel-body">
        {cameras.length === 0 ? (
          <div className="empty">
            <p>{tr('Todavía no hay cámaras.')}</p>
          </div>
        ) : (
          cameras.map((cam) => {
            const selected = selectedIds.length === 1 && selectedIds[0] === cam.id;
            return (
              <button
                key={cam.id}
                type="button"
                className="trow"
                data-cam={cam.id}
                aria-selected={selected}
                onClick={() => selectCam(cam.id)}
              >
                <span className="name">{cam.name}</span>
                <span className="meta">{cameraSummary(cam)}</span>
              </button>
            );
          })
        )}
        <div className="psec" data-section="marcas">
          <div className="psec-h">
            <span>{tr('Poses marcadas en el juego')}</span>
          </div>
          {marks.map((mark) => {
            const seq = mark[0];
            const isNew = seq > markBaseline;
            return (
              <div
                key={seq}
                className="trow"
                data-mark={String(seq)}
                data-mark-new={isNew ? 'true' : undefined}
              >
                <span className="meta">{markLabel(mark)}</span>
                <button
                  type="button"
                  className="btn sm"
                  data-mark-add={String(seq)}
                  disabled={sinBackend || !selectedCam}
                  onClick={() => addMarkToSelected(mark)}
                >
                  {tr('Añadir a la cámara seleccionada')}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
