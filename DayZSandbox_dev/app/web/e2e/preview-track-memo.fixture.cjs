'use strict';

const path = require('node:path');

const [webArg, outfileArg] = process.argv.slice(2);
if (!webArg || !outfileArg) {
  console.error('usage: node preview-track-memo.fixture.cjs <webDir> <outfile>');
  process.exit(2);
}

const web = path.resolve(webArg);
const dep = path.join(web, 'node_modules');

let esbuild;
try {
  esbuild = require(path.join(dep, 'esbuild'));
} catch (error) {
  console.error(`Unable to load local esbuild from ${path.join(dep, 'esbuild')}: ${error.message}`);
  process.exit(2);
}

const entry = `
import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {MapPreviewPanel} from ${JSON.stringify(path.join(web, 'src/panels/MapPreviewPanel.tsx'))};
import {resetStudioState,handleSnapshotEvent,getState,applyIncomingSceneDoc} from ${JSON.stringify(path.join(web, 'src/store.ts'))};

const original = Math.hypot;
window.hypotCalls = 0;
Math.hypot = (...values) => {
  window.hypotCalls += 1;
  return original(...values);
};

const entities = Array.from({length: 40}, (_, i) => ({
  id: 'actor' + i,
  name: 'Actor ' + i,
  kind: 'actor',
  x: 0,
  z: 0,
  behaviour: 'ONCE',
  marks: Array.from({length: 80}, (_, j) => ({x: j + 1, z: i + 1})),
  gestures: [],
}));

const doc = {
  doc_id: 'test',
  entities,
  cameras: [{id: 'cam', name: 'Camera', keys: [{t: 0}, {t: 100}]}],
  ambiente: {hora: '12:00', nubes: 0, niebla: 0, lluvia: 0},
};

resetStudioState();
handleSnapshotEvent(JSON.parse(JSON.stringify({doc_id: 'test', rev: 1, hash: 'first', doc, ops: []})));

const root = createRoot(document.getElementById('root'));
flushSync(() => root.render(<MapPreviewPanel/>));

window.initialCalls = window.hypotCalls;

window.replaceActor = () => {
  const before = getState().doc;
  const changed = JSON.parse(JSON.stringify(before));
  changed.entities[0].name = 'New Actor';
  changed.entities[0].gestures = [{emote: 'Wave', t: 1}];
  changed.entities[0].marks[79] = {x: 999, z: 999};
  flushSync(() => handleSnapshotEvent(JSON.parse(JSON.stringify({
    doc_id: 'test',
    rev: 2,
    hash: 'second',
    doc: changed,
    ops: [],
  }))));
  return getState().doc.entities[0] !== before.entities[0];
};

window.changeSpan = () => {
  const before = getState().doc;
  const changed = {
    ...before,
    cameras: [{...before.cameras[0], keys: [{t: 0}, {t: 130}]}],
  };
  flushSync(() => applyIncomingSceneDoc('test', 3, 'third', changed));
  return getState().doc.entities === before.entities;
};
`;

esbuild.buildSync({
  stdin: {
    contents: entry,
    resolveDir: web,
    loader: 'jsx',
  },
  bundle: true,
  format: 'iife',
  jsx: 'automatic',
  outfile: path.resolve(outfileArg),
  nodePaths: [dep],
  define: {
    'process.env.NODE_ENV': '"production"',
  },
});
