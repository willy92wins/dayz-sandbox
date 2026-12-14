import React from 'react';
import { StudioPanelId } from '../types';

export function PlaceholderPanel({ id }: { id: StudioPanelId }) {
  const content: React.ReactNode = (
    <p>
      <strong>Llega con F4 y F5.</strong> Aquí irán las cámaras, las tomas, la preparación y la
      vista previa del mapa.
    </p>
  );

  return (
    <div className="panel" data-panel={id}>
      <div className="empty" data-hueco={id}>
        {content}
      </div>
    </div>
  );
}
