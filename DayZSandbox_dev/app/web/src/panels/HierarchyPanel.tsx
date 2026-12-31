import { tr } from '../i18n';
import React, { useMemo, useRef } from 'react';
import { EntityKind, SceneEntity } from '../types';
import { KindGlyph } from '../icons';
import {
  getDockviewApi,
  setState,
  useStudioStore,
} from '../store';
import { openOrFocusPanel } from '../layout';
import { AI_FRESH_MS, formatAgo, useCoedit } from '../coedit';

const KIND_ORDER: readonly { kind: EntityKind; label: string }[] = [
  { kind: 'objeto', label: tr('Objetos') },
  { kind: 'infectado', label: tr('Infectados') },
  { kind: 'animal', label: tr('Animales') },
  { kind: 'actor', label: tr('Actores') },
];

type HierarchyRow = Pick<SceneEntity, 'id' | 'kind' | 'cls' | 'name'>;

type HierarchyGroup = {
  kind: EntityKind;
  label: string;
  total: number;
  visible: HierarchyRow[];
};

const EMPTY_ENTITIES: readonly SceneEntity[] = [];

export function HierarchyPanel() {
  const { doc, catalog, selectedIds, hierarchyQuery, mode } = useStudioStore();
  const { aiTouched } = useCoedit();
  const now = performance.now();
  const lastClickedIdRef = useRef<string | null>(null);
  const treeRef = useRef<HTMLDivElement | null>(null);

  const entities = doc?.entities ?? EMPTY_ENTITIES;
  const q = useMemo(() => hierarchyQuery.trim().toLowerCase(), [hierarchyQuery]);

  const { groups, orderedEntityIds } = useMemo(() => {
    const nextGroups: HierarchyGroup[] = KIND_ORDER.map(({ kind, label }) => ({
      kind,
      label,
      total: 0,
      visible: [],
    }));
    const groupsByKind = new Map<EntityKind, HierarchyGroup>();
    for (const group of nextGroups) {
      groupsByKind.set(group.kind, group);
    }
    const matchesQuery = (e: SceneEntity): boolean => {
      if (!q) return true;
      return (
        e.name.toLowerCase().includes(q) ||
        e.cls.toLowerCase().includes(q) ||
        e.id.toLowerCase().includes(q)
      );
    };
    for (const e of entities) {
      const group = groupsByKind.get(e.kind);
      if (!group) continue;
      group.total += 1;
      if (matchesQuery(e)) {
        group.visible.push({
          id: e.id,
          kind: group.kind,
          cls: e.cls,
          name: e.name,
        });
      }
    }
    const orderedRows: HierarchyRow[] = [];
    for (const group of nextGroups) {
      for (const row of group.visible) {
        orderedRows.push(row);
      }
    }
    return {
      groups: nextGroups,
      orderedEntityIds: orderedRows.map((row) => row.id),
    };
  }, [entities, q]);

  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const docCameras = doc?.cameras;
  const cameraIds = useMemo(
    () => (docCameras ?? []).map((c) => c.id),
    [docCameras]
  );
  const allTreeItemIds = useMemo(
    () => ['ambiente', ...orderedEntityIds, ...cameraIds],
    [orderedEntityIds, cameraIds]
  );
  const lastClickedId = lastClickedIdRef.current;
  const activeRovingId = useMemo(() => {
    const firstTreeItemId = allTreeItemIds[0] ?? 'ambiente';
    if (selectedIdSet.size === 0) return firstTreeItemId;
    if (
      lastClickedId !== null &&
      selectedIdSet.has(lastClickedId) &&
      allTreeItemIds.includes(lastClickedId)
    ) {
      return lastClickedId;
    }
    return (
      allTreeItemIds.find((id) => selectedIdSet.has(id)) ?? firstTreeItemId
    );
  }, [lastClickedId, selectedIdSet, allTreeItemIds]);

  const focusTreeItem = (id: string) => {
    if (!treeRef.current) return;
    const el = treeRef.current.querySelector<HTMLElement>(
      `[data-tree-id="${CSS.escape(id)}"]`
    );
    if (el) el.focus();
  };

  const handleRowClick = (e: React.MouseEvent, id: string) => {
    if (id === 'ambiente') {
      lastClickedIdRef.current = 'ambiente';
      setState({ selectedIds: ['ambiente'] });
      return;
    }

    if (e.shiftKey && lastClickedIdRef.current && lastClickedIdRef.current !== 'ambiente') {
      const ids = orderedEntityIds;
      const a = ids.indexOf(lastClickedIdRef.current);
      const b = ids.indexOf(id);
      if (a !== -1 && b !== -1) {
        const [lo, hi] = a <= b ? [a, b] : [b, a];
        const range = ids.slice(lo, hi + 1);
        setState({ selectedIds: range });
        return;
      }
    }

    if (e.ctrlKey || e.metaKey) {
      const withoutAmb = selectedIds.filter((x) => x !== 'ambiente');
      const exists = selectedIdSet.has(id);
      const next = exists ? withoutAmb.filter((x) => x !== id) : [...withoutAmb, id];
      lastClickedIdRef.current = id;
      setState({ selectedIds: next });
      return;
    }

    lastClickedIdRef.current = id;
    setState({ selectedIds: [id] });
  };

  const handleTreeKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      e.stopPropagation();
      if (allTreeItemIds.length === 0) return;
      const currentIdx = Math.max(0, allTreeItemIds.indexOf(activeRovingId));
      const nextIdx =
        e.key === 'ArrowDown'
          ? Math.min(allTreeItemIds.length - 1, currentIdx + 1)
          : Math.max(0, currentIdx - 1);
      const nextId = allTreeItemIds[nextIdx];
      lastClickedIdRef.current = nextId;
      setState({ selectedIds: [nextId] });
      focusTreeItem(nextId);
      return;
    }
    // Borrar, Seleccionar todo e Ir a las propiedades no se atienden aquí: los resuelve el mapa
    // común de atajos (App.tsx), que respeta las teclas reasignadas y las acciones sin tecla
    // (revisión de Sol, F02). Este manejador se queda solo con la navegación del árbol.
  };

  const handleOpenAddFirstObject = () => {
    const api = getDockviewApi();
    if (api) {
      openOrFocusPanel(api, mode, 'anadir');
    }
    window.setTimeout(() => {
      const qInput = document.getElementById('libq');
      qInput?.focus();
    }, 40);
  };

  const totalCount = entities.length;

  return (
    <div className="panel" data-panel="jerarquia">
      <div className="panel-header">
        <span>
          {tr('Jerarquía ·')} {totalCount} {totalCount === 1 ? tr('entidad') : tr('entidades')}
        </span>
      </div>
      <div className="worldline">{tr('Sin lectura del juego')}</div>
      <div className="panel-subbar">
        <input
          type="search"
          className="search"
          placeholder={tr('Buscar por nombre o clase')}
          aria-label={tr('Buscar por nombre o clase')}
          value={hierarchyQuery}
          onChange={(e) => setState({ hierarchyQuery: e.target.value })}
        />
      </div>
      <div className="panel-body">
        {totalCount === 0 ? (
          <div className="empty">
            <p>
              <strong>{tr('Esta escena está vacía.')}</strong>
            </p>
            <button type="button" className="btn primary" onClick={handleOpenAddFirstObject}>
              {tr('Añade tu primer objeto')}
            </button>
          </div>
        ) : null}

        <div
          ref={treeRef}
          className="tree"
          role="tree"
          aria-label={tr('Jerarquía')}
          aria-multiselectable="true"
          onKeyDown={handleTreeKeyDown}
        >
          <div
            role="treeitem"
            className="trow"
            data-tree-id="ambiente"
            aria-selected={selectedIdSet.has('ambiente')}
            tabIndex={activeRovingId === 'ambiente' ? 0 : -1}
            onClick={(e) => handleRowClick(e, 'ambiente')}
          >
            <KindGlyph kind="ambiente" />
            <span className="name">{tr('Ambiente')}</span>
          </div>

          {groups.map(({ kind, label, total, visible }) => {
            const cap = catalog?.caps?.[kind];
            const atCap = typeof cap === 'number' && total >= cap;
            return (
              <React.Fragment key={kind}>
                <div className="tgroup" role="presentation">
                  <span>{label}</span>
                  {typeof cap === 'number' ? (
                    <b className={atCap ? 'full' : undefined}>
                      {total} / {cap}
                    </b>
                  ) : (
                    <span>{total}</span>
                  )}
                </div>
                {visible.map((row) => {
                  const isSelected = selectedIdSet.has(row.id);
                  return (
                    <div
                      key={row.id}
                      role="treeitem"
                      className="trow"
                      data-entity-id={row.id}
                      data-tree-id={row.id}
                      aria-selected={isSelected}
                      tabIndex={activeRovingId === row.id ? 0 : -1}
                      onClick={(e) => handleRowClick(e, row.id)}
                    >
                      <KindGlyph kind={row.kind} cls={row.cls} />
                      <span className="name">{row.name}</span>
                      {aiTouched[row.id] !== undefined && now - aiTouched[row.id] < AI_FRESH_MS ? (
                        <span
                          className="ai-b"
                          data-ia-reciente
                          title={tr('Cambiado por la IA hace un momento')}
                        >
                          {tr('IA ·')} {formatAgo(now - aiTouched[row.id])}
                        </span>
                      ) : null}
                    </div>
                  );
                })}
              </React.Fragment>
            );
          })}

          <div className="tgroup" role="presentation">
            <span>{tr('Cámaras')}</span>
            <span>{(doc?.cameras ?? []).length === 0 ? tr('Ninguna') : (doc?.cameras ?? []).length}</span>
          </div>
          {(doc?.cameras ?? []).map((cam) => {
            const isSelected = selectedIdSet.has(cam.id);
            return (
              <div
                key={cam.id}
                role="treeitem"
                className="trow"
                data-cam-id={cam.id}
                data-tree-id={cam.id}
                aria-selected={isSelected}
                tabIndex={activeRovingId === cam.id ? 0 : -1}
                onClick={() => {
                  lastClickedIdRef.current = cam.id;
                  setState({ selectedIds: [cam.id] });
                }}
              >
                <span className="name">{cam.name}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
