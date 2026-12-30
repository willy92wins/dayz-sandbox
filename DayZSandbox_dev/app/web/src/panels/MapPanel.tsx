import { decimal, tr } from '../i18n';
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { EntityKind, SceneEntity } from '../types';
import {
  commitSceneOps,
  getState,
  handleSessionExpired,
  NO_CHANGE,
  placeSelectedCatalogItem,
  setState,
  subscribeStore,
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

function readWorldSize(meta: MapMeta | null): number | null {
  if (
    meta &&
    typeof meta.world_size_m === 'number' &&
    Number.isFinite(meta.world_size_m) &&
    meta.world_size_m > 0
  ) {
    return meta.world_size_m;
  }
  return null;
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
  return decimal(v.toFixed(1));
}

function fmtScale(pxPerM: number): string {
  if (!Number.isFinite(pxPerM) || pxPerM <= 0) return '—';
  const mPerPx = 1 / pxPerM;
  if (mPerPx >= 10) return `${Math.round(mPerPx)} m/px`;
  return `${decimal(mPerPx.toFixed(1))} m/px`;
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
  const { doc, selectedIds, placingItem, sinBackend, gameServer } = useStudioStore();

  const [mapStatus, setMapStatus] = useState<'loading' | 'image-loading' | 'image-ready' | 'grid'>(
    'loading'
  );
  const [imageRequestKey, setImageRequestKey] = useState<number>(0);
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
  const prevWorldSizeRef = useRef<number>(worldSizeM);
  const mapRequestIdRef = useRef<number>(0);
  const authorityResolvedRef = useRef<boolean>(false);
  const liveValidationIdRef = useRef<number>(0);
  const imageRequestIdRef = useRef<number>(0);
  const prevGameServerRef = useRef<boolean | null>(gameServer);
  const lastClickedIdRef = useRef<string | null>(null);
  const cleanupDragRef = useRef<(() => void) | null>(null);
  const ignoredPointerDownRef = useRef<PointerEvent | null>(null);
  // Contactos apoyados ahora mismo (pointerId). Un gesto armado solo arranca con un único
  // contacto: tras cancelar un gesto por un segundo dedo, el bloqueo dura hasta que se
  // levanten todos (revisión de Sol, ronda 2 de la #67).
  const activePointersRef = useRef<Set<number>>(new Set());

  viewRef.current = view;
  worldSizeRef.current = worldSizeM;

  // Seguimiento de contactos apoyados. Un pointerdown primario (sin otros contactos según
  // el navegador) vacía el registro, así que una suelta perdida no bloquea para siempre.
  useEffect(() => {
    const active = activePointersRef.current;
    const onDown = (ev: PointerEvent) => {
      if (ev.isPrimary) active.clear();
      active.add(ev.pointerId);
    };
    const onEnd = (ev: PointerEvent) => {
      active.delete(ev.pointerId);
    };
    const onMove = (ev: PointerEvent) => {
      if (ev.buttons === 0) active.delete(ev.pointerId);
    };
    const onBlur = () => active.clear();
    window.addEventListener('pointerdown', onDown, true);
    window.addEventListener('pointerup', onEnd, true);
    window.addEventListener('pointercancel', onEnd, true);
    window.addEventListener('pointermove', onMove, true);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('pointerdown', onDown, true);
      window.removeEventListener('pointerup', onEnd, true);
      window.removeEventListener('pointercancel', onEnd, true);
      window.removeEventListener('pointermove', onMove, true);
      window.removeEventListener('blur', onBlur);
      active.clear();
    };
  }, []);

  const loadMap = (live: boolean) => {
    const requestId = ++mapRequestIdRef.current;
    const liveValidationId = live ? ++liveValidationIdRef.current : null;
    if (live && !authorityResolvedRef.current) {
      imageRequestIdRef.current += 1;
      setMapStatus('loading');
    }
    const isLiveRequestCurrent = () =>
      liveValidationId === null ||
      (liveValidationIdRef.current === liveValidationId &&
        getState().gameServer === true);
    fetch('/api/map', { credentials: 'same-origin' })
      .then(async (res) => {
        if (requestId !== mapRequestIdRef.current) return;
        if (res.status === 401) {
          handleSessionExpired();
          return;
        }
        if (res.status === 200 || res.status === 404) {
          const meta = (await res.json().catch(() => null)) as MapMeta | null;
          if (requestId !== mapRequestIdRef.current) return;
          if (!isLiveRequestCurrent()) return;
          const size = readWorldSize(meta);
          if (size !== null) {
            if (live) authorityResolvedRef.current = true;
            setWorldSizeM(size);
          } else if (res.status === 404 && live && !authorityResolvedRef.current) {
            setWorldSizeM(DEFAULT_WORLD_M);
          }
          if (res.status === 200) {
            const nextImageRequestId = imageRequestIdRef.current + 1;
            imageRequestIdRef.current = nextImageRequestId;
            setImageRequestKey(nextImageRequestId);
            setMapStatus('image-loading');
          } else {
            setMapStatus('grid');
          }
          return;
        }
        if (!isLiveRequestCurrent()) return;
        setMapStatus('grid');
      })
      .catch(() => {
        if (requestId !== mapRequestIdRef.current) return;
        if (!isLiveRequestCurrent()) return;
        setMapStatus('grid');
      });
  };

  // Consultar metadatos del mapa al montar y, si la autoridad sigue sin resolver,
  // cuando el servidor de juego pasa a estar vivo.
  useEffect(() => {
    loadMap(gameServer === true);
    return () => {
      mapRequestIdRef.current += 1;
    };
  }, []);

  useEffect(() => {
    const prev = prevGameServerRef.current;
    prevGameServerRef.current = gameServer;
    if (gameServer !== true) {
      liveValidationIdRef.current += 1;
      if (prev === true && !authorityResolvedRef.current) {
        loadMap(false);
      }
    }
    if (gameServer === true && prev !== true && !authorityResolvedRef.current) {
      loadMap(true);
    }
  }, [gameServer]);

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

  // Reajustar si cambia el tamaño de mundo conocido después de medir el visor.
  useLayoutEffect(() => {
    if (prevWorldSizeRef.current === worldSizeM) return;
    prevWorldSizeRef.current = worldSizeM;
    const el = viewportRef.current;
    if (!el) {
      fittedRef.current = false;
      return;
    }
    const w = el.clientWidth;
    const h = el.clientHeight;
    if (w <= 0 || h <= 0) {
      fittedRef.current = false;
      return;
    }
    fittedRef.current = true;
    prevSizeRef.current = { w, h };
    setView(computeFitView(w, h, worldSizeM));
  }, [worldSizeM]);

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
    cleanupDragRef.current?.();
    if (getState().placingItem) {
      e.preventDefault();
      setState({ placingItem: null });
    }
  };

  const handleViewportPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button === 2) {
      cleanupDragRef.current?.();
      if (getState().placingItem) {
        e.preventDefault();
        setState({ placingItem: null });
      }
      return;
    }
    if (ignoredPointerDownRef.current === e.nativeEvent) {
      ignoredPointerDownRef.current = null;
      return;
    }
    ignoredPointerDownRef.current = null;
    if (e.button !== 0) return;

    const st = getState();
    if (st.placingItem) {
      if (st.sinBackend) return;
      // Otro contacto sigue apoyado (p. ej. el primer dedo de un gesto cancelado): no se
      // arranca un gesto de colocación hasta que se levanten todos.
      const others = activePointersRef.current;
      if (others.size > 1 || (others.size === 1 && !others.has(e.pointerId))) return;
      // Con objeto armado, el clic coloca al soltar: un arrastre (> 3 px) desplaza el mapa y no crea nada.
      // El gesto pertenece a un solo puntero (pointerId) y se cancela ante segundo puntero,
      // botón derecho, desarmado/cambio de clase o pérdida de suelta (buttons === 0 / blur).
      cleanupDragRef.current?.();
      const pointerId = e.pointerId;
      const armedItem = st.placingItem;
      const captureEl = viewportRef.current;
      const startX = e.clientX;
      const startY = e.clientY;
      const origTx = viewRef.current.tx;
      const origTy = viewRef.current.ty;
      let moved = false;
      let active = true;

      if (captureEl) {
        try {
          captureEl.setPointerCapture(pointerId);
        } catch {
          // Punteros sintéticos sin captura activa en el navegador
        }
      }

      const onMove = (ev: PointerEvent) => {
        if (!active || ev.pointerId !== pointerId) return;
        if (ev.buttons === 0 || ev.button === 2 || (ev.buttons & 2) !== 0) {
          cleanup();
          return;
        }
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

      const onWindowPointerDown = (ev: PointerEvent) => {
        if (!active) return;
        ignoredPointerDownRef.current = ev;
        cleanup();
      };

      const onWindowMouseDown = (ev: MouseEvent) => {
        if (!active) return;
        if (ev.button === 2) {
          cleanup();
        }
      };

      const onWindowContextMenu = () => {
        if (!active) return;
        cleanup();
      };

      const onBlur = () => {
        if (!active) return;
        cleanup();
      };

      const unsubscribe = subscribeStore(() => {
        if (!active) return;
        const cur = getState();
        if (cur.placingItem !== armedItem || cur.sinBackend) {
          cleanup();
        }
      });

      const cleanup = () => {
        if (!active) return;
        active = false;
        unsubscribe();
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onCancel);
        window.removeEventListener('pointerdown', onWindowPointerDown, true);
        window.removeEventListener('mousedown', onWindowMouseDown, true);
        window.removeEventListener('contextmenu', onWindowContextMenu, true);
        window.removeEventListener('blur', onBlur);
        if (captureEl) {
          try {
            if (captureEl.hasPointerCapture(pointerId)) {
              captureEl.releasePointerCapture(pointerId);
            }
          } catch {
            // ignorar si el puntero ya no tiene captura
          }
        }
        if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
      };

      const onCancel = (ev: PointerEvent) => {
        if (!active || ev.pointerId !== pointerId) return;
        cleanup();
      };

      const onUp = (ev: PointerEvent) => {
        if (!active || ev.pointerId !== pointerId) return;
        cleanup();
        if (moved || ev.button !== 0) return;
        const cur = getState();
        if (
          !cur.placingItem ||
          cur.placingItem !== armedItem ||
          cur.placingItem.kind !== armedItem.kind ||
          cur.placingItem.cls !== armedItem.cls ||
          cur.sinBackend
        ) {
          return;
        }
        const el = viewportRef.current;
        if (!el) return;
        const rect = el.getBoundingClientRect();
        if (
          rect.width <= 0 ||
          rect.height <= 0 ||
          ev.clientX < rect.left ||
          ev.clientX >= rect.right ||
          ev.clientY < rect.top ||
          ev.clientY >= rect.bottom
        ) {
          return;
        }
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
      window.addEventListener('pointerdown', onWindowPointerDown, true);
      window.addEventListener('mousedown', onWindowMouseDown, true);
      window.addEventListener('contextmenu', onWindowContextMenu, true);
      window.addEventListener('blur', onBlur);
      return;
    }

    // Arrastrar en vacío = desplazar el mapa.
    cleanupDragRef.current?.();
    const pointerId = e.pointerId;
    const captureEl = viewportRef.current;
    const startX = e.clientX;
    const startY = e.clientY;
    const origTx = viewRef.current.tx;
    const origTy = viewRef.current.ty;

    if (captureEl) {
      try {
        captureEl.setPointerCapture(pointerId);
      } catch {
        // ignorar
      }
    }

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (ev.buttons === 0) {
        cleanup();
        return;
      }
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
      window.removeEventListener('blur', onBlur);
      if (captureEl) {
        try {
          if (captureEl.hasPointerCapture(pointerId)) {
            captureEl.releasePointerCapture(pointerId);
          }
        } catch {
          // ignorar
        }
      }
      if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
    };

    const onBlur = () => {
      cleanup();
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
    };

    cleanupDragRef.current = cleanup;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onBlur);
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
    const pointerId = e.pointerId;
    const captureEl = e.currentTarget;
    const startX = e.clientX;
    const startY = e.clientY;
    const origX = ent.x;
    const origZ = ent.z;
    let moved = false;
    let latestX = origX;
    let latestZ = origZ;

    try {
      captureEl.setPointerCapture(pointerId);
    } catch {
      // ignorar en punteros sintéticos
    }

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (ev.buttons === 0) {
        cleanup();
        return;
      }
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
      window.removeEventListener('blur', onBlur);
      try {
        if (captureEl.hasPointerCapture(pointerId)) {
          captureEl.releasePointerCapture(pointerId);
        }
      } catch {
        // ignorar
      }
      setDragging(null);
      if (cleanupDragRef.current === cleanup) cleanupDragRef.current = null;
    };

    const onBlur = () => {
      cleanup();
    };

    const onCancel = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cleanup();
      if (!moved) return;
      const finalX = latestX;
      const finalZ = latestZ;
      const entId = ent.id;
      const entName = ent.name;
      void commitSceneOps(tr('Mover {0}', entName), () => {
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
    window.addEventListener('blur', onBlur);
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
          {tr('Sin imagen del mapa. Genérala con')} <code>python tools/mapa_satelite.py</code> {tr('en DayZSandbox_dev y recarga.')}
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
              key={imageRequestKey}
              ref={imgRef}
              className="map-img"
              src={`/api/map/image?v=${imageRequestKey}`}
              alt={tr('Mapa satélite')}
              draggable={false}
              onLoad={() => {
                if (imageRequestKey === imageRequestIdRef.current) setMapStatus('image-ready');
              }}
              onError={() => {
                if (imageRequestKey === imageRequestIdRef.current) setMapStatus('grid');
              }}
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
                  title={tr('{0} · Marca {1} ({2}, {3})', ent.name, idx + 1, fmtCoord(mark.x), fmtCoord(mark.z))}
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
