import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { EntityKind, SceneEntity } from '../types';
import {
  commitSceneOps,
  getState,
  handleSessionExpired,
  NO_CHANGE,
  placeSelectedCatalogItem,
  setState,
  useStudioStore,
} from '../store';

const DEFAULT_WORLD_M = 15360;
const WORLD_LAYER_PX = 3840;
const MAX_PX_PER_M = 2; // 0,5 m/px
const GRID_STEP_M = 1000;
const FIT_MARGIN = 0.96;

const KIND_ORDER: readonly EntityKind[] = ['objeto', 'infectado', 'animal', 'actor'];

interface MapMeta {
  world_size_m?: number;
  px?: number;
  m_per_px?: number;
}

interface ViewTransform {
  tx: number;
  ty: number;
  pxPerM: number;
}

interface DragState {
  id: string;
  x: number;
  z: number;
}

function round1(v: number): number {
  return Math.round(v * 10) / 10;
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

function fmtCoord(v: number): string {
  return v.toFixed(1).replace('.', ',');
}

function fmtScale(pxPerM: number): string {
  if (!Number.isFinite(pxPerM) || pxPerM <= 0) return '—';
  const mPerPx = 1 / pxPerM;
  if (mPerPx >= 10) return `${Math.round(mPerPx)} m/px`;
  return `${mPerPx.toFixed(1).replace('.', ',')} m/px`;
}

function computeMinPxPerM(vw: number, vh: number, worldM: number): number {
  const dim = Math.min(Math.max(1, vw), Math.max(1, vh));
  return (dim * FIT_MARGIN) / worldM;
}

function computeFitView(vw: number, vh: number, worldM: number): ViewTransform {
  const safeW = Math.max(1, vw);
  const safeH = Math.max(1, vh);
  const pxPerM = computeMinPxPerM(safeW, safeH, worldM);
  const worldPx = worldM * pxPerM;
  return {
    pxPerM,
    tx: (safeW - worldPx) / 2,
    ty: (safeH - worldPx) / 2,
  };
}

export function MapPanel() {
  const { doc, selectedIds, placingItem, sinBackend } = useStudioStore();

  const [mapStatus, setMapStatus] = useState<'loading' | 'image-loading' | 'image-ready' | 'grid'>(
    'loading'
  );
  const [worldSizeM, setWorldSizeM] = useState<number>(DEFAULT_WORLD_M);
  const [view, setView] = useState<ViewTransform>(() => computeFitView(600, 400, DEFAULT_WORLD_M));
  const [cursorWorld, setCursorWorld] = useState<{ x: number; z: number } | null>(null);
  const [dragging, setDragging] = useState<DragState | null>(null);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const viewRef = useRef<ViewTransform>(view);
  const worldSizeRef = useRef<number>(worldSizeM);
  const fittedRef = useRef<boolean>(false);
  const prevSizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });
  const lastClickedIdRef = useRef<string | null>(null);
  const cleanupDragRef = useRef<(() => void) | null>(null);

  viewRef.current = view;
  worldSizeRef.current = worldSizeM;

  // Consultar metadatos del mapa al montar.
  useEffect(() => {
    let cancelled = false;
    fetch('/api/map', { credentials: 'same-origin' })
      .then(async (res) => {
        if (cancelled) return;
        if (res.status === 401) {
          handleSessionExpired();
          return;
        }
        if (res.status === 200) {
          const meta = (await res.json().catch(() => null)) as MapMeta | null;
          if (cancelled) return;
          if (
            meta &&
            typeof meta.world_size_m === 'number' &&
            Number.isFinite(meta.world_size_m) &&
            meta.world_size_m > 0
          ) {
            setWorldSizeM(meta.world_size_m);
          }
          setMapStatus('image-loading');
          return;
        }
        setMapStatus('grid');
      })
      .catch(() => {
        if (!cancelled) setMapStatus('grid');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Si la imagen ya estaba en caché al montarse el <img>, marcarla lista enseguida.
  useEffect(() => {
    if (mapStatus !== 'image-loading') return;
    const img = imgRef.current;
    if (img && img.complete && img.naturalWidth > 0) {
      setMapStatus('image-ready');
    }
  }, [mapStatus]);

  // Medición inicial y redimensionado del visor (Dockview cambia tamaños).
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return;

    const applyMeasure = (w: number, h: number) => {
      if (w <= 0 || h <= 0) return;
      const worldM = worldSizeRef.current;
      if (!fittedRef.current) {
        fittedRef.current = true;
        prevSizeRef.current = { w, h };
        setView(computeFitView(w, h, worldM));
        return;
      }
      const prev = prevSizeRef.current;
      if (prev.w === w && prev.h === h) return;
      prevSizeRef.current = { w, h };
      setView((cur) => {
        const minP = computeMinPxPerM(w, h, worldM);
        const centerX = (prev.w / 2 - cur.tx) / cur.pxPerM;
        const centerZ = worldM - (prev.h / 2 - cur.ty) / cur.pxPerM;
        const nextP = Math.min(MAX_PX_PER_M, Math.max(minP, cur.pxPerM));
        return {
          pxPerM: nextP,
          tx: w / 2 - centerX * nextP,
          ty: h / 2 - (worldM - centerZ) * nextP,
        };
      });
    };

    applyMeasure(el.clientWidth, el.clientHeight);
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        applyMeasure(entry.contentRect.width, entry.contentRect.height);
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Limpiar listeners globales si se desmonta durante un arrastre.
  useEffect(() => {
    return () => {
      cleanupDragRef.current?.();
      cleanupDragRef.current = null;
    };
  }, []);

  // Rueda: zoom centrado en el cursor (passive: false para impedir scroll).
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const vx = e.clientX - rect.left;
      const vy = e.clientY - rect.top;
      const factor = e.deltaY < 0 ? 1.2 : 1 / 1.2;
      setView((cur) => {
        const minP = computeMinPxPerM(rect.width, rect.height, worldSizeRef.current);
        const nextP = Math.min(MAX_PX_PER_M, Math.max(minP, cur.pxPerM * factor));
        if (nextP === cur.pxPerM) return cur;
        const ratio = nextP / cur.pxPerM;
        return {
          pxPerM: nextP,
          tx: vx - (vx - cur.tx) * ratio,
          ty: vy - (vy - cur.ty) * ratio,
        };
      });
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  const entities = doc?.entities ?? [];

  const orderedEntities = useMemo(() => {
    const list: SceneEntity[] = [];
    for (const kind of KIND_ORDER) {
      for (const e of entities) {
        if (e.kind === kind) list.push(e);
      }
    }
    return list;
  }, [entities]);

  const gridLines = useMemo(() => {
    const xs: number[] = [];
    for (let m = GRID_STEP_M; m < worldSizeM; m += GRID_STEP_M) {
      xs.push(m);
    }
    return xs;
  }, [worldSizeM]);

  const clientToWorld = (clientX: number, clientY: number): { x: number; z: number } | null => {
    const el = viewportRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const vx = clientX - rect.left;
    const vy = clientY - rect.top;
    const cur = viewRef.current;
    const worldM = worldSizeRef.current;
    return {
      x: (vx - cur.tx) / cur.pxPerM,
      z: worldM - (vy - cur.ty) / cur.pxPerM,
    };
  };

  const handleViewportPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const pt = clientToWorld(e.clientX, e.clientY);
    if (pt && pt.x >= 0 && pt.x <= worldSizeM && pt.z >= 0 && pt.z <= worldSizeM) {
      setCursorWorld(pt);
    } else {
      setCursorWorld(null);
    }
  };

  const handleViewportPointerLeave = () => {
    setCursorWorld(null);
  };

  const handleViewportContextMenu = (e: React.MouseEvent<HTMLDivElement>) => {
    if (getState().placingItem) {
      e.preventDefault();
      setState({ placingItem: null });
    }
  };

  const handleViewportPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button === 2) {
      if (getState().placingItem) {
        e.preventDefault();
        setState({ placingItem: null });
      }
      return;
    }
    if (e.button !== 0) return;

    const st = getState();
    if (st.placingItem) {
      if (st.sinBackend) return;
      // Con objeto armado, el clic coloca al soltar: un arrastre (> 3 px) desplaza el mapa y no crea nada.
      cleanupDragRef.current?.();
      const startX = e.clientX;
      const startY = e.clientY;
      const origTx = viewRef.current.tx;
      const origTy = viewRef.current.ty;
      let moved = false;

      const onMove = (ev: PointerEvent) => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        if (!moved && Math.hypot(dx, dy) <= 3) return;
        moved = true;
        setView((cur) => ({
          ...cur,
          tx: origTx + dx,
          ty: origTy + dy,
        }));
      };

      const cleanup = () => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onCancel);
        if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
      };

      const onCancel = () => {
        cleanup();
      };

      const onUp = (ev: PointerEvent) => {
        cleanup();
        if (moved) return;
        const cur = getState();
        if (!cur.placingItem || cur.sinBackend) return;
        const pt = clientToWorld(ev.clientX, ev.clientY);
        if (!pt || pt.x < 0 || pt.x > worldSizeRef.current || pt.z < 0 || pt.z > worldSizeRef.current) {
          return;
        }
        void placeSelectedCatalogItem({
          x: round1(pt.x),
          z: round1(pt.z),
          keepArmed: ev.ctrlKey || ev.metaKey,
        });
      };

      cleanupDragRef.current = cleanup;
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onCancel);
      return;
    }

    // Arrastrar en vacío = desplazar el mapa.
    cleanupDragRef.current?.();
    const startX = e.clientX;
    const startY = e.clientY;
    const origTx = viewRef.current.tx;
    const origTy = viewRef.current.ty;

    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX;
      const dy = ev.clientY - startY;
      setView((cur) => ({
        ...cur,
        tx: origTx + dx,
        ty: origTy + dy,
      }));
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
    };

    const onUp = () => {
      cleanup();
    };

    cleanupDragRef.current = cleanup;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  };

  const handleMarkerPointerDown = (e: React.PointerEvent<HTMLDivElement>, ent: SceneEntity) => {
    // Si hay objeto armado para colocar, dejar pasar el clic al visor.
    if (getState().placingItem) return;
    if (e.button !== 0) return;
    e.stopPropagation();

    const curSelected = getState().selectedIds;

    if (e.shiftKey && lastClickedIdRef.current && lastClickedIdRef.current !== 'ambiente') {
      const ids = orderedEntities.map((item) => item.id);
      const a = ids.indexOf(lastClickedIdRef.current);
      const b = ids.indexOf(ent.id);
      if (a !== -1 && b !== -1) {
        const [lo, hi] = a <= b ? [a, b] : [b, a];
        setState({ selectedIds: ids.slice(lo, hi + 1) });
        return;
      }
    }

    if (e.ctrlKey || e.metaKey) {
      const withoutAmb = curSelected.filter((x) => x !== 'ambiente');
      const exists = withoutAmb.includes(ent.id);
      const next = exists ? withoutAmb.filter((x) => x !== ent.id) : [...withoutAmb, ent.id];
      lastClickedIdRef.current = ent.id;
      setState({ selectedIds: next });
      return;
    }

    lastClickedIdRef.current = ent.id;
    if (!(curSelected.length === 1 && curSelected[0] === ent.id)) {
      setState({ selectedIds: [ent.id] });
    }

    if (getState().sinBackend) return;

    cleanupDragRef.current?.();
    const startX = e.clientX;
    const startY = e.clientY;
    const origX = ent.x;
    const origZ = ent.z;
    let moved = false;
    let latestX = origX;
    let latestZ = origZ;

    const onMove = (ev: PointerEvent) => {
      const dxPx = ev.clientX - startX;
      const dyPx = ev.clientY - startY;
      if (!moved && Math.hypot(dxPx, dyPx) < 3) return;
      moved = true;
      const pxPerM = viewRef.current.pxPerM;
      const worldM = worldSizeRef.current;
      const nx = round1(clamp(origX + dxPx / pxPerM, 0, worldM));
      const nz = round1(clamp(origZ - dyPx / pxPerM, 0, worldM));
      latestX = nx;
      latestZ = nz;
      setDragging({ id: ent.id, x: nx, z: nz });
      setCursorWorld({ x: nx, z: nz });
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
      if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
    };

    const onCancel = () => {
      cleanup();
      setDragging(null);
    };

    const onUp = () => {
      cleanup();
      setDragging(null);
      if (!moved) return;
      const finalX = latestX;
      const finalZ = latestZ;
      const entId = ent.id;
      const entName = ent.name;
      void commitSceneOps(`Mover ${entName}`, () => {
        const cur = getState().doc?.entities.find((item) => item.id === entId);
        if (!cur) return NO_CHANGE;
        if (cur.x === finalX && cur.z === finalZ) return NO_CHANGE;
        return [
          {
            name: 'entity.move',
            target: entId,
            args: { x: finalX, z: finalZ },
          },
        ];
      });
    };

    cleanupDragRef.current = cleanup;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
  };

  const isReady = mapStatus === 'image-ready' || mapStatus === 'grid';
  const showImage = mapStatus === 'image-loading' || mapStatus === 'image-ready';
  const worldScale = (worldSizeM * view.pxPerM) / WORLD_LAYER_PX;

  return (
    <div
      className="panel map-panel"
      data-panel="mapa"
      data-map-ready={isReady ? '1' : undefined}
    >
      {mapStatus === 'grid' ? (
        <div className="map-notice" data-map-notice="missing" role="status">
          Sin imagen del mapa. Genérala con <code>python tools/mapa_satelite.py</code> en
          DayZSandbox_dev y recarga.
        </div>
      ) : null}

      <div
        ref={viewportRef}
        className={`map-viewport${placingItem && !sinBackend ? ' placing' : ''}`}
        data-map-viewport="1"
        onPointerMove={handleViewportPointerMove}
        onPointerLeave={handleViewportPointerLeave}
        onPointerDown={handleViewportPointerDown}
        onContextMenu={handleViewportContextMenu}
      >
        <div
          className="map-world"
          data-map-world="1"
          style={{
            transform: `translate(${view.tx}px, ${view.ty}px) scale(${worldScale})`,
          }}
        >
          {showImage ? (
            <img
              ref={imgRef}
              className="map-img"
              src="/api/map/image"
              alt="Mapa satélite de Chernarus"
              draggable={false}
              onLoad={() => setMapStatus('image-ready')}
              onError={() => setMapStatus('grid')}
            />
          ) : (
            <svg
              className="map-grid-svg"
              data-map-grid="1"
              viewBox={`0 0 ${worldSizeM} ${worldSizeM}`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <rect
                className="map-grid-bg"
                x={0}
                y={0}
                width={worldSizeM}
                height={worldSizeM}
              />
              {gridLines.map((m) => (
                <React.Fragment key={m}>
                  <line
                    className="map-grid-line"
                    x1={m}
                    y1={0}
                    x2={m}
                    y2={worldSizeM}
                    vectorEffect="non-scaling-stroke"
                  />
                  <line
                    className="map-grid-line"
                    x1={0}
                    y1={worldSizeM - m}
                    x2={worldSizeM}
                    y2={worldSizeM - m}
                    vectorEffect="non-scaling-stroke"
                  />
                </React.Fragment>
              ))}
              <rect
                className="map-grid-border"
                x={0}
                y={0}
                width={worldSizeM}
                height={worldSizeM}
                vectorEffect="non-scaling-stroke"
              />
            </svg>
          )}
        </div>

        <div className="map-overlay" data-map-overlay="1">
          {entities.map((ent) => {
            if (ent.kind !== 'actor' || !Array.isArray(ent.marks) || ent.marks.length === 0) {
              return null;
            }
            const isSelected = selectedIds.includes(ent.id);
            return ent.marks.map((mark, idx) => {
              const mx = view.tx + mark.x * view.pxPerM;
              const my = view.ty + (worldSizeM - mark.z) * view.pxPerM;
              return (
                <div
                  key={`${ent.id}-mark-${idx}`}
                  className={`map-actor-mark${isSelected ? ' selected' : ''}`}
                  data-actor-mark={`${ent.id}:${idx + 1}`}
                  title={`${ent.name} · Marca ${idx + 1} (${fmtCoord(mark.x)}, ${fmtCoord(mark.z)})`}
                  style={{ transform: `translate(${mx}px, ${my}px)` }}
                />
              );
            });
          })}

          {entities.map((ent) => {
            const isSelected = selectedIds.includes(ent.id);
            const isDraggingThis = dragging?.id === ent.id;
            const ex = isDraggingThis ? dragging.x : ent.x;
            const ez = isDraggingThis ? dragging.z : ent.z;
            const sx = view.tx + ex * view.pxPerM;
            const sy = view.ty + (worldSizeM - ez) * view.pxPerM;
            return (
              <div
                key={ent.id}
                className={`map-marker kind-${ent.kind}${isSelected ? ' selected' : ''}${isDraggingThis ? ' dragging' : ''}`}
                data-entity-id={ent.id}
                data-kind={ent.kind}
                aria-selected={isSelected}
                title={`${ent.name} (${fmtCoord(ex)}, ${fmtCoord(ez)})`}
                style={{ transform: `translate(${sx}px, ${sy}px)` }}
                onPointerDown={(e) => handleMarkerPointerDown(e, ent)}
              />
            );
          })}
        </div>
      </div>

      <div className="map-bar" data-map-bar="1">
        <span className="mono map-coords" data-map-coords="1">
          {cursorWorld
            ? `X ${fmtCoord(cursorWorld.x)} · Z ${fmtCoord(cursorWorld.z)}`
            : 'X — · Z —'}
        </span>
        <span className="mono map-scale" data-map-scale="1">
          {fmtScale(view.pxPerM)}
        </span>
      </div>
    </div>
  );
}
