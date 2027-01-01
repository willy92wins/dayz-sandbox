import { LANG, tr } from '../i18n';
import { memo, useEffect, useMemo, useState } from 'react';
import { KindGlyph } from '../icons';
import { takeControls, useStudioStore } from '../store';
import type { SceneCamera, SceneDoc, SceneEntity } from '../types';
import { fmt1 } from './CamerasPanel';

const WALK_SPEED = 2.8; // Estimación del prototipo, en metros por segundo.
const percent = (t: number, span: number) => `${100 * t / span}%`;
const weatherNumber = new Intl.NumberFormat(LANG === 'en' ? 'en-GB' : 'es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const behaviours: Record<string, string> = {
  HOLD: tr('Quieto'), ONCE: tr('Recorrer una vez'), LOOP: tr('Repetir recorrido'), ROAM: tr('Deambular'),
};

function timecode(t: number) {
  const centiseconds = Math.round(t * 100);
  const minutes = String(Math.floor(centiseconds / 6000)).padStart(2, '0');
  const seconds = ((centiseconds % 6000) / 100).toFixed(2).padStart(5, '0');
  return `${minutes}:${seconds}`;
}

function actorSummary(actor: SceneEntity) {
  const marks = actor.marks?.length ?? 0;
  const gestures = actor.gestures?.length ?? 0;
  const behaviour = behaviours[actor.behaviour ?? 'HOLD'] ?? actor.behaviour;
  return `${behaviour} · ${marks} ${marks === 1 ? tr('marca') : tr('marcas')} · ${gestures} ${gestures === 1 ? tr('gesto') : tr('gestos')}`;
}

const ActorTrack = memo(function ActorTrack({ actor, span }: { actor: SceneEntity; span: number }) {
  const marks = actor.marks ?? [];
  const arrivals = [0];
  marks.forEach((mark, i) => {
    const previous = i ? marks[i - 1] : actor;
    arrivals.push(arrivals[i] + Math.hypot(mark.x - previous.x, mark.z - previous.z) / WALK_SPEED);
  });
  const end = arrivals[arrivals.length - 1];
  const moving = end > 0 && (actor.behaviour === 'ONCE' || actor.behaviour === 'LOOP');
  return (
    <div className="preview-lane" aria-label={actor.name}>
      {moving ? marks.map((_, i) => arrivals[i] < span && arrivals[i + 1] > arrivals[i] && (
        <span key={i} className="preview-segment estimated"
          title={tr('M{0} · {1} s a 2,8 m/s (estimado)', i + 1, fmt1(arrivals[i + 1]))}
          style={{ left: percent(arrivals[i], span), width: percent(Math.min(arrivals[i + 1], span) - arrivals[i], span) }}>
          → M{i + 1}
        </span>
      )) : <span className="preview-segment">{actor.behaviour === 'ROAM' ? tr('Deambula en {0} m', actor.roam ?? 15) : tr('Quieto')}</span>}
      {moving && actor.behaviour === 'LOOP' && end < span &&
        <span className="preview-segment estimated" style={{ left: percent(end, span) }}>{tr('en bucle')}</span>}
      {(actor.gestures ?? []).map((g, i) => {
        const time = g.at === undefined ? g.t : arrivals[g.at];
        if (time === undefined || time > span) return null;
        return <span key={i} className="preview-gesture" style={{ left: percent(time, span) }}
          title={`${g.emote} · ${fmt1(time)} s`}>{g.emote}</span>;
      })}
    </div>
  );
});

function previousKey(keys: SceneCamera['keys'], time: number) {
  for (let i = keys.length - 1; i >= 0; i--) {
    if (!(i in keys)) continue;
    const key = keys[i];
    if (key.t < time) return key;
  }
  return undefined;
}

