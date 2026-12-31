const path=require('node:path');
const web=path.resolve(process.argv[2]), outfile=path.resolve(process.argv[3]), dep=path.join(web,'node_modules');
const esbuild=require(path.join(dep,'esbuild'));
const entry=`
import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {HistoryPanel} from ${JSON.stringify(path.join(web,'src/panels/HistoryPanel.tsx'))};
import {resetStudioState,setState} from ${JSON.stringify(path.join(web,'src/store.ts'))};
import {resetCoedit,loadHistory,refreshCoedit,onCommitEvent} from ${JSON.stringify(path.join(web,'src/coedit.ts'))};
const realNow=Date.now;let clock=realNow();
Date.now=()=>clock;
window.counts={ops:0,label:0,partial:0};
const mk=(i)=>({batch:'batch'+i,rev:i+2,author:{role:i%2?'human':'ai'},get label(){window.counts.label++;return 'Edit '+i},get ops(){window.counts.ops++;return i===499?[{name:'undo',target:'batch0'}]:[{name:'fixture'}]},created:[],get partial(){window.counts.partial++;return i===42?[{target:'fixture',field:'x'}]:[]},fp:[],at_ms:clock-2000});
const batches=Array.from({length:500},(_,i)=>mk(i));
let smallGap=false;
window.fetch=async (url,opts)=>{
 if(String(url)==='/api/coedit')return {status:200,ok:true,json:async()=>({paused:false,ai_revoked:false,ai_granted:false,history_since:smallGap?10:1})};
 if(String(url).startsWith('/api/scene/changes?'))return {status:200,ok:true,json:async()=>({ok:true,rev:501,batches:smallGap?[{batch:"one",rev:501,author:{role:"human"},label:"Only human",ops:[],partial:[],created:[],fp:[],at_ms:clock}]:batches})};
 return {status:404,ok:false,json:async()=>({ok:false})};
};
resetStudioState();resetCoedit();setState({docInfo:{doc_id:'synthetic',rev:501,hash:'test'}});
const root=createRoot(document.getElementById('root'));
window.ready=false;
(async()=>{
 await loadHistory();window.counts={ops:0,label:0,partial:0};flushSync(()=>root.render(<HistoryPanel/>));window.initial={...window.counts};window.ready=true;
})();
window.advance=async()=>{window.counts={ops:0,label:0,partial:0};for(let i=0;i<6;i++){clock+=1000;await refreshCoedit();await new Promise(r=>setTimeout(r,20));}return {...window.counts}};
window.addRedo=async()=>{window.counts={ops:0,label:0,partial:0};onCommitEvent({batch:'redo-last',rev:502,author:{role:'human'},label:'Redo',ops:[{name:'redo',target:'batch0'}],created:[],partial:[],fp:[],at_ms:clock});await new Promise(r=>setTimeout(r,40));return {...window.counts}};
window.replaceExisting=async()=>{onCommitEvent({batch:'batch42',rev:44,author:{role:'human'},label:'Replacement',ops:[],created:[],partial:[{target:'replacement',field:'z'}],fp:[],at_ms:clock});await new Promise(r=>setTimeout(r,40));};
window.empty=async()=>{resetCoedit();await new Promise(r=>setTimeout(r,20));};
window.gap=async()=>{smallGap=true;resetCoedit();await loadHistory();await new Promise(r=>setTimeout(r,40));};
`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:web,loader:'jsx'},bundle:true,format:'iife',jsx:'automatic',outfile,nodePaths:[dep],define:{'process.env.NODE_ENV':'"production"'}});
