import { tr } from '../i18n';
import { useMemo, useState } from 'react';
import { batchLabel, formatAgo, undoneBatches, useCoedit } from '../coedit';

type Filter = 'todas' | 'tuyas' | 'ia';

// Historial (F6-web parte 2 §4.4): todas las tandas, de los dos autores, en solo lectura.
export function HistoryPanel() {
  const co = useCoedit();
  const [filter, setFilter] = useState<Filter>('todas');
  const wall = Date.now();
  const undone = useMemo(() => undoneBatches(co.batches), [co.batches]);
  const rows = useMemo(
    () =>
      co.batches
        .filter((b) =>
          filter === 'todas' ? true : filter === 'ia' ? b.author?.role === 'ai' : b.author?.role !== 'ai'
        )
        .slice()
        .reverse()
        .map((b) => {
          const ai = b.author?.role === 'ai';
          const isUndone = undone.has(b.batch);
          const partial = Array.isArray(b.partial) && b.partial.length > 0;
          return {
            batch: b.batch,
            rev: b.rev,
            ai,
            isUndone,
            partial,
            atMs: b.at_ms,
            label: batchLabel(b),
            title: partial ? b.partial.map((x) => `${x.target} · ${x.field}`).join(', ') : undefined,
          };
        }),
    [co.batches, filter, undone]
  );

  const pill = (id: Filter, text: string) => (
    <button
      type="button"
      className={`pill ${filter === id ? 'active' : ''}`}
      aria-pressed={filter === id}
      onClick={() => setFilter(id)}
    >
      {text}
    </button>
  );

  return (
    <div className="panel" data-panel="historial">
      <div className="panel-subbar">
        <span className="meta">{tr('Historial')}</span>
        <div className="spacer" />
        <div role="group" aria-label={tr('Autor')} className="pills">
          {pill('todas', tr('Todas'))}
          {pill('tuyas', tr('Tuyas'))}
          {pill('ia', tr('IA'))}
        </div>
      </div>
      {co.historyGap ? (
        <div className="hist-note">
          {tr('Las tandas de antes no están disponibles (el backend se reinició o quedan fuera del horizonte).')}
        </div>
      ) : null}
      <div className="hist-list">
        {rows.length === 0 ? (
          <div className="empty">
            <p>{co.batches.length === 0 ? tr('Todavía no hay cambios en esta sesión del backend.') : tr('No hay cambios que coincidan con este filtro.')}</p>
          </div>
        ) : (
          rows.map((r) => (
            <div
              key={r.batch}
              className={`hrow${r.isUndone ? ' off' : ''}`}
              data-batch={r.batch}
              data-autor={r.ai ? 'ai' : 'human'}
              title={r.title}
            >
              <span className="rv">r{r.rev}</span>
              <span className="lbl">
                {r.label}
                {r.isUndone ? tr(' · deshecha') : ''}
                {r.partial ? tr(' · parcial') : ''}
              </span>
              <span className={`who${r.ai ? ' ai' : ''}`}>
                {r.ai ? <span className="ai-dot" aria-hidden="true" /> : null}
                {r.ai ? tr('IA') : tr('Tú')}
              </span>
              <span className="age">{formatAgo(wall - r.atMs)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
