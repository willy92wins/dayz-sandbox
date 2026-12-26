import { tr, trMsg } from '../i18n';
import { useState } from 'react';
import {
  aiLightText,
  approveProposal,
  batchLabel,
  changeCount,
  disconnectAi,
  dismissProposal,
  formatAgo,
  isInverse,
  revertBatch,
  setAiGranted,
  setAiPaused,
  undoneBatches,
  useCoedit,
} from '../coedit';
import { useStudioStore } from '../store';

// Pestaña IA (F6-web parte 2 §4.2): estado y pausa, propuesta de aplicar y tandas de la IA.
export function AiPanel() {
  const st = useStudioStore();
  const co = useCoedit();
  const now = performance.now();
  const wall = Date.now();
  const paused = co.view?.paused === true;
  const revoked = co.view?.revoked === true;
  const granted = co.view?.granted === true;
  const [confirming, setConfirming] = useState(false);
  const [granting, setGranting] = useState(false);
  const busy = st.sinBackend || co.pausing || co.view === null;
  const stateText = aiLightText(st.sinBackend, co, now);
  const undone = undoneBatches(co.batches);
  const aiBatches = co.batches
    .filter((b) => b.author?.role === 'ai' && !isInverse(b))
    .slice()
    .reverse();
  const p = co.proposal;
  const curRev = st.docInfo?.rev ?? null;
  const proposalStale = p !== null && curRev !== null && curRev !== p.rev;

  return (
    <div className="panel" data-panel="ia">
      <div className={`ai-head${paused ? ' paused' : ''}`}>
        <span className="who">
          <span className="ai-dot" aria-hidden="true" />
          {tr('IA co-editora')} <em>{stateText}</em>
        </span>
        <span className="desc">
          {revoked
            ? tr('La IA está desconectada: su clave no vale hasta que reinicies el backend.')
            : paused
              ? tr('La IA está en pausa: no cambia nada hasta que la reanudes.')
              : tr('La IA edita el mismo borrador que tú. Si tocáis lo mismo, se queda lo tuyo.')}
        </span>
        <span className="grow" />
        {revoked ? null : confirming ? (
          <>
            <span className="desc">{tr('¿Desconectar hasta reiniciar el backend?')}</span>
            <button
              type="button"
              className="btn sm"
              disabled={busy}
              onClick={() => {
                setConfirming(false);
                void disconnectAi();
              }}
            >
              {tr('Sí, desconectar')}
            </button>
            <button type="button" className="btn sm" onClick={() => setConfirming(false)}>
              {tr('Cancelar')}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="btn sm"
              disabled={busy}
              onClick={() => void setAiPaused(!paused)}
            >
              {paused ? tr('Reanudar IA') : tr('Pausar IA')}
            </button>
            <button type="button" className="btn sm" disabled={busy} onClick={() => setConfirming(true)}>
              {tr('Desconectar')}
            </button>
          </>
        )}
      </div>

      {revoked ? null : (
        <div className={`ai-grant${granted ? ' on' : ''}`} data-testid="permiso-ia">
          <span>
            {granted ? (
              <>
                <b>{tr('La IA puede aplicar y rodar en tu partida.')}</b> {tr('Vale hasta que lo quites o cierres el estudio.')}
              </>
            ) : granting ? (
              tr('La IA podrá aplicar y quitar la escena, mover la cámara y rodar tomas sin pedirte aprobación.')
            ) : (
              tr('La IA no puede tocar el juego: solo te propone aplicar.')
            )}
          </span>
          <span className="ai-prop-actions">
            {granted ? (
              <button
                type="button"
                className="btn sm"
                disabled={busy}
                onClick={() => void setAiGranted(false)}
              >
                {tr('Quitar permiso')}
              </button>
            ) : granting ? (
              <>
                <button
                  type="button"
                  className="btn sm"
                  disabled={busy}
                  onClick={() => {
                    setGranting(false);
                    void setAiGranted(true);
                  }}
                >
                  {tr('Sí, permitir')}
                </button>
                <button type="button" className="btn sm" onClick={() => setGranting(false)}>
                  {tr('No permitir')}
                </button>
              </>
            ) : (
              <button type="button" className="btn sm" disabled={busy} onClick={() => setGranting(true)}>
                {tr('Permitir aplicar y rodar')}
              </button>
            )}
          </span>
        </div>
      )}

      {p ? (
        <div className="ai-prop" data-testid="propuesta-ia">
          <span>
            <b>{tr('La IA propone aplicar la revisión')} {p.rev}.</b> {tr('No se manda nada al juego hasta que lo apruebes.')}
          </span>
          {proposalStale ? (
            <span className="ai-stale">
              {tr('La escena cambió desde la propuesta (rev')} {p.rev} {tr('→ rev')} {curRev}{tr('). Revísala y aplica desde arriba.')}
            </span>
          ) : null}
          {co.proposalError ? (
            <span className="ai-err" role="alert">
              {co.proposalError.code}
              {co.proposalError.msg ? `: ${trMsg(co.proposalError.msg)}` : ''}
            </span>
          ) : null}
          <span className="ai-prop-actions">
            <button
              type="button"
              className="btn sm"
              disabled={proposalStale || st.sinBackend || co.approving}
              onClick={() => void approveProposal()}
            >
              {tr('Aprobar y aplicar rev')} {p.rev}
            </button>
            <button type="button" className="btn sm" onClick={() => dismissProposal()}>
              {tr('Descartar')}
            </button>
          </span>
        </div>
      ) : null}

      <div className="ai-list" data-testid="tandas-ia">
        {aiBatches.length === 0 ? (
          <div className="empty">
            <p>{tr('La IA todavía no ha cambiado nada.')}</p>
            {co.view?.aiAgeMs === null ? (
              <p>{tr('Para conectar la tuya, abre «Connect AI.cmd» en la carpeta del estudio.')}</p>
            ) : null}
          </div>
        ) : (
          aiBatches.map((b) => {
            const isUndone = undone.has(b.batch);
            const label = batchLabel(b);
            const n = changeCount(b);
            return (
              <div key={b.batch} className={`ai-row${isUndone ? ' off' : ''}`} data-batch={b.batch}>
                <span className="ai-dot" aria-hidden="true" />
                <span className="op">
                  <b>{label}</b>
                  <small>
                    {n === 1 ? tr('1 cambio') : tr('{0} cambios', n)}
                    {isUndone ? ' · deshecha' : ''}
                  </small>
                </span>
                <span className="age">{formatAgo(wall - b.at_ms)}</span>
                {isUndone ? (
                  <span />
                ) : (
                  <button
                    type="button"
                    className="btn sm"
                    aria-label={tr('Deshacer la tanda «{0}»', label)}
                    disabled={st.sinBackend || co.reverting !== null}
                    onClick={() => void revertBatch(b.batch)}
                  >
                    {tr('Deshacer tanda')}
                  </button>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
