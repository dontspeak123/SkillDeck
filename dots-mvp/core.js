/* 本地策略及消息组装。没有任何直接 MCP、网络或宿主操作。 */
(function(root,make){const api=make();root.ACM=api;if(typeof module==='object')module.exports=api})(globalThis,function(){
'use strict';
const uniq=a=>[...new Set(a)],arr=x=>Array.isArray(x)?x.filter(v=>typeof v==='string'):[],name=x=>String(x||'').trim().slice(0,64),safeId=x=>typeof x==='string'&&/^[\p{L}\p{N}_.-]{1,120}$/u.test(x);
const defaults={name:'轻栈 · 日常',prefix:'用自然简体中文回答。先给结论，使用与当前任务相关的技能，报告已验证结果。',picks:[],keep:[]};
const research={name:'多平台调研',prefix:'先确认目标和已有方案，按指定平台查原始证据，核对维护状态、反例和适用边界。',picks:[],keep:[]};
const build={name:'开发与验收',prefix:'先检查已有实现，再做可回退的改动。给出运行入口、测试结果和未验证项。',picks:[],keep:[]};
const plain={name:'空白模板',prefix:'',picks:[],keep:[]};
const builtins=[plain,defaults,research,build],validPreset=(s,p)=>({name:name(p.name),prefix:String(p.prefix||''),picks:valid(s,p.picks),keep:valid(s,p.keep).filter(k=>s.index.get(k).kind==='MCP')});
function model(rows){const m=new Map();for(const r of rows){if(m.has(r.key))throw Error('目录 ID 重复');m.set(r.key,r)}return m}
function valid(s,a){return uniq(arr(a)).filter(k=>s.index.has(k))}
function create(rows,stored={}){
 const s={index:model(rows),base:rows.slice(),blocked:new Set(),picks:new Set(),keep:new Set(),presets:[],active:plain.name,level:validLevel(stored?.level)?stored.level:'ultra',prefix:'',body:''};
 const names=new Set(builtins.map(p=>p.name));
 for(const p of Array.isArray(stored?.presets)?stored.presets:[]){if(!p||!name(p.name)||names.has(name(p.name)))continue;names.add(name(p.name));s.presets.push({name:name(p.name),prefix:String(p.prefix||''),picks:uniq(arr(p.picks)),keep:uniq(arr(p.keep))})}
 s.blocked=new Set(arr(stored?.blocked));apply(s,stored?.v>=5&&names.has(stored.active)?stored.active:plain.name);
 // 未同步的手工 ID 暂存为意图，只有后续确认登记后才有资格恢复。
 s.pending=Array.isArray(stored?.activeKeep)?arr(stored.activeKeep):null;
 if(s.pending){s.keep.clear();for(const k of s.pending)setPolicy(s,k,'keep')}
 s.retained=new Set(arr(stored?.retained).filter(k=>k.startsWith("Skill:")&&!s.blocked.has(k)));for(const k of s.retained)if(!denied(s,k))s.picks.add(k);
 return s;
}
function manualMeta(x){if(!x||!['Skill','MCP'].includes(x.kind)||!safeId(x.id)||x.key!==x.kind+':'+x.id)return null;
 const text=(v,n)=>String(v||'').replace(/[\u0000-\u001f]/g,' ').trim().slice(0,n);
 return {key:x.key,kind:x.kind,id:x.id,addedAt:x.addedAt||0,modifiedAt:x.modifiedAt||0,label:text(x.label,100)||x.id,desc:text(x.desc,500)||'用户手动登记，调用仍需宿主授权。',group:text(x.group,80)||'手动添加',category:text(x.group,80)||'手动添加',hosts:text(x.hosts,180)||'未指定',mode:'明确请求',manual:true,missing:!!x.missing,locked:!!x.missing,restricted:!!x.missing,curated:true,userAdded:true,links:arr(x.links).filter(k=>/^(Skill|MCP):[\p{L}\p{N}_.-]+$/u.test(k)),aliases:[],discovery:x.missing?'文件或工作目录缺失，请编辑位置。':'手动登记，需确认宿主是否已加载'};}
function syncManual(s,items){const next=model(s.base);for(const x of Array.isArray(items)?items:[]){const r=manualMeta(x);if(r&&!next.has(r.key))next.set(r.key,r);
 else if(r&&x.sourceKind&&x.path&&next.has(r.key)){
  const base=next.get(r.key);
  next.set(r.key,{...base,...r,addedAt:r.addedAt||base.addedAt,modifiedAt:Math.max(base.modifiedAt||0,r.modifiedAt||0),estimatedAdded:r.addedAt?false:base.estimatedAdded,registered:base.registered,aliases:base.aliases,links:uniq([...r.links,...(base.links||[])]),
   locked:!!base.locked||!!r.locked,restricted:!!base.restricted||!!r.restricted,discovery:r.discovery+' · '+base.discovery})
 }}
 const previous=s.index;s.index=next;
 for(const k of [...s.picks])if(!next.has(k)||denied(s,k))s.picks.delete(k);
 for(const k of [...s.keep])if(!next.has(k)||denied(s,k))s.keep.delete(k);
 for(const k of s.retained)if(next.get(k)?.userAdded&&!denied(s,k))s.picks.add(k);
 for(const k of previous.keys())if(!next.has(k)&&previous.get(k).userAdded){s.blocked.delete(k);s.retained.delete(k);for(const p of s.presets){p.picks=p.picks.filter(x=>x!==k);p.keep=p.keep.filter(x=>x!==k)}}
 // 只恢复首次打开时尚未获得实际手工登记的模板意图。
 if(!s.initialManualSynced){s.initialManualSynced=true;const p=s.presets.find(x=>x.name===s.active);if(p){for(const k of p.picks)if(next.get(k)?.userAdded)pick(s,k,true);}for(const k of s.pending||p?.keep||[])if(next.get(k)?.userAdded)setPolicy(s,k,'keep');s.pending=null}
}
function denied(s,k){const r=s.index.get(k);return !r||r.locked||r.restricted||s.blocked.has(k)}
function pick(s,k,on=true){if(!s.index.has(k))return false;if(on&&!denied(s,k))s.picks.add(k);else s.picks.delete(k);if(!on)s.retained.delete(k);return !on||!denied(s,k)}
function block(s,k,on=true){const r=s.index.get(k);if(!r||r.locked||r.restricted)return false;if(on){s.blocked.add(k);s.picks.delete(k);s.keep.delete(k);s.retained.delete(k)}else s.blocked.delete(k);return true}
function policy(s,k){return denied(s,k)?'deny':s.keep.has(k)?'keep':'auto'}
function setPolicy(s,k,p){const r=s.index.get(k);if(!r||!['keep','auto','deny'].includes(p))return false;if(p==='deny')return block(s,k,true);if(denied(s,k))return false;if(p==='keep'&&r.kind==='MCP')s.keep.add(k);else s.keep.delete(k);return true}
function bulk(s,keys,on){for(const k of keys)if(on||!s.retained.has(k))pick(s,k,on)}
function pin(s,k,on=true){
 const r=s.index.get(k);if(!r||denied(s,k))return false;
 if(r.kind==='MCP')return setPolicy(s,k,on?'keep':'auto');
 if(on){s.retained.add(k);pick(s,k,true)}else s.retained.delete(k);return true
}
function restart(s){const keep=[...s.keep];apply(s,s.active);s.keep.clear();for(const k of keep)setPolicy(s,k,'keep');s.body=''}
function pinned(s,k){return s.retained.has(k)||s.keep.has(k)}
function eligible(s,keys){return keys.filter(k=>s.index.has(k)&&!denied(s,k))}
function mixed(s,keys){const ok=eligible(s,keys),n=ok.filter(k=>s.picks.has(k)).length,extra=keys.some(k=>!ok.includes(k)&&s.picks.has(k)&&!denied(s,k));return n===0&&!extra?'none':ok.length&&n===ok.length?'all':'some'}
function apply(s,n){const p=s.presets.find(x=>x.name===n)||builtins.find(x=>x.name===n)||plain;s.active=p.name;s.prefix=p.prefix;s.picks=new Set();s.keep=new Set();for(const k of [...p.picks,...(s.retained||[])])pick(s,k,true);for(const k of arr(p.keep))setPolicy(s,k,'keep')}
function saveAs(s,raw){const n=name(raw);if(!n||builtins.some(p=>p.name===n))throw Error('请使用自定义模板名，内建模板保留原样。');const p=validPreset(s,{name:n,prefix:s.prefix,picks:[...s.picks].filter(k=>!denied(s,k)),keep:[...s.keep].filter(k=>!denied(s,k))});const i=s.presets.findIndex(x=>x.name===n);if(i<0)s.presets.push(p);else s.presets[i]=p;s.active=n;return n}
function deletePreset(s,n){const i=s.presets.findIndex(x=>x.name===n);if(i<0)return false;s.presets.splice(i,1);if(s.active===n)apply(s,plain.name);return true}
function serialize(s){return {v:5,level:s.level,activeKeep:[...s.keep],retained:[...s.retained],blocked:[...s.blocked],presets:s.presets,active:s.active}}
function visible(s,q,kind){const words=String(q||'').toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);return [...s.index.values()].filter(r=>(!kind||r.kind===kind)&&words.every(w=>[r.group,r.category,r.label,r.id,r.desc,...(r.aliases||[])].join(' ').toLocaleLowerCase().includes(w)))}

function paused(r,h){return !!(h&&r?.disabledHosts?.includes(h))}
function reference(r,h){const alt=r.hostIds?.[h];return safeId(alt)?alt:r.id}
function validLevel(v){return typeof v==='string'&&/^[\p{L}\p{N}_. -]{1,32}$/u.test(v)&&v.trim()===v}
function supportsMention(r,host){
 const id=reference(r,host);
 if(host==='DSH')return /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id);
 if(host==='T3')return /^(?=[a-zA-Z0-9_-]*[a-zA-Z])[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(id);
 return true
}
function mentions(s,host){
 const ids=new Set(),fallback=new Set();
 for(const r of s.index.values()){
  if(r.kind!=='Skill'||!s.picks.has(r.key)||denied(s,r.key)||paused(r,host)||!safeId(r.id))continue;
  const id=reference(r,host);
  if(!supportsMention(r,host))fallback.add(id);
  else ids.add((host==='DSH'?'/':'$')+id);
 }
 return [...ids,...Array.from(fallback,id=>'请按名称查找技能 '+id+'（未确认 '+host+' 兼容名）')].join(' ')
}
function preview(s,host=''){
 const chunks=[],a=[...s.index.values()],selected=a.filter(r=>r.kind==='MCP'&&s.picks.has(r.key)&&!denied(s,r.key)&&!paused(r,host)&&safeId(r.id));
 const calls=mentions(s,host);
 if(calls)chunks.push(calls);
 if(s.prefix.trim())chunks.push(s.prefix.trim().replaceAll('{{level}}',()=>s.level));
 if(selected.length)chunks.push('本条指定 MCP（按已有授权使用）\n'+selected.map(r=>'- '+reference(r,host)).join('\n'));
 const bans=a.filter(r=>s.blocked.has(r.key)&&safeId(r.id));
 if(bans.length)chunks.push('本条消息禁止调用\n'+bans.map(r=>'- '+r.key+(reference(r,host)!==r.id?'（含 '+reference(r,host)+'）':'')).join('\n'));
 if(s.body.trim())chunks.push(s.body);
 return chunks.join('\n\n')
}
function policies(s){const out=Object.create(null);for(const r of s.index.values())if(r.kind==='MCP'&&!r.restricted&&safeId(r.id))out[r.id]=policy(s,r.key);return out}
// Confirmed panel deliveries and detected host events can describe the same turn.
function recordSent(sent,host,keys,at=Date.now()){
 const day=Math.floor(at/86400000);
 for(const key of new Set(keys)){
  const byKey=sent[host]||(sent[host]={});
  const counts=byKey[key]||(byKey[key]={});
  const bucket=counts[day]||(counts[day]=[0,0]);
  bucket[0]++;bucket[1]=Math.max(bucket[1],at)
 }
}
function activity(hosts,sent){
 const result=new Map();
 for(const host of ['Codex','DSH','T3']){
  const detected=hosts?.[host]||{},requests=sent?.[host]||{};
  for(const key of new Set([...Object.keys(detected),...Object.keys(requests)])){
   const stat=result.get(key)||{uses:0,last:0,observed:0,requests:0};
   const a=detected[key]||{},b=requests[key]||{};
   for(const day of new Set([...Object.keys(a),...Object.keys(b)])){
    const [n,t]=a[day]||[0,0],[m,u]=b[day]||[0,0];
    stat.uses+=Math.max(n,m);stat.observed+=n;stat.requests+=m;stat.last=Math.max(stat.last,t,u)
   }
   result.set(key,stat)
  }
 }
 return result
}
function ranked(rows,stats,sort='uses',ascending=false){
 const get=(r,k)=>Number((k==='uses'||k==='last'?stats.get(r.key)?.[k]:r[k])||0);
 return rows.slice().sort((a,b)=>{
  const x=get(a,sort),y=get(b,sort);
  if(sort!=='uses'&&(!x||!y))return Number(!x)-Number(!y);
  return (ascending?x-y:y-x)||(sort==='uses'?get(b,'last')-get(a,'last'):0)
 })
}
function shouldSubmit(e){return e.key==='Enter'&&!e.shiftKey&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.isComposing&&e.keyCode!==229&&!e.repeat}
function submission(){let busy=false;return {get busy(){return busy},async run(fn,ack){if(busy)return {ok:false,busy:true};busy=true;try{const r=await fn();if(r?.ok===true&&r?.sent===true)ack?.();return r}catch(e){return {ok:false,message:'请求失败，草稿仍保留。'}}finally{busy=false}}}}
return {recordSent,activity,ranked,supportsMention,validLevel,mentions,paused,reference,pin,pinned,restart,defaults,builtins,create,denied,pick,block,bulk,eligible,mixed,apply,saveAs,deletePreset,serialize,preview,policy,setPolicy,policies,visible,manualMeta,syncManual,shouldSubmit,submission,safeId};
});
