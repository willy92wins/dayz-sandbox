import { LANG, LANGS, setLang, tr, trMsg } from './i18n';
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FunctionComponent } from "react";
import {
  DockviewReact,
  type DockviewReadyEvent,
  type IDockviewPanelHeaderProps,
  type IDockviewPanelProps,
} from "dockview-react";
import { FIRST_SCENE_ID, GuideBar } from "./GuideBar";
import { AddPanel } from "./panels/AddPanel";
import { ActivityPanel } from "./panels/ActivityPanel";
import { HierarchyPanel } from "./panels/HierarchyPanel";
import { CamerasPanel } from "./panels/CamerasPanel";
import { TakesPanel } from "./panels/TakesPanel";
import { PreparationPanel } from "./panels/PreparationPanel";
import { MapPreviewPanel } from "./panels/MapPreviewPanel";
import { MapPanel } from "./panels/MapPanel";
import { PropertiesPanel, confirmActiveFieldBeforeApply } from "./panels/PropertiesPanel";
import { ValidationPanel } from "./panels/ValidationPanel";
import { AiPanel } from "./panels/AiPanel";
import { HistoryPanel } from "./panels/HistoryPanel";
import {
  aiAgeNow,
  aiLightText,
  dismissCoeditNotice,
  formatAgo,
  loadHistory,
  onAiStateEvent,
  onApplyRequestEvent,
  onCommitEvent,
  pruneAiTouched,
  refreshCoedit,
  resetCoedit,
  useCoedit,
  type BatchRecord,
} from "./coedit";
import {
  ACTIONS,
  BROWSER_RESERVED_COMBOS,
  comboOf,
  findConflict,
  isValidCombo,
  keyLabel,
  type ShortcutActionDef,
} from "./shortcuts";
import {
  PANEL_TITLES,
  getAllowedPanelsForMode,
  toggleStudioPanel,
} from "./layout";
import {
  applyCurrentModePropsLeftPreset,
  applyLayoutToDockview,
  copySelectedCoordinates,
  deleteSelectedEntities,
  duplicateSelectedEntity,
  fetchAuthoritativeScene,
  fetchTakeLive,
  getDockviewApi,
  getState,
  goTake,
  handleDockviewLayoutChange,
  handleOpStateEvent,
  handleSnapshotEvent,
  loadInitialStudioData,
  markBackendAlive,
  markBackendDown,
  openPropertiesAndFocus,
  placeSelectedCatalogItem,
  prepareTake,
  releaseActiveLeaseOnUnmount,
  resetAllShortcutsToDefault,
  resetCurrentModeLayoutToFactory,
  resetStudioState,
  setDockviewApi,
  setFlash,
  setState,
  stopTake,
  switchStudioMode,
  takeControls,
  triggerApplyScene,
  triggerResetScene,
  triggerUndoRedo,
  updateShortcutBinding,
  useStudioStore,
} from "./store";
import type { StudioPanelId } from "./types";

type PanelComponent = FunctionComponent<IDockviewPanelProps>;

const PANEL_COMPONENTS: Record<string, PanelComponent> = {
  jerarquia: HierarchyPanel,
  mapa: MapPanel,
  propiedades: PropertiesPanel,
  anadir: AddPanel,
  actividad: ActivityPanel,
  validacion: ValidationPanel,
  historial: HistoryPanel,
  ia: AiPanel,
  camaras: CamerasPanel,
  tomas: TakesPanel,
  preparacion: PreparationPanel,
  "vista-previa": MapPreviewPanel,
};

