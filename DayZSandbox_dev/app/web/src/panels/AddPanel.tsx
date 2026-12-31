import { tr } from '../i18n';
import React, { useMemo, useRef } from 'react';
import { EntityKind } from '../types';
import { KindGlyph, KNOWN_CLASS_NAMES } from '../icons';
import { setFlash, setState, useStudioStore } from '../store';

const TABS: readonly {
  kind: EntityKind;
  label: string;
  singular: string;
}[] = [
  { kind: 'objeto', label: tr('Objetos'), singular: tr('Objeto') },
  { kind: 'infectado', label: tr('Infectados'), singular: tr('Infectado') },
  { kind: 'animal', label: tr('Animales'), singular: tr('Animal') },
  { kind: 'actor', label: tr('Actores'), singular: tr('Actor') },
];

const EMPTY_ENTITIES: { kind: EntityKind }[] = [];
const EMPTY_CLASSES: string[] = [];

export function AddPanel() {
  const {
    doc,
    catalog,
    addCategory,
    addQuery,
    previewItem,
    placingItem,
    sinBackend,
  } = useStudioStore();

  const listRef = useRef<HTMLDivElement | null>(null);

  const entities = doc?.entities ?? EMPTY_ENTITIES;
  const classesForKind = catalog?.classes?.[addCategory] ?? EMPTY_CLASSES;
  const q = addQuery.trim().toLowerCase();

  const filteredClasses = useMemo(() => {
    if (!q) return classesForKind;
    return classesForKind.filter((cls) => {
      const friendly = (KNOWN_CLASS_NAMES[cls] ?? '').toLowerCase();
      return cls.toLowerCase().includes(q) || friendly.includes(q);
    });
  }, [classesForKind, q]);

  const entityCounts = useMemo(() => {
    const counts = new Map<EntityKind, number>();
    for (const e of entities) {
      const kind = e.kind;
      counts.set(kind, (counts.get(kind) ?? 0) + 1);
    }
    return counts;
  }, [entities]);

  const currentCount = entityCounts.get(addCategory) ?? 0;
  const currentCap = catalog?.caps?.[addCategory];
  const atCap = typeof currentCap === 'number' && currentCount >= currentCap;

  const activePreview =
    previewItem && previewItem.kind === addCategory
      ? previewItem
      : filteredClasses[0]
      ? { kind: addCategory, cls: filteredClasses[0] }
      : classesForKind[0]
      ? { kind: addCategory, cls: classesForKind[0] }
      : null;

  const focusItemByIndex = (idx: number) => {
    if (!listRef.current) return;
    const items = listRef.current.querySelectorAll<HTMLElement>('[data-cls]');
    if (idx >= 0 && idx < items.length) {
      items[idx].focus();
    }
  };

  const handleSelectCategory = (kind: EntityKind) => {
    const firstCls = catalog?.classes?.[kind]?.[0] ?? null;
    setState({
      addCategory: kind,
      placingItem: null,
      previewItem: firstCls ? { kind, cls: firstCls } : null,
    });
  };

  const noWardrobes =
    addCategory === 'actor' && (catalog?.wardrobes?.length ?? 0) === 0;

  const handleChooseClass = (cls: string) => {
    if (sinBackend) return;
    if (noWardrobes) return;
    if (atCap) {
      setFlash(tr('Tope de {0} alcanzado ({1} / {2})', tr(addCategory), currentCount, currentCap));
      return;
    }
    setState({
      placingItem: { kind: addCategory, cls },
      previewItem: { kind: addCategory, cls },
    });
  };

  const handleItemKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, idx: number, cls: string) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      focusItemByIndex(Math.min(filteredClasses.length - 1, idx + 1));
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (idx === 0) {
        document.getElementById('libq')?.focus();
      } else {
        focusItemByIndex(idx - 1);
      }
      return;
    }
    if (e.key === ' ' || e.key === 'Spacebar') {
      e.preventDefault();
      e.stopPropagation();
      handleChooseClass(cls);
      return;
    }
    if (e.key === 'Enter') {
      // Prevent native button click on Enter so only the global `colocar` shortcut handles Enter when placingItem is set
      e.preventDefault();
    }
  };

  const previewMetaLabel =
    TABS.find((t) => t.kind === activePreview?.kind)?.singular ??
    activePreview?.kind ??
    '';

  return (
    <div className="panel" data-panel="anadir">
      <div className="lib-tabs" role="tablist" aria-label={tr('Tipo')}>
        {TABS.map((t) => {
          const count = catalog?.classes?.[t.kind]?.length ?? 0;
          const isSelected = addCategory === t.kind;
          return (
            <button
              key={t.kind}
              type="button"
              role="tab"
              className="lib-tab"
              aria-selected={isSelected}
              onClick={() => handleSelectCategory(t.kind)}
            >
              {t.label} {count}
            </button>
          );
        })}
      </div>

      <div className="panel-subbar">
        <input
          id="libq"
          type="search"
          className="search"
          placeholder={tr('Buscar por nombre o clase')}
          aria-label={tr('Buscar en el catálogo')}
          value={addQuery}
          disabled={sinBackend}
          onChange={(e) => setState({ addQuery: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              focusItemByIndex(0);
            } else if (e.key === 'Enter') {
              e.preventDefault();
              e.stopPropagation();
            }
          }}
        />
      </div>

      {placingItem ? (
        <div className="lib-placing-bar" role="status">
          {tr('Colocando')} {placingItem.cls} {tr('· Intro para colocar, Esc para cancelar')}
        </div>
      ) : null}

      {atCap ? (
        <div className="lib-cap-note" role="status">
          {tr('Tope de {0} alcanzado ({1} / {2})', tr(addCategory), currentCount, currentCap)}
        </div>
      ) : null}

      <div className="panel-body">
        {filteredClasses.length === 0 ? (
          <div className="empty">
            <p>
              <strong>{tr('Nada con «{0}»', addQuery)}</strong>
            </p>
            <button
              type="button"
              className="btn sm"
              onClick={() => {
                setState({ addQuery: '' });
                document.getElementById('libq')?.focus();
              }}
            >
              {tr('Limpiar búsqueda')}
            </button>
          </div>
        ) : (
          <div ref={listRef} className="lib-list">
            {filteredClasses.map((cls, idx) => {
              const isPlacing =
                placingItem?.kind === addCategory && placingItem?.cls === cls;
              const friendly = KNOWN_CLASS_NAMES[cls];
              const isRowDisabled = atCap || sinBackend || noWardrobes;
              return (
                <button
                  key={cls}
                  type="button"
                  className="lib-item"
                  data-cls={cls}
                  aria-pressed={isPlacing}
                  aria-disabled={isRowDisabled ? 'true' : undefined}
                  onMouseEnter={() =>
                    setState({ previewItem: { kind: addCategory, cls } })
                  }
                  onFocus={() =>
                    setState({ previewItem: { kind: addCategory, cls } })
                  }
                  onClick={() => handleChooseClass(cls)}
                  onKeyDown={(e) => handleItemKeyDown(e, idx, cls)}
                >
                  <span className="lib-item-main">
                    <KindGlyph kind={addCategory} cls={cls} />
                    <span>{friendly ? `${friendly} (${cls})` : cls}</span>
                    {noWardrobes ? (
                      <span>{tr('El catálogo no tiene vestuarios')}</span>
                    ) : null}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      <div id="libPrev" className="lib-preview">
        {activePreview ? (
          <>
            <div className="lib-preview-head">
              <KindGlyph kind={activePreview.kind} cls={activePreview.cls} />
              <span>
                {KNOWN_CLASS_NAMES[activePreview.cls] ?? activePreview.cls}
              </span>
              <span className="lib-item-cls">{activePreview.cls}</span>
              <span>· {previewMetaLabel}</span>
            </div>
            <div className="lib-preview-meta">
              {tr('Sin captura del juego todavía · Sin tamaño en el catálogo')}
            </div>
          </>
        ) : (
          <div className="lib-preview-meta">
            {tr('Sin captura del juego todavía · Sin tamaño en el catálogo')}
          </div>
        )}
      </div>

      <div className="budgets">
        <div className="budgets-title">{tr('Presupuesto · provisional')}</div>
        <div className="budgets-grid">
          {TABS.map((t) => {
            const c = entityCounts.get(t.kind) ?? 0;
            const cap = catalog?.caps?.[t.kind];
            return (
              <div key={t.kind} className="bmeter" data-budget={t.kind}>
                <div className="bmeter-top">
                  <span>{t.label}</span>
                  <b>
                    {c} / {cap ?? '—'}
                  </b>
                </div>
              </div>
            );
          })}
        </div>
        <div className="btotal">
          {entities.length} {entities.length === 1 ? tr('entidad') : tr('entidades')} {tr('· Tope total aún sin certificar')}
        </div>
      </div>
    </div>
  );
}
