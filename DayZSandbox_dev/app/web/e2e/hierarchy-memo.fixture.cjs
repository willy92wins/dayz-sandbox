const path=require('node:path');
const web=path.resolve(process.argv[2]), outfile=path.resolve(process.argv[3]), dep=path.join(web,'node_modules');
const esbuild=require(path.join(dep,'esbuild'));
const entry=`
import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {HierarchyPanel} from ${JSON.stringify(path.join(web,'src/panels/HierarchyPanel.tsx'))};
import {resetStudioState,setState,getState} from ${JSON.stringify(path.join(web,'src/store.ts'))};
import {resetCoedit,onCommitEvent} from ${JSON.stringify(path.join(web,'src/coedit.ts'))};
window.fetch=async()=>({status:503,ok:false,json:async()=>({ok:false})});
let clock=1000;Object.defineProperty(performance,'now',{value:()=>clock,configurable:true});
window.counts={kind:0,name:0,includes:0};
const kinds=['objeto','infectado','animal','actor'];
const entities=Array.from({length:500},(_,i)=>({id:'entity'+i,get kind(){window.counts.kind++;return kinds[i%4]},get name(){window.counts.name++;return 'Fixture '+i},cls:'Generic'}));
function selection(ids){const a=ids.slice();Object.defineProperty(a,'includes',{value:function(...args){window.counts.includes++;return Array.prototype.includes.apply(this,args)}});return a;}
resetStudioState();resetCoedit();
setState({doc:{doc_id:'synthetic',name:'Scene',entities,cameras:[{id:'camera-fixture',name:'Fixture Camera',keys:[]}],ambiente:{}},docInfo:{doc_id:'synthetic',rev:1,hash:'test'},selectedIds:selection(Array.from({length:250},(_,i)=>'entity'+(250+i))),hierarchyQuery:'fixture'});
const root=createRoot(document.getElementById('root'));flushSync(()=>root.render(<HierarchyPanel/>));window.initial={...window.counts};
window.advance=()=>{window.counts={kind:0,name:0,includes:0};for(let i=0;i<6;i++)flushSync(()=>setState({tick:getState().tick+1}));return {...window.counts}};
window.replace=()=>{const doc=getState().doc;flushSync(()=>setState({doc:{...doc,entities:entities.slice(0,400)}}));};
window.empty=()=>flushSync(()=>setState({hierarchyQuery:'missing'}));
window.restore=()=>flushSync(()=>setState({hierarchyQuery:'fixture'}));
window.emptySelectionIndex=()=>{let navSets=0;const NativeSet=window.Set;class CountingSet extends NativeSet{constructor(values){super(values);if(Array.isArray(values)&&values.length>1&&values[0]==='ambiente')navSets++;}};window.Set=CountingSet;try{const doc=getState().doc;flushSync(()=>setState({doc:{...doc,entities:doc.entities.slice()},selectedIds:[],hierarchyQuery:'fixture'}));return navSets;}finally{window.Set=NativeSet;}};
window.modify=()=>{const doc=getState().doc;const entities=doc.entities.slice();entities[0]={id:'entity0',kind:'actor',name:'Replacement',cls:'SpecialClass'};flushSync(()=>setState({doc:{...doc,entities,cameras:[{id:'camera-replaced',name:'Replacement Camera',keys:[]} ]},hierarchyQuery:'specialclass'}));};
window.touch=()=>flushSync(()=>onCommitEvent({batch:'fixture-ai',author:{role:'ai'},created:['entity0'],fp:[],ops:[],partial:[]}));
window.age=(ms)=>{clock+=ms;flushSync(()=>setState({tick:getState().tick+1}));};
`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:web,loader:'jsx'},bundle:true,format:'iife',jsx:'automatic',outfile,nodePaths:[dep],define:{'process.env.NODE_ENV':'"production"'}});