function StudioTab({ api }: IDockviewPanelHeaderProps) {
  // Se suscribe al título como la pestaña de serie de dockview-react (useTitle): sin esto, un
  // setTitle (la cuenta de Actividad, §5.4) no se repinta.
  const [title, setTitle] = useState(api.title ?? "");
  useEffect(() => {
    const disposable = api.onDidTitleChange((event) => {
      setTitle(event.title ?? "");
    });
    if (title !== (api.title ?? "")) setTitle(api.title ?? "");
    return () => {
      disposable.dispose();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);
  return <span className="studio-tab">{title}</span>;
}

const TAB_COMPONENTS: Record<string, FunctionComponent<IDockviewPanelHeaderProps>> = {
  studioTab: StudioTab,
};

interface ConflictState {
  actionId: string;
  combo: string;
  other: ShortcutActionDef;
}

function formatSaveAge(lastCommitPerfMs: number | null, now: number): string {
  if (lastCommitPerfMs === null) return tr('sin guardar');
  const sec = Math.max(0, Math.floor((now - lastCommitPerfMs) / 1000));
  if (sec <= 59) return tr('hace {0} s', sec);
  const min = Math.floor(sec / 60);
  if (min <= 59) return tr('hace {0} min', min);
  return tr('hace {0} h', Math.floor(min / 60));
}

function formatEventAge(lastEventPerfMs: number, now: number): string {
  const sec = Math.max(0, Math.floor((now - lastEventPerfMs) / 1000));
  if (sec <= 59) return tr('hace {0} s', sec);
  const min = Math.floor(sec / 60);
  if (min <= 59) return tr('hace {0} min', min);
  return tr('hace {0} h', Math.floor(min / 60));
}

// Guía de la primera toma: sale sola con la escena que deja el lanzador, hasta que se cierra.
const GUIDE_KEY = "dsbx_guide";
function readGuide(): string | null {
  try {
    return localStorage.getItem(GUIDE_KEY);
  } catch {
    return null;
  }
}

function isTextField(el: EventTarget | null): boolean {
  const node = el as HTMLElement | null;
  if (!node || !node.tagName) return false;
  const tag = node.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    node.isContentEditable === true
  );
}

export default function App() {
  const st = useStudioStore();
  const co = useCoedit();
  const [password, setPassword] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [capturing, setCapturing] = useState<string | null>(null);
  const [conflict, setConflict] = useState<ConflictState | null>(null);
  const [captureMsg, setCaptureMsg] = useState<string | null>(null);
  const [guide, setGuide] = useState(readGuide);
  const [game, setGame] = useState<{ server: boolean; client: boolean } | null>(null);
  const [queueFresh, setQueueFresh] = useState(false);
  const [sceneCommitWatermark, setSceneCommitWatermark] = useState<{
    docId: string | null;
    rev: number;
  } | null>(null);
  const guideOpen = guide ? guide === "on" : st.docInfo?.doc_id === FIRST_SCENE_ID;
  const showGuide = (open: boolean) => {
    const value = open ? "on" : "off";
    setGuide(value);
    try {
      localStorage.setItem(GUIDE_KEY, value);
    } catch {
      // Sin localStorage vale para esta carga.
    }
  };
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const shortcutsReturnFocus = useRef<HTMLElement | null>(null);

  const expireSession = useCallback(() => {
    releaseActiveLeaseOnUnmount();
    setState({
      view: "login",
      connected: false,
      loginMessage: tr('Sesión caducada: vuelve a entrar'),
    });
  }, []);

  // Entrada (§3.2, P1): csrf en localStorage y GET /api/session.
  useEffect(() => {
    let cancelled = false;
    // El lanzador abre /#ticket=…: un solo uso, y se quita de la barra antes de canjearlo.
    const ticket = /^#ticket=([A-Za-z0-9_-]+)$/.exec(window.location.hash)?.[1];
    if (ticket) {
      window.history.replaceState(null, "", window.location.pathname);
      fetch("/api/session", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ticket }),
      })
        .then(async (res) => {
          if (cancelled) return;
          if (res.status === 200) {
            const data = (await res.json()) as { csrf?: string };
            if (cancelled) return;
            if (data.csrf) localStorage.setItem("csrf", data.csrf);
            resetStudioState();
            void loadInitialStudioData();
          } else {
            setState({ view: "login" });
          }
        })
        .catch(() => {
          if (!cancelled) setState({ view: "login" });
        });
      return () => {
        cancelled = true;
      };
    }
    const csrf = localStorage.getItem("csrf");
    if (!csrf) {
      setState({ view: "login" });
      return;
    }
    fetch("/api/session", { credentials: "same-origin" })
      .then((res) => {
        if (cancelled) return;
        if (res.status === 200) {
          setState({ view: "studio" });
          void loadInitialStudioData();
        } else {
          setState({ view: "login" });
        }
      })
      .catch(() => {
        if (!cancelled) setState({ view: "login" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // SSE y reconexión (P1-P9b).
  useEffect(() => {
    if (st.view !== "studio") {
      setQueueFresh(false);
      setSceneCommitWatermark(null);
      return;
    }
    let cancelled = false;
    let es: EventSource | null = null;
    let retryTimer: number | null = null;
    let sessionAbort: AbortController | null = null;
    let checking = false;
    let lastEventId: number | null = null;

    function close() {
      if (es) {
        es.close();
        es = null;
      }
    }

    function scheduleRetry() {
      if (cancelled) return;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      retryTimer = window.setTimeout(() => {
        retryTimer = null;
        checkSession();
      }, 3000);
    }

    function noteEvent(ev: MessageEvent) {
      const raw = (ev as MessageEvent).lastEventId;
      if (!raw) return;
      const id = Number(raw);
      if (Number.isInteger(id) && id >= 0) lastEventId = id;
    }

    function checkSession() {
      if (cancelled || checking) return;
      checking = true;
      const controller = new AbortController();
      sessionAbort = controller;
      const timer = window.setTimeout(() => controller.abort(), 5000);
      const finish = () => {
        window.clearTimeout(timer);
        if (sessionAbort === controller) sessionAbort = null;
        checking = false;
      };
      fetch("/api/session", { credentials: "same-origin", signal: controller.signal })
        .then((res) => {
          finish();
          if (cancelled) return;
          if (res.status === 401) {
            setQueueFresh(false);
            close();
            expireSession();
          } else {
            start();
          }
        })
        .catch(() => {
          finish();
          if (cancelled) return;
          markBackendDown();
          scheduleRetry();
        });
    }

    function start() {
      if (cancelled) return;
      close();
      setQueueFresh(false);
      const url = lastEventId === null
        ? "/api/events?replay_complete=1"
        : `/api/events?replay_complete=1&last_event_id=${encodeURIComponent(String(lastEventId))}`;
      const src = new EventSource(url);
      es = src;
      src.addEventListener("replay.complete", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        setQueueFresh(true);
      });
      src.addEventListener("snapshot", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        let ok = false;
        try {
          const snap = JSON.parse((ev as MessageEvent).data) as Parameters<
            typeof handleSnapshotEvent
          >[0];
          handleSnapshotEvent(snap);
          if (
            typeof snap.doc_id === "string" &&
            snap.doc_id.length > 0 &&
            typeof snap.rev === "number" &&
            Number.isInteger(snap.rev)
          ) {
            setSceneCommitWatermark((prev) => {
              if (prev !== null && prev.docId !== null && prev.docId !== snap.doc_id) {
                return { docId: snap.doc_id, rev: snap.rev };
              }
              return {
                docId: snap.doc_id,
                rev: prev === null ? snap.rev : Math.max(prev.rev, snap.rev),
              };
            });
          }
          ok = true;
        } catch {
          // evento malformado: se ignora
        }
        if (cancelled || es !== src) return;
        if (ok) setQueueFresh(true);
        void loadHistory();
        void refreshCoedit();
      });
      src.addEventListener("op.state", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        try {
          handleOpStateEvent(
            JSON.parse((ev as MessageEvent).data) as Parameters<
              typeof handleOpStateEvent
            >[0]
          );
        } catch {
          // evento malformado: se ignora
        }
      });
      src.addEventListener("scene.commit", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        void fetchAuthoritativeScene(true);
        try {
          const batch = JSON.parse((ev as MessageEvent).data) as BatchRecord;
          onCommitEvent(batch);
          if (typeof batch.rev === "number" && Number.isInteger(batch.rev)) {
            setSceneCommitWatermark((prev) => ({
              docId: prev?.docId ?? null,
              rev: prev === null ? batch.rev : Math.max(prev.rev, batch.rev),
            }));
          }
        } catch {
          // evento malformado: se ignora
        }
      });
      src.addEventListener("ai.state", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        onAiStateEvent();
      });
      src.addEventListener("apply.request", (ev) => {
        if (cancelled || es !== src) return;
        noteEvent(ev as MessageEvent);
        try {
          onApplyRequestEvent(JSON.parse((ev as MessageEvent).data));
        } catch {
          // evento malformado: se ignora
        }
      });
      src.onopen = () => {
        if (cancelled || es !== src) return;
        markBackendAlive();
        setState({ connected: true });
      };
      src.onerror = () => {
        if (cancelled || es !== src) return;
        setQueueFresh(false);
        setState({ connected: false });
        if (src.readyState === EventSource.CONNECTING) return;
        close();
        scheduleRetry();
      };
    }

    start();
    return () => {
      cancelled = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (sessionAbort) {
        sessionAbort.abort();
        sessionAbort = null;
      }
      setQueueFresh(false);
      close();
    };
  }, [st.view, expireSession]);

  // Sin SSE abierto: sesión y escena cada 3 s (§3.2).
  useEffect(() => {
    if (st.view !== "studio" || st.connected) return;
    let cancelled = false;
    const poll = () => {
      fetch("/api/session", { credentials: "same-origin" })
        .then((res) => {
          if (cancelled) return;
          if (res.status === 401) {
            expireSession();
            return;
          }
          markBackendAlive();
          void fetchAuthoritativeScene(false).then(() => {
            void loadHistory();
            void refreshCoedit();
          });
        })
        .catch(() => {
          if (!cancelled) markBackendDown();
        });
    };
    poll();
    const id = window.setInterval(poll, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [st.view, st.connected, expireSession]);

  useEffect(() => {
    if (st.view !== "studio" || st.mode !== "rodaje") return;
    void fetchTakeLive();
    const timer = window.setInterval(fetchTakeLive, 500);
    return () => window.clearInterval(timer);
  }, [st.view, st.mode]);

  // Servidor y juego: qué hay conectado de verdad. Sin respuesta no se afirma nada.
  useEffect(() => {
    if (st.view !== "studio" || !st.connected) {
      setGame(null);
      if (getState().gameServer !== null) setState({ gameServer: null });
      return;
    }
    let cancelled = false;
    let nextPoll = 0;
    let processedPoll = 0;
    const poll = () => {
      const pollId = ++nextPoll;
      fetch("/api/status", { credentials: "same-origin" })
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null)
        .then((d: { server?: boolean; client?: boolean } | null) => {
          if (cancelled || pollId < processedPoll) return;
          processedPoll = pollId;
          const next = d ? { server: d.server === true, client: d.client === true } : null;
          setGame((cur) =>
            cur === next ||
            (cur !== null &&
              next !== null &&
              cur.server === next.server &&
              cur.client === next.client)
              ? cur
              : next
          );
          const nextServer = next ? next.server : null;
          if (getState().gameServer !== nextServer) setState({ gameServer: nextServer });
        });
    };
    poll();
    const id = window.setInterval(poll, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [st.view, st.connected]);

  // Recalculo de edades (§5.2.3 de F1b-web / P2b).
  useEffect(() => {
    if (st.view !== "studio") return;
    const id = window.setInterval(() => {
      setState((prev) => ({ tick: prev.tick + 1 }));
      pruneAiTouched(performance.now());
    }, 1000);
    return () => window.clearInterval(id);
  }, [st.view]);

  // Vista de coedición (parte 2 §3): al entrar y cada 5 s mientras el estudio está abierto.
  useEffect(() => {
    if (st.view !== "studio") return;
    resetCoedit();
    void refreshCoedit();
    const id = window.setInterval(() => void refreshCoedit(), 5000);
    return () => window.clearInterval(id);
  }, [st.view]);

  // El aviso breve se retira solo.
  useEffect(() => {
    if (!st.flash) return;
    const id = window.setTimeout(() => {
      if (getState().flash === st.flash) setFlash(null);
    }, 4000);
    return () => window.clearTimeout(id);
  }, [st.flash]);

  // Foco del diálogo de atajos y devolución al cerrar.
  useEffect(() => {
    if (st.shortcutsOpen) {
      window.setTimeout(() => dialogRef.current?.focus(), 0);
    } else if (shortcutsReturnFocus.current) {
      shortcutsReturnFocus.current.focus?.();
      shortcutsReturnFocus.current = null;
    }
  }, [st.shortcutsOpen]);

  // Cierre de menú/popover al pulsar fuera.
  useEffect(() => {
    if (!st.toolsMenuOpen && !popoverOpen) return;
    const onDown = (ev: MouseEvent) => {
      const t = ev.target as HTMLElement | null;
      if (t && (t.closest("[data-keep-open]") || t.closest("[data-menu-trigger]"))) return;
      if (st.toolsMenuOpen) setState({ toolsMenuOpen: false });
      setPopoverOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [st.toolsMenuOpen, popoverOpen]);

  // Atajos (§6.2) y captura de teclas del diálogo (§6.4).
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const cur = getState();
      if (cur.view !== "studio") return;
      const target = e.target as HTMLElement | null;

      if (cur.shortcutsOpen) {
        if (e.isComposing || e.keyCode === 229) return;
        if (conflict) {
          if (e.key === "Escape") {
            e.preventDefault();
            setConflict(null);
          }
          return;
        }
        if (capturing) {
          if (e.key === "Escape") {
            e.preventDefault();
            setCapturing(null);
            setCaptureMsg(null);
            return;
          }
          const combo = comboOf(e);
          if (!combo) return;
          e.preventDefault();
          if (!isValidCombo(combo)) {
            const action = ACTIONS.find((a) => a.id === capturing);
            setCaptureMsg(tr('Atajo no válido para {0}', action ? action.name : capturing));
            return;
          }
          if (BROWSER_RESERVED_COMBOS.has(combo)) {
            setCaptureMsg(tr('La atiende el navegador. Elige otra.'));
            return;
          }
          const other = findConflict(cur.keymap, capturing, combo);
          if (other) {
            if (other.mandatory) {
              setCaptureMsg(
                tr('{0} ya es «{1}», que no puede quedarse sin tecla. Elige otra.', keyLabel(combo), other.name)
              );
            } else {
              setConflict({ actionId: capturing, combo, other });
              setCapturing(null);
              setCaptureMsg(null);
            }
            return;
          }
          updateShortcutBinding(capturing, combo);
          setCapturing(null);
          setCaptureMsg(null);
          return;
        }
        if (e.key === "Escape") {
          e.preventDefault();
          setState({ shortcutsOpen: false });
        }
        return;
      }

      const inField = isTextField(target);
      const combo = comboOf(e);

      if (inField) {
        const aplicar = cur.keymap["aplicar"];
        if (combo && aplicar && combo === aplicar) {
          e.preventDefault();
          // Una tecla mantenida no repite Aplicar tampoco desde un campo (§6.2; Sol, F03).
          if (e.repeat) return;
          void (async () => {
            const ok = await confirmActiveFieldBeforeApply();
            if (ok) await triggerApplyScene();
          })();
        }
        return;
      }

      if (!combo) return;

      const bound = ACTIONS.filter((a) => cur.keymap[a.id] === combo);
      const takeAction = cur.mode === "rodaje" ? bound.find((a) => a.ctx === "toma") : undefined;
      const stopOnEscape = takeAction?.id === "parar" && takeControls(cur).canStop;
      if (combo === "Escape" && !stopOnEscape) {
        if (cur.toolsMenuOpen) {
          e.preventDefault();
          setState({ toolsMenuOpen: false });
          return;
        }
        if (popoverOpen) {
          e.preventDefault();
          setPopoverOpen(false);
          return;
        }
        if (cur.placingItem) {
          e.preventDefault();
          setState({ placingItem: null });
          return;
        }
      }

      const active = takeAction ?? bound.find((a) => a.ctx !== "toma");
      if (!active) return;
      if (!takeAction && target?.tagName === "BUTTON" && e.key === " ") return;

      if (e.repeat && (takeAction || ["colocar", "aplicar"].includes(active.id))) {
        e.preventDefault();
        return;
      }

      switch (active.id) {
        case "preparar":
        case "rodar":
        case "parar":
        case "parar-espacio": {
          const { camera, canPrepare, canGo, canStop } = takeControls(cur);
          const take = cur.takeLive?.take;
          if (active.id === "preparar" && canPrepare && camera) {
            e.preventDefault();
            void prepareTake(camera.id);
          } else if (active.id === "rodar" && canGo && take) {
            e.preventDefault();
            void goTake(take.take_id);
          } else if (canStop && take && (active.id === "parar" ||
                     (active.id === "parar-espacio" && take.state === "rodando"))) {
            e.preventDefault();
            void stopTake(take.take_id);
          } else if (active.id === "parar-espacio" && take?.state === "armada" && target?.closest("#take-go")) {
            // Espacio sobre Rodar tampoco arranca la toma armada.
            e.preventDefault();
          }
          return;
        }
        case "colocar":
          if (cur.placingItem && !cur.sinBackend) {
            e.preventDefault();
            void placeSelectedCatalogItem();
          }
          return;
        case "aplicar":
          e.preventDefault();
          void (async () => {
            const ok = await confirmActiveFieldBeforeApply();
            if (ok) await triggerApplyScene();
          })();
          return;
        case "deshacer":
          e.preventDefault();
          void triggerUndoRedo(false);
          return;
        case "rehacer":
          e.preventDefault();
          void triggerUndoRedo(true);
          return;
        case "guardar":
          e.preventDefault();
          setFlash(
            cur.sinBackend
              ? tr('No se puede guardar: no hay backend')
              : tr('Cada cambio se guarda al momento')
          );
          return;
        case "borrar":
          e.preventDefault();
          void deleteSelectedEntities();
          return;
        case "duplicar":
          e.preventDefault();
          void duplicateSelectedEntity();
          return;
        case "seleccionar-todo":
          e.preventDefault();
          setState({ selectedIds: (cur.doc?.entities ?? []).map((x) => x.id) });
          return;
        case "ir-propiedades":
          e.preventDefault();
          openPropertiesAndFocus();
          return;
        case "copiar-coordenadas":
          e.preventDefault();
          copySelectedCoordinates();
          return;
        case "modo-escena":
          e.preventDefault();
          switchStudioMode("escena");
          return;
        case "modo-rodaje":
          e.preventDefault();
          switchStudioMode("rodaje");
          return;
        default:
          return;
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [capturing, conflict, popoverOpen]);

  const { activeOpsCount, failingRows, latestSceneApplyRow } = useMemo(() => {
    let active = 0;
    let failed = 0;
    let latest: (typeof st.rows)[number] | null = null;
    for (const row of st.rows) {
      if (row.state === "pendiente" || row.state === "ejecutando") active += 1;
      if (row.state === "fallido" || row.state === "parcial") failed += 1;
      if (row.verb === "scene.reset") {
        latest = null;
      } else if (
        row.verb === null ||
        row.verb === undefined ||
        row.verb === "scene.apply"
      ) {
        latest = row;
      }
    }
    return { activeOpsCount: active, failingRows: failed, latestSceneApplyRow: latest };
  }, [st.rows]);

  // §5.4: la pestaña de Actividad lleva la cuenta de las órdenes en curso. Solo se toca el
  // título cuando cambia, para no disparar guardados del layout de más.
  useEffect(() => {
    const panel = getDockviewApi()?.getPanel("actividad");
    if (!panel) return;
    const title = activeOpsCount > 0 ? tr('Actividad · {0}', activeOpsCount) : tr('Actividad');
    if (panel.title !== title) panel.api.setTitle(title);
  });

  const onLogin = (e: React.FormEvent) => {
    e.preventDefault();
    if (loginBusy) return;
    setLoginBusy(true);
    fetch("/api/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: password }),
    })
      .then(async (res) => {
        setLoginBusy(false);
        if (res.status === 200) {
          const data = (await res.json()) as { csrf?: string };
          if (data.csrf) localStorage.setItem("csrf", data.csrf);
          setPassword("");
          resetStudioState();
          void loadInitialStudioData();
        } else {
          setState({ loginMessage: tr('Clave no válida') });
        }
      })
      .catch(() => {
        setLoginBusy(false);
        setState({ loginMessage: tr('Clave no válida') });
      });
  };

  const onReady = useCallback((event: DockviewReadyEvent) => {
    setDockviewApi(event.api);
    event.api.onDidLayoutChange(() => {
      handleDockviewLayoutChange();
    });
    const cur = getState();
    applyLayoutToDockview(event.api, cur.mode, cur.layouts[cur.mode]);
  }, []);

  const onDialogKeyDown = (e: React.KeyboardEvent) => {
    if (e.key !== "Tab") return;
    const root = dialogRef.current;
    if (!root) return;
    const focusables = Array.from(
      root.querySelectorAll<HTMLElement>(
        'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      )
    );
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const activeEl = document.activeElement as HTMLElement | null;
    if (e.shiftKey && (activeEl === first || activeEl === root)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && activeEl === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (st.view === "checking") {
    return (
      <main className="page">
        <h1>{tr('Estudio · DayZ Sandbox')}</h1>
        <p>{tr('Cargando…')}</p>
      </main>
    );
  }

  if (st.view === "login") {
    return (
      <main className="page">
        <h1>{tr('Estudio · DayZ Sandbox')}</h1>
        <form onSubmit={onLogin} className="login-form">
          <label htmlFor="human-key">
            {tr('Clave de persona (')}<code>human_key</code> {tr('de')} <code>backend.json</code>)
          </label>
          <input
            id="human-key"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
          />
          <button type="submit" disabled={loginBusy}>
            {tr('Entrar')}
          </button>
          {st.loginMessage ? <p role="alert">{st.loginMessage}</p> : null}
        </form>
        <p>
          {LANGS.filter(([id]) => id !== LANG).map(([id, name]) => (
            <button key={id} type="button" className="btn sm" lang={id} onClick={() => setLang(id)}>
              {name}
            </button>
          ))}
        </p>
      </main>
    );
  }

  const now = performance.now();
  const aiText = aiLightText(st.sinBackend, co, now);
  const aiAge = aiAgeNow(co.view, now);
  const aiDot = aiText === tr('IA en pausa') || aiText === tr('IA editando') || aiText === tr('IA conectada');
  const canUndo = co.view ? co.view.canUndo : false;
  const canRedo = co.view ? co.view.canRedo : false;
  const docName = st.doc?.name ?? (st.docInfo ? tr('Escena') : tr('Sin escena'));

  const latestObservedSceneApply =
    latestSceneApplyRow !== null &&
    latestSceneApplyRow.state === 'observado' &&
    typeof latestSceneApplyRow.rev === 'number' &&
    Number.isFinite(latestSceneApplyRow.rev) &&
    typeof latestSceneApplyRow.hash === 'string' &&
    latestSceneApplyRow.hash.length > 0
      ? { rev: latestSceneApplyRow.rev, hash: latestSceneApplyRow.hash }
      : null;
  const currentSceneDoc =
    st.connected &&
    queueFresh &&
    !st.sinBackend &&
    st.docInfo &&
    typeof st.docInfo.doc_id === 'string' &&
    st.docInfo.doc_id.length > 0 &&
    typeof st.docInfo.rev === 'number' &&
    Number.isFinite(st.docInfo.rev) &&
    typeof st.docInfo.hash === 'string' &&
    st.docInfo.hash.length > 0
      ? st.docInfo
      : null;
  const currentSceneDocCaughtUp =
    currentSceneDoc !== null &&
    (sceneCommitWatermark === null ||
      ((sceneCommitWatermark.docId === null || sceneCommitWatermark.docId === currentSceneDoc.doc_id) &&
        currentSceneDoc.rev >= sceneCommitWatermark.rev));
  const currentSceneApplyMatches =
    currentSceneDocCaughtUp &&
    currentSceneDoc !== null &&
    latestObservedSceneApply !== null &&
    latestObservedSceneApply.rev === currentSceneDoc.rev &&
    latestObservedSceneApply.hash === currentSceneDoc.hash;
  const pendingChanges =
    currentSceneDocCaughtUp &&
    currentSceneDoc !== null &&
    latestObservedSceneApply !== null &&
    currentSceneDoc.rev > latestObservedSceneApply.rev
      ? currentSceneDoc.rev - latestObservedSceneApply.rev
      : 0;
  const pendingLabel = currentSceneApplyMatches
    ? tr('Aplicado y comprobado')
    : pendingChanges > 0
      ? `${pendingChanges} ${pendingChanges === 1 ? tr('cambio sin aplicar') : tr('cambios sin aplicar')}`
      : tr('Sin aplicar');

  const rejectedCount = Object.keys(st.rejectedDrafts).length;
  const applyDisabled =
    !st.docInfo || st.applying || st.sinBackend || rejectedCount > 0;
  const applyTitle = st.sinBackend
    ? tr('Sin conexión con el backend: no se puede aplicar')
    : rejectedCount > 0
    ? tr('Corrige o descarta (Esc) los campos con error antes de aplicar')
    : !st.docInfo
    ? tr('Sin escena cargada')
    : undefined;

  const problemCount = st.validationErrors.length + failingRows;
  const validationText = st.sinBackend
    ? tr('Sin validar')
    : problemCount === 0
    ? tr('Escena sin errores')
    : `${problemCount} ${problemCount === 1 ? tr('problema') : tr('problemas')}`;

  const mode = st.mode;
  const allowedPanels = getAllowedPanelsForMode(mode);
  const api = getDockviewApi();

  const closeShortcuts = () => {
    setCapturing(null);
    setConflict(null);
    setCaptureMsg(null);
    setState({ shortcutsOpen: false });
  };

  return (
    <div className="studio-shell">
      <header className="topbar" data-testid="barra-superior">
        <div className="topbar-left">
          <div className="doc-summary" title={st.docInfo ? `rev ${st.docInfo.rev}` : undefined}>
            <span className="doc-name">{docName}</span>
            <span className="doc-meta">{pendingLabel}</span>
            <span className="doc-meta">
              {formatSaveAge(st.lastCommitPerfMs, now)}
            </span>
          </div>
          <button
            type="button"
            className="btn sm"
            title={canUndo ? tr('Deshacer') : tr('Nada que deshacer')}
            disabled={st.sinBackend || !st.docInfo || !canUndo}
            onClick={() => void triggerUndoRedo(false)}
          >
            {tr('Deshacer')} <kbd>{keyLabel(st.keymap["deshacer"])}</kbd>
          </button>
          <button
            type="button"
            className="btn sm"
            title={canRedo ? tr('Rehacer') : tr('Nada que rehacer')}
            disabled={st.sinBackend || !st.docInfo || !canRedo}
            onClick={() => void triggerUndoRedo(true)}
          >
            {tr('Rehacer')} <kbd>{keyLabel(st.keymap["rehacer"])}</kbd>
          </button>
        </div>

        <div className="topbar-center">
          <div className="mode-switch" role="group" aria-label={tr('Modo')}>
            <button
              type="button"
              aria-pressed={mode === "escena"}
              onClick={() => switchStudioMode("escena")}
            >
              {tr('Escena')} <kbd>{keyLabel(st.keymap["modo-escena"])}</kbd>
            </button>
            <button
              type="button"
              aria-pressed={mode === "rodaje"}
              onClick={() => switchStudioMode("rodaje")}
            >
              {tr('Rodaje')} <kbd>{keyLabel(st.keymap["modo-rodaje"])}</kbd>
            </button>
          </div>
        </div>

        <div className="topbar-right">
          <div data-keep-open data-menu-trigger>
            <button
              type="button"
              className="btn sm"
              disabled={st.sinBackend || st.applying || st.removing}
              aria-haspopup="dialog"
              aria-expanded={popoverOpen}
              onClick={() => setPopoverOpen((v) => !v)}
            >
              {tr('Quitar del juego')}
            </button>
            {popoverOpen ? (
              <div className="menu popover" role="dialog" aria-label={tr('Quitar del juego')}>
                <p className="popover-text">
                  {tr('Quita del juego lo de esta escena. Lo que no sea de la escena no se toca, y el documento no cambia.')}
                </p>
                <div className="popover-actions">
                  <button
                    type="button"
                    className="btn sm danger"
                    onClick={() => {
                      setPopoverOpen(false);
                      void triggerResetScene();
                    }}
                  >
                    {tr('Quitar')}
                  </button>
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => setPopoverOpen(false)}
                  >
                    {tr('Cancelar')}
                  </button>
                </div>
              </div>
            ) : null}
          </div>

          <div data-testid="accion-principal">
            <button
              type="button"
              className="btn primary"
              title={applyTitle}
              disabled={applyDisabled}
              onClick={() => void triggerApplyScene()}
            >
              {tr('Aplicar rev')} {st.docInfo ? st.docInfo.rev : "—"}
            </button>
          </div>

          <div data-menu-trigger>
            <button
              type="button"
              className="btn sm"
              aria-haspopup="menu"
              aria-expanded={st.toolsMenuOpen}
              onClick={() => setState({ toolsMenuOpen: !st.toolsMenuOpen })}
            >
              {tr('Herramientas')}
            </button>
            {st.toolsMenuOpen ? (
              <div className="menu" role="menu" data-keep-open>
                <div className="menu-sec">{tr('Paneles')}</div>
                {allowedPanels.map((id) => (
                  <button
                    key={id}
                    type="button"
                    role="menuitem"
                    className="mi"
                    onClick={() => {
                      if (api) toggleStudioPanel(api, mode, id);
                      setState({ toolsMenuOpen: false });
                    }}
                  >
                    <span>{PANEL_TITLES[id]}</span>
                    <span>{api?.getPanel(id) ? tr('Abierto') : tr('Cerrado')}</span>
                  </button>
                ))}
                <div className="menu-sep" />
                <div className="menu-sec">{tr('Layouts')}</div>
                <button
                  type="button"
                  role="menuitem"
                  className="mi"
                  onClick={() => {
                    resetCurrentModeLayoutToFactory();
                    setState({ toolsMenuOpen: false });
                  }}
                >
                  {tr('De fábrica')}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="mi"
                  onClick={() => {
                    applyCurrentModePropsLeftPreset();
                    setState({ toolsMenuOpen: false });
                  }}
                >
                  {tr('Propiedades a la izquierda')}
                </button>
                <div className="menu-sep" />
                <button
                  type="button"
                  role="menuitem"
                  className="mi"
                  onClick={() => {
                    shortcutsReturnFocus.current =
                      document.activeElement as HTMLElement | null;
                    setState({ shortcutsOpen: true, toolsMenuOpen: false });
                  }}
                >
                  {tr('Atajos de teclado…')}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="mi"
                  onClick={() => {
                    showGuide(true);
                    setState({ toolsMenuOpen: false });
                  }}
                >
                  {tr('Guía: tu primera toma')}
                </button>
                <div className="menu-sep" />
                <div className="menu-sec">{tr('Idioma')}</div>
                {LANGS.map(([id, name]) => (
                  <button
                    key={id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={LANG === id}
                    lang={id}
                    className="mi"
                    onClick={() => (LANG === id ? setState({ toolsMenuOpen: false }) : setLang(id))}
                  >
                    <span>{name}</span>
                    <span>{LANG === id ? '✓' : ''}</span>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </header>

      <div className="notices">
        {guideOpen ? <GuideBar onClose={() => showGuide(false)} /> : null}
        {st.notice ? (
          <div className="notice-strip" role="alert" data-aviso={st.notice.kind}>
            <span>{st.notice.message}</span>
            <button
              type="button"
              className="btn sm"
              onClick={() => setState({ notice: null })}
            >
              {tr('Cerrar')}
            </button>
          </div>
        ) : null}
        {co.notice ? (
          <div className="notice-strip" role="alert" data-aviso={co.notice.kind}>
            <span>{co.notice.message}</span>
            <button type="button" className="btn sm" onClick={() => dismissCoeditNotice()}>
              {tr('Cerrar')}
            </button>
          </div>
        ) : null}
        {st.flash ? (
          <div className="notice-strip" role="status" data-aviso="info">
            <span>{st.flash}</span>
          </div>
        ) : null}
        {st.applyError ? (
          <div className="notice-strip err" role="alert" data-aviso="apply-error">
            <span>
              {st.applyError.code}
              {st.applyError.pointer ? ` · ${st.applyError.pointer}` : ""}
              {st.applyError.msg ? `: ${trMsg(st.applyError.msg)}` : ""}
            </span>
            <button
              type="button"
              className="btn sm"
              onClick={() => setState({ applyError: null })}
            >
              {tr('Cerrar')}
            </button>
          </div>
        ) : null}
      </div>

      <div className="workspace">
        <DockviewReact
          className="dockview-theme-dsbx"
          components={PANEL_COMPONENTS}
          tabComponents={TAB_COMPONENTS}
          disableFloatingGroups
          onReady={onReady}
        />
      </div>

      <footer className="statusbar" data-testid="barra-estado">
        <span className="peer back-label">Backend</span>
        <span className={st.connected ? "peer ok" : "peer warn"}>
          <span className="dot" />
          <span>{st.connected ? tr('Conectado') : tr('Reconectando…')}</span>
        </span>
        <span className="peer stale">{formatEventAge(st.lastEventPerfMs, now)}</span>
        <span className={game?.server ? "peer ok" : "peer stale"} data-testid="luz-servidor">
          <span className="dot" />
          {!game ? tr('Servidor · Sin datos') : game.server ? tr('Servidor · Conectado') : tr('Servidor · Sin conectar')}
        </span>
        <span className={game?.client ? "peer ok" : "peer stale"} data-testid="luz-juego">
          <span className="dot" />
          {!game ? tr('Tu juego · Sin datos') : game.client ? tr('Tu juego · Conectado') : tr('Tu juego · Sin conectar')}
        </span>
        <span
          className={aiDot ? "peer ai" : "peer stale"}
          data-testid="luz-ia"
          title={
            aiAge === null
              ? tr('La IA no ha llamado desde que arrancó el backend')
              : tr('Última llamada de la IA {0}', formatAgo(aiAge))
          }
        >
          {aiDot ? <span className="dot" /> : null}
          <span>
            {aiText}
            {!st.sinBackend && co.view?.granted ? tr(' · puede aplicar y rodar') : ""}
          </span>
        </span>
        <span>{tr('Catálogo:')} {st.catalog?.source ?? "fixture"}</span>
        <span>{validationText}</span>
      </footer>

      {st.shortcutsOpen ? (
        <div className="modal-bg" data-keep-open>
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-label={tr('Atajos de teclado')}
            tabIndex={-1}
            ref={dialogRef}
            onKeyDown={onDialogKeyDown}
          >
            <div className="modal-h">
              <span>{tr('Atajos de teclado')}</span>
              <button type="button" className="btn sm" onClick={closeShortcuts}>
                {tr('Cerrar')}
              </button>
            </div>
            <div className="modal-b">
              <div className="klist" role="list">
                {ACTIONS.map((action) => (
                  <div
                    key={action.id}
                    role="listitem"
                    className="krow"
                    data-action={action.id}
                  >
                    <span>{action.name}</span>
                    <span className="krow-ctx">
                      {action.ctx === "global"
                        ? "global"
                        : action.ctx === "escena"
                        ? "escena"
                        : "toma"}
                    </span>
                    <kbd>{keyLabel(st.keymap[action.id])}</kbd>
                    <button
                      type="button"
                      className="btn sm"
                      aria-label={tr('Cambiar la tecla de {0}', action.name)}
                      onClick={() => {
                        setConflict(null);
                        setCaptureMsg(null);
                        setCapturing(action.id);
                      }}
                    >
                      {tr('Cambiar')}
                    </button>
                  </div>
                ))}
              </div>
              <div id="kconf" className="kconf" hidden={!captureMsg && !conflict && !capturing}>
                {conflict ? (
                  <>
                    <span>
                      {tr('{0} ya es «{1}»', keyLabel(conflict.combo), conflict.other.name)}
                    </span>
                    <span className="kconf-actions">
                      <button
                        type="button"
                        className="btn sm"
                        onClick={() => {
                          updateShortcutBinding(
                            conflict.actionId,
                            conflict.combo,
                            conflict.other.id
                          );
                          setConflict(null);
                        }}
                      >
                        {tr('Reemplazar')}
                      </button>
                      <button
                        type="button"
                        className="btn sm"
                        onClick={() => setConflict(null)}
                      >
                        {tr('Cancelar')}
                      </button>
                    </span>
                  </>
                ) : (
                  <span>
                    {captureMsg ?? tr('Pulsa una tecla…')}
                    {captureMsg && capturing
                      ? ""
                      : ""}
                  </span>
                )}
                {capturing && !conflict ? (
                  <span className="kconf-actions">
                    <button
                      type="button"
                      className="btn sm"
                      onClick={() => {
                        setCapturing(null);
                        setCaptureMsg(null);
                      }}
                    >
                      {tr('Cancelar')}
                    </button>
                  </span>
                ) : null}
              </div>
            </div>
            <div className="modal-f">
              <button
                type="button"
                className="btn sm"
                onClick={() => {
                  resetAllShortcutsToDefault();
                  setCapturing(null);
                  setConflict(null);
                  setCaptureMsg(null);
                }}
              >
                {tr('Restaurar')}
              </button>
              <span className="meta">{tr('Esc cierra el diálogo')}</span>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