function Timeline({ camera, doc, blocked }: { camera: SceneCamera; doc: SceneDoc; blocked: boolean }) {
  const [cursor, setCursor] = useState(0);
  const [play, setPlay] = useState<{ from: number; at: number } | null>(null);
  const keys = camera.keys;
  const duration = keys[keys.length - 1].t;
  const time = Math.min(cursor, duration);
  const span = Math.max(7, Math.ceil(duration + 1));
  const step = Math.max(1, Math.ceil(span / 10));
  const ticks = Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => i * step);
  const actors = useMemo(() => doc.entities.filter((e) => e.kind === 'actor'), [doc.entities]);
  const actorLabels = useMemo(() => actors.map((a) => {
    const summary = actorSummary(a);
    return <div key={a.id} title={summary}><KindGlyph kind="actor" />
      <span>{a.name}<small>{summary}</small></span></div>;
  }), [actors]);
  const actorTracks = useMemo(() => actors.map((actor) => (
    <ActorTrack key={actor.id} actor={actor} span={span} />
  )), [actors, span]);
  const env = doc.ambiente;
  const weather = tr('{0} · nubes {1} · niebla {2} · lluvia {3}', env.hora, weatherNumber.format(env.nubes), weatherNumber.format(env.niebla), weatherNumber.format(env.lluvia));
  const prev = previousKey(keys, time);
  const next = keys.find((k) => k.t > time);

  useEffect(() => {
    if (!play) return;
    if (blocked) {
      setPlay(null);
      return;
    }
    const timer = window.setInterval(() => {
      const t = play.from + (performance.now() - play.at) / 1000;
      setCursor(Math.min(t, duration));
      if (t >= duration) setPlay(null);
    }, 50);
    return () => window.clearInterval(timer);
  }, [play, duration, blocked]);

  function seek(t: number) {
    setPlay(null);
    setCursor(Math.min(t, duration));
  }

  return (
    <>
      <div className="panel-subbar preview-transport" role="group" aria-label={tr('Transporte de la vista previa')}>
        <button type="button" className="btn sm" aria-label={tr('Ir al principio')} title={tr('Ir al principio')} onClick={() => seek(0)}>⏮</button>
        <button type="button" className="btn sm" aria-label={tr('Clave anterior')} title={tr('Clave anterior')} disabled={!prev} onClick={() => prev && seek(prev.t)}>◂</button>
        <button type="button" className="btn sm" disabled={blocked} aria-describedby="preview-note" onClick={() => {
          if (play) setPlay(null);
          else {
            const from = time >= duration ? 0 : time;
            setCursor(from);
            setPlay({ from, at: performance.now() });
          }
        }}>{play && !blocked ? tr('Pausar') : tr('Previsualizar')}</button>
        <button type="button" className="btn sm" aria-label={tr('Clave siguiente')} title={tr('Clave siguiente')} disabled={!next} onClick={() => next && seek(next.t)}>▸</button>
        <button type="button" className="btn sm" aria-label={tr('Ir al final')} title={tr('Ir al final')} onClick={() => seek(duration)}>⏭</button>
        <span className="preview-time" aria-label={tr('Tiempo del cursor')}>{timecode(time)}</span>
        <small id="preview-note">{tr('No mueve el juego: cámara y actores estimados')}</small>
      </div>
      <div className="panel-body preview-scroll">
        <div className="preview-timeline">
          <div className="preview-labels">
            <div className="preview-ruler">{tr('Pistas')}</div>
            <div><KindGlyph kind="camara" /><span>{camera.name}<small>{tr('trayectoria prevista')}</small></span></div>
            {actorLabels}
            <div><KindGlyph kind="ambiente" /><span>{tr('Ambiente')}<small>{tr('se pone al arrancar')}</small></span></div>
          </div>
          <div className="preview-tracks">
            <div className="preview-ruler">
              {ticks.map((t) => <span key={t} style={{ left: percent(t, span) }}>{t} s</span>)}
              <input type="range" min={0} max={span} step="0.05" value={time} aria-label={tr('Cursor de la vista previa')}
                aria-valuetext={`${fmt1(time)} s`} onChange={(e) => seek(e.target.valueAsNumber)} />
            </div>
            <div className="preview-lane camera" aria-label={camera.name}>
              <span className="preview-path" style={{ left: percent(keys[0].t, span), width: percent(duration - keys[0].t, span) }} />
              {keys.map((k, i) => <button key={i} type="button" className="preview-key" style={{ left: percent(k.t, span) }}
                aria-label={tr('K{0} a {1} s', i + 1, fmt1(k.t))} onClick={() => seek(k.t)}>K{i + 1}</button>)}
            </div>
            {actorTracks}
            <div className="preview-lane" aria-label={tr('Ambiente')}>
              <span className="preview-segment" title={weather}>{weather}</span>
            </div>
            <span className="preview-end" aria-hidden="true" style={{ left: percent(duration, span) }} />
            <span className="preview-cursor" aria-hidden="true" style={{ left: percent(time, span) }} />
          </div>
        </div>
      </div>
    </>
  );
}

export function MapPreviewPanel() {
  const st = useStudioStore();
  const { camera, stopping } = takeControls(st);
  return (
    <div className="panel" data-panel="vista-previa">
      <div className="panel-header">{tr('Vista previa del mapa')}</div>
      {camera && st.doc ? <Timeline key={`${st.doc.doc_id}/${camera.id}`} camera={camera} doc={st.doc}
        blocked={stopping || st.takeLive?.take?.state === 'rodando'} />
        : <div className="empty"><p>{tr('Elige una cámara.')}</p></div>}
    </div>
  );
}
