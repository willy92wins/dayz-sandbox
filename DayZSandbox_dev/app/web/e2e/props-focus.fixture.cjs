const path=require('node:path');
const web=path.resolve(process.argv[2]), outfile=path.resolve(process.argv[3]), dep=path.join(web,'node_modules');
const esbuild=require(path.join(dep,'esbuild'));
const entry=`
import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {PropertiesPanel} from ${JSON.stringify(path.join(web,'src/panels/PropertiesPanel.tsx'))};
import {resetStudioState,setState,getState} from ${JSON.stringify(path.join(web,'src/store.ts'))};
window.requests=[];
window.fetch=async (url,opts)=>{
 window.requests.push({url:String(url),method:opts?.method||'GET'});
 if(String(url)==='/api/env') return {status:200,ok:true,json:async()=>({ok:true,env:null,asked:null,age_ms:null,match:null,diffs:[],last:null,in_flight:null})};
 return {status:503,ok:false,json:async()=>({ok:false})};
};
const entities=[{id:'a',kind:'objeto',name:'Object A',cls:'Fixture',x:10,z:20},{id:'b',kind:'objeto',name:'Object B',cls:'Fixture',x:90,z:80}];
const schema={$defs:{entity:{oneOf:[{properties:{kind:{const:'objeto'},x:{type:'number'},z:{type:'number'}}}]},ambiente:{properties:{hora:{type:'string'}}}}};
resetStudioState();
setState({doc:{doc_id:'synthetic',name:'Scene',entities,cameras:[],ambiente:{hora:'12:00'}},docInfo:{doc_id:'synthetic',rev:1,hash:'test'},schema,selectedIds:['a']});
let root=createRoot(document.getElementById('root'));
window.focused=[];document.addEventListener('focusin',e=>{if(e.target.id?.startsWith('f-'))window.focused.push({id:e.target.id,value:e.target.value})});
flushSync(()=>root.render(<PropertiesPanel/>));
window.race=()=>{document.getElementById('outside').focus();flushSync(()=>setState({selectedIds:['a'],pendingFocusField:{targetId:'a',field:'x'}}));flushSync(()=>setState({selectedIds:['b']}));};
window.normal=()=>{document.getElementById('outside').focus();flushSync(()=>setState({selectedIds:['a'],pendingFocusField:{targetId:'a',field:'x'}}));};
window.supersede=()=>{document.getElementById("outside").focus();flushSync(()=>setState({selectedIds:["a"],pendingFocusField:{targetId:"a",field:"x"}}));flushSync(()=>setState({pendingFocusField:{targetId:"a",field:"z"}}));};
window.unmountRace=()=>{document.getElementById("outside").focus();flushSync(()=>setState({selectedIds:["a"],pendingFocusField:{targetId:"a",field:"x"}}));flushSync(()=>root.unmount());flushSync(()=>setState({selectedIds:["b"]}));root=createRoot(document.getElementById("root"));flushSync(()=>root.render(<PropertiesPanel/>));};
window.delayed=()=>{document.getElementById("outside").focus();flushSync(()=>setState({selectedIds:["a"],schema:null,pendingFocusField:{targetId:"a",field:"x"}}));window.setTimeout(()=>flushSync(()=>setState({schema})),70);};
window.sameSelection=()=>{document.getElementById('outside').focus();flushSync(()=>setState({selectedIds:['a'],schema:null,pendingFocusField:{targetId:'a',field:'x'}}));window.setTimeout(()=>flushSync(()=>setState({selectedIds:['a']})),40);window.setTimeout(()=>flushSync(()=>setState({schema})),90);};
function Parent(){React.useLayoutEffect(()=>{setState({pendingFocusField:{targetId:'a',field:'z'}})},[]);return <PropertiesPanel/>;}
window.layoutSupersede=()=>{document.getElementById('outside').focus();flushSync(()=>root.unmount());flushSync(()=>setState({selectedIds:['a'],pendingFocusField:{targetId:'a',field:'x'}}));root=createRoot(document.getElementById('root'));flushSync(()=>root.render(<Parent/>));};
window.deletedBeforeMount=()=>{document.getElementById('outside').focus();flushSync(()=>root.unmount());flushSync(()=>setState({pendingFocusField:{targetId:'a',field:'x'},doc:{...getState().doc,entities:[entities[1]]},selectedIds:[]}));const other=document.createElement('input');other.id='f-x';other.value='outside duplicate';document.getElementById('root').before(other);root=createRoot(document.getElementById('root'));flushSync(()=>root.render(<PropertiesPanel/>));};
window.environment=()=>{document.getElementById('outside').focus();flushSync(()=>setState({selectedIds:['ambiente'],pendingFocusField:{targetId:'ambiente',field:'hora'}}));};
window.returnToA=()=>{document.getElementById('outside').focus();flushSync(()=>setState({selectedIds:['a'],pendingFocusField:{targetId:'a',field:'x'}}));flushSync(()=>setState({selectedIds:['b']}));flushSync(()=>setState({selectedIds:['a']}));};
window.sameIdOutside=()=>{document.getElementById('outside').focus();const other=document.createElement('input');other.id='f-x';other.value='outside duplicate';document.getElementById('root').before(other);flushSync(()=>setState({selectedIds:['a'],pendingFocusField:{targetId:'a',field:'x'}}));};
window.current=()=>({id:document.activeElement?.id,value:document.activeElement?.value,selected:getState().selectedIds,requests:window.requests,focused:window.focused});
`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:web,loader:'jsx'},bundle:true,format:'iife',jsx:'automatic',outfile,nodePaths:[dep],define:{'process.env.NODE_ENV':'"production"'}});
