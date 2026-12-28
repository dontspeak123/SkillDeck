'use strict';
(()=>{
const C=window.ACM,D=window.ACM_CATALOG,$=id=>document.getElementById(id);
function el(tag,cls,txt){const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x}
function btn(txt,cls,fn,title){const x=el('button',cls,txt);x.type='button';x.onclick=fn;if(title)x.title=title;return x}
const cacheKey='agent.composer.local.v1',gate=C.submission();
let memo={};try{memo=JSON.parse(localStorage.getItem(cacheKey)||'{}')||{}}catch{}
const s=C.create(D.rows,memo),managed=['graphify','skillspector','shopping-public','ego-platforms','douyin-local','zhihu-hotnews'];
const opened=new Set(),details=new Set(),collapsed=new Set();
let pendingGate=0,bridge=null,snap={},draftToken='',kind='',expanded=false,noticeTimer=0,statusSeq=0,reading=false,waiting=false;
let records=[],blockedSubmit=false,previewTicket='',undoTicket='',liveHost='',liveBusy=false,queryTimer=0;
let policyAck='',policyAt='',justComposed=false,shownHost='';
function toast(t){$('announce').textContent=String(t||'');clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>$('announce').textContent='',4200)}
function persist(){
 try{localStorage.setItem(cacheKey,JSON.stringify(C.serialize(s)));return true}
 catch{toast('本地保存失败，请检查磁盘权限。');return false}
}
function raw(r){
 return new Promise(resolve=>{
 if(!bridge||typeof bridge.request!=='function'){resolve({ok:false,message:'没有连接桌面端，请用桌面快捷方式打开。'});return}
 let done=false;
 const finish=v=>{if(!done){done=true;resolve(v)}};
 try{bridge.request(JSON.stringify(r),v=>{try{finish(typeof v==='string'?JSON.parse(v):v)}catch{finish({ok:false,message:'桌面端返回格式错误。'})}})}
 catch{finish({ok:false,message:'本机面板连接中断。'})}
 })
}
async function ask(op,details={}){
 const req=Object.assign({op,host:target()},details);
 let r=await raw(req);
 // The same job is polled until completed, never resubmitted.
 for(let i=0;r?.pending&&r.job&&i<900;i++){
  await new Promise(a=>setTimeout(a,i<12?75:180)); r=await raw({op:'receipt',job:r.job})
 }
 if(!r||r.pending)return {ok:false,message:'操作回执尚未确认，请先核对原窗口，不要重复提交。'};
 return r
}
function target(){return $('host').value||snap.activeHost||snap.host||'Codex'}
function verified(){
 return !!(snap.token && (snap.activeHost||snap.host)===target() && (!draftToken||draftToken===snap.token) && !blockedSubmit)
}
function selected(){return [...s.index.values()].filter(r=>s.picks.has(r.key)&&!C.denied(s,r.key)&&!C.paused(r,target()))}
const levels=['ultra','xhigh','high','medium','low','minimal','none'];
function levelOptions(){
 const values=[...new Set([...levels,s.level])];
 $('level').textContent='';
 for(const value of [...values,'自定义…'])$('level').append(el('option','',value));
 $('level').value=s.level;
}
levelOptions();
$('level').onchange=()=>{
 const v=$('level').value;
 const next=v==='自定义…'?prompt('自定义思考等级（最多 32 字）',s.level)?.trim():v;
 if(C.validLevel(next)){s.level=next;persist()}
 else if(next)toast('等级仅支持文字、数字、空格和 . _ -');
 levelOptions();updateComposer()
};
function updateComposer(){
 s.body=$('body').value;s.prefix=$('prefix').value;
 const txt=C.preview(s,target());$('out').textContent=txt;$('characters').textContent=txt.length+' 字符';
 const picks=selected();$('n').textContent='已选 '+picks.length;
 $('drawerBtn').textContent=expanded?'收起管理':picks.length?'技能 '+picks.length:'技能';
 $('level').hidden=!s.prefix.includes('{{level}}');
 const calls=C.mentions(s,target());
 if($('mentions').textContent!==calls){
  $('mentions').textContent='';
  for(const word of calls.split(' ')){
   if($('mentions').childNodes.length)$('mentions').append(' ');
   $('mentions').append(el('span','',word))
  }
 }
 $('mentions').hidden=!calls;
 $('n').title=picks.map(r=>r.label).join('\n')||'当前未指定技能或 MCP';
 const can=verified(),occupied=waiting||gate.busy;
 const notFound=picks.filter(x=>!x.registered?.includes(target()));
 $('unverified').textContent=notFound.length?'在 '+target()+' 的登记中未核实 '+notFound.length+' 项。消息可以请求使用，能否加载取决于当前会话。':'';
 $('unverified').hidden=!notFound.length;
 $('send').disabled=occupied||pendingGate>0||!can||!!snap.busy||!s.body.trim();
 $('fill').disabled=occupied||pendingGate>0||!can||!s.body.trim();$('copy').disabled=occupied||!txt;
 $('body').readOnly=occupied;
 const h=target(),same=(snap.activeHost||snap.host)===h;
 let status=can?(snap.busy?'宿主忙碌':'已定位'):blockedSubmit?'请核对原消息':draftToken&&draftToken!==snap.token?'重新确认':same&&snap.bound?'已有草稿':'等待定位';
 $('host').options[0].textContent=snap.activeHost||'跟随';
 $('conn').textContent=status;
 $('bind').className='connection'+(can&&!snap.busy?' ready':snap.bound||draftToken?' wait':'');
 let note=can?(snap.busy?'宿主正在工作或按钮不明确，暂不自动发送。':'Enter 发送到 '+h+'，Shift + Enter 换行。消息包含前置模板和指定项。'):
  blockedSubmit?'请先核对原聊天框，确认后点上方状态重新连接。':
  draftToken&&draftToken!==snap.token?'目标发生变化。请检查会话，再点击上方「重新确认」。':
  !bridge?'请通过桌面快捷方式打开。':!same?'请先切到 '+h+' 的聊天窗口。':snap.message||'打开 Codex、DSH 或 T3 的聊天窗口，等上方显示已定位。';
 const incompatible=can&&picks.some(r=>r.kind==='Skill'&&!C.supportsMention(r,h));
 $('hint').hidden=!(blockedSubmit||incompatible||draftToken&&draftToken!==snap.token);
 if(incompatible&&!blockedSubmit)note='部分技能名不兼容 '+h+'，已改为按名称请求。请在「技能 → 已选」核对。';
 $('bind').title=note+' 点击重新确认。';$('host').title=$('host').value?'固定目标助手':'自动跟随当前助手';
 $('hint').textContent=note;$('hint').title=note;
 $('dock').textContent=snap.docked?'独立窗口':'贴靠输入框';$('dock').classList.toggle('on',!!snap.docked);$('close').hidden=!snap.docked;
}
function refreshTpl(){
 const a=$('tpl');a.textContent='';
 for(const p of [C.builtins[0],...s.presets,...C.builtins.slice(1)]){const o=el('option','',p.name);o.value=p.name;a.append(o)}
 a.value=s.active;$('prefix').value=s.prefix;const custom=s.presets.some(p=>p.name===s.active);
 $('name').value=custom?s.active:'';$('delTpl').disabled=!custom;
}
function stateFor(r){return r.kind==='MCP'?snap.states?.[r.id]:null}
function stateText(r){
 const v=stateFor(r);if(!v)return r.userAdded?'仅登记':'';
 return v.status.replace('共享代理：','').replace('未配置','未接入')
}
const sortKey='agent.composer.ranking.v1';
let prefs={};
try{prefs=JSON.parse(localStorage.getItem(sortKey)||'{}')||{}}catch{}
let sent=prefs.sent&&typeof prefs.sent==='object'&&!Array.isArray(prefs.sent)?prefs.sent:{};
let grouped=prefs.grouped===true,ascending=prefs.ascending===true,history={},stats=C.activity({},sent),limit=80;
if([...$('order').options].some(o=>o.value===prefs.order))$('order').value=prefs.order;
function sortControls(){
 $('grouped').setAttribute('aria-pressed',String(grouped));
 $('direction').textContent=ascending?'↑':'↓';
 $('direction').title=ascending?'当前升序，点击切换降序':'当前降序，点击切换升序';
 $('direction').setAttribute('aria-label',$('direction').title);
 $('order').title='同一助手同一天取检测轮数和面板发送次数的较大值。重新扫描可更新记录。';
}
function saveRanking(){
 try{localStorage.setItem(sortKey,JSON.stringify({sent,grouped,ascending,order:$('order').value}))}
 catch{toast('排序和使用次数未能保存，请检查本机存储。')}
}
function refreshRanking(data){
 if(data)history=data;
 stats=C.activity(history.hosts,sent);
 $('order').title='同一助手同一天按检测轮数和发送次数的较大值估算。仅统计面板确认发送。'+(history.unavailable?.length?' 上次读取失败：'+history.unavailable.join('、'):'')
}
function categories(){
 const select=$('category'),was=select.value;
 select.length=1;
 for(const group of [...new Set([...s.index.values()].map(r=>r.group))].sort((a,b)=>a.localeCompare(b,'zh-CN'))){
  select.append(el('option','',group))
 }
 select.value=was;if(select.selectedIndex<0)select.value=''
}
function rerank(){
 opened.clear();collapsed.clear();sortControls();saveRanking();render(true)
}
$('direction').onclick=()=>{ascending=!ascending;rerank()};
$('order').onchange=()=>{ascending=false;rerank()};
$('grouped').onclick=()=>{grouped=!grouped;rerank()};
$('category').onchange=()=>{collapsed.clear();render(true)};
sortControls();categories();
function timeLabel(t,full=false){
 if(!t)return '未知';
 const d=new Date(t),pad=n=>String(n).padStart(2,'0');
 const day=pad(d.getMonth()+1)+'-'+pad(d.getDate());
 if(full)return d.getFullYear()+'-'+day+' '+pad(d.getHours())+':'+pad(d.getMinutes());
 return d.getFullYear()===new Date().getFullYear()?day:d.getFullYear()+'-'+day
}
function usageDetail(r){
 const v=stats.get(r.key);
 const dates='最近使用 '+timeLabel(v?.last,true)+'　修改 '+timeLabel(r.modifiedAt,true)+'　加入 '+timeLabel(r.addedAt,true)+(r.estimatedAdded?'（按源文件创建时间估算）':'');
 return '使用约 '+(v?.uses||0)+' 次 · 检测 '+(v?.observed||0)+' 轮 · 面板确认发送 '+(v?.requests||0)+' 次\n'+dates
}
function currentRows(){
 const scope=$('scope').value,category=$('category').value;
 return C.visible(s,$('find').value,kind).filter(r=>{
  if(category&&category!==r.group)return false;
  switch(scope){
   case 'pick':return s.picks.has(r.key)&&!C.paused(r,target());
   case 'registered':return r.registered?.includes(target());
   case 'paused':return C.paused(r,target());
   case 'pin':return C.pinned(s,r.key);
   case 'block':return s.blocked.has(r.key);
   case 'add':return r.userAdded;
   case 'locked':return r.locked;
   case 'live':return !!stateFor(r)?.observed||/(心跳|已核 [1-9])/.test(stateFor(r)?.detail||'')&&!/外部管理|未配置|未接管/.test(stateFor(r)?.status||'');
  }
  return true
 })
}
function toggle(label,st,fn,disabled=false){
 const b=btn('','switch',fn,label);b.setAttribute('role',st==='some'?'checkbox':'switch');
 b.setAttribute('aria-label',label);b.setAttribute('aria-checked',st==='all'?'true':st==='some'?'mixed':'false');b.disabled=disabled;return b
}
function choose(title,items,note){
 const d=$('chooseDlg'),box=$('choices');$('chooseTitle').textContent=title;box.textContent='';$('choiceNote').textContent=note||'';
 for(const item of items){
  const x=btn(item.text,item.cls||'',()=>{d.close();item.fn()},item.title);x.disabled=!!item.disabled;box.append(x)
 }
 if(!d.open)d.showModal()
}
$('chooseClose').onclick=()=>$('chooseDlg').close();
function linkChoice(k){
 const r=s.index.get(k);if(!r)return;
 $('category').value='';$('scope').value='';setKind('');$('find').value=r.id;details.add(k);render(true)
}
function renderDetail(r,entry){
 const k=r.key,d=el('div','detail'),st=stateFor(r);
 d.append(el('p','usageInfo',usageDetail(r)),el('p','','按助手和日期合并，取检测轮数与发送次数的较大值。检测包含 Codex、DSH 可识别的技能读取和 MCP 调用。T3 仅计面板确认发送。'));
 d.append(el('strong','',r.desc),el('p','',r.kind+' · '+r.id+'　'+(r.discovery||r.hosts||'仅登记')));
 if(C.paused(r,target()))d.append(el('p','error','在 '+target()+' 的已知来源中处于停用状态。本轮不附加这个 ID，宿主设置变更后请重新扫描。'));
 if(st)d.append(el('p','runtime-detail',st.status+' · '+st.detail));
 if(target()==='DSH'&&r.kind==='Skill'&&!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(C.reference(r,'DSH'))){
  d.append(el('p','error','DSH 的技能工具要求小写字母、数字和连字符。原名可能无法加载。'));
  if(r.id==='diaoyan_skill'&&!r.userAdded)d.append(btn('准备 DSH 兼容副本','secondary',()=>window.forms.install(k)));
 }
 if(r.missing)d.append(el('p','error','位置已失效，重新选择文件后才可使用。'));
 if(s.blocked.has(k))d.append(el('p','error','面板禁用已生效。消息中附带禁止调用要求，宿主的独立入口需在宿主端停用。'));
 if(r.kind==='MCP')d.append(el('p','',C.policy(s,k)==='keep'?'已选择常驻。应用策略后在已授权代理上生效。':C.policy(s,k)==='deny'?'已选择禁用。请核实代理策略和宿主设置。':'默认按需。没有新的心跳时，无法确认是否正在运行。'));
 const links=new Set([...(r.links||[]),...[...s.index.values()].filter(x=>x.links?.includes(k)).map(x=>x.key)]);
 if(links.size){
  const panel=el('div');panel.append(el('span','','相关项　'));
  for(const key of links){
   const v=s.index.get(key);if(!v)continue;
   panel.append(btn(v.label,'',()=>linkChoice(key),'定位 '+v.id));
  }
  d.append(panel);
  const allowed=[...links].filter(key=>s.index.has(key)&&!C.denied(s,key)&&!C.paused(s.index.get(key),target()));
  if(allowed.length)d.append(btn('指定关联项','secondary',()=>{C.bulk(s,allowed,true);changed();toast('已指定 '+allowed.length+' 个可用关联项。')}));
 }
 if(st?.managed&&r.kind==='MCP'){
  const sleeping=['休眠','按需'].includes(st.status);
  if(sleeping||['已唤醒','已运行'].includes(st.status)){
   const action=btn(sleeping?'唤醒服务':'立即休眠','secondary',async()=>{
    const reply=await ask('control',{id:r.id,action:sleeping?'wake':'sleep'});toast(reply.message)
   });
   action.disabled=C.denied(s,r.key)||(!sleeping&&s.keep.has(r.key));d.append(action)
  }
 }
 if(r.userAdded){
  d.append(btn('编辑登记','',()=>window.forms.edit(k)),btn('删除登记','',()=>window.forms.remove(k)));
  const meta=records.find(m=>m.key===k);
  if(meta?.sourceKind==='skill'&&!r.missing)d.append(btn('安装技能副本','secondary',()=>window.forms.install(k)));
  if(meta?.sourceKind==='program'&&!r.missing)d.append(btn('接入按需代理','secondary',()=>window.forms.trust(k)));
 }
 if(!r.locked||C.paused(r,target()))d.append(btn('宿主设置','',()=>window.forms.hostControl(k)));
 entry.append(d)
}
function displayRow(r,group){
 const k=r.key,paused=C.paused(r,target()),locked=r.locked||r.restricted,blocked=s.blocked.has(k),picked=s.picks.has(k)&&!paused,pinned=C.pinned(s,k),open=details.has(k);
 const entry=el('div','entry'+(picked?' chosen':'')+(locked?' locked':'')+(blocked?' blocked':'')+(open?' opened':''));
 entry.dataset.key=k;
 const row=el('div','row flex');
 row.append(el('span',r.kind==='MCP'?'type service':'type',r.kind==='MCP'?'MCP':'技能'));
 const title=btn('','title grow',()=>{if(open)details.delete(k);else details.add(k);render()},r.desc+'\n'+r.id+' · '+(r.discovery||r.hosts));
 title.setAttribute('aria-expanded',String(open));title.append(el('b','',r.label),el('small','',grouped?r.id:r.group+' · '+r.id));row.append(title);
 const order=$('order').value,v=stats.get(k),metric=order==='uses'?(v?.uses||0)+' 次':timeLabel(order==='last'?v?.last:r[order]);
 const number=el('span','metric'+(order==='uses'&&v?.uses?' used':''),order==='addedAt'&&r.estimatedAdded?'≈ '+metric:metric);
 number.title=usageDetail(r);row.append(number);
 const st=paused?'此端停用':stateText(r);if(st){const tag=el('span','tag'+(/已运行|已唤醒|处理中|保留中/.test(st)?' alive':''),st);tag.title=stateFor(r)?.detail||st;row.append(tag)}
 if(!locked){
  const pin=btn(r.kind==='Skill'?(pinned?'已固定':'固定'):(pinned?'常驻':'按需'),'tiny'+(pinned?' fixed':''),()=>{C.pin(s,k,!pinned);changed()},r.kind==='Skill'?'切换模板或全关时保留此技能':'切换常驻或按需。点击应用当前策略后在代理上生效');
  pin.disabled=blocked||paused;pin.setAttribute('aria-pressed',String(pinned));
  const ban=btn(blocked?'解除禁用':'禁用','tiny'+(blocked?' denied':''),()=>{C.block(s,k,!blocked);changed();if(r.kind==='MCP')applyOne(r);if(s.blocked.has(k)){details.add(k);render();toast('面板已禁用。要限制助手自带入口，请点详情里的「宿主设置」。')}},'面板禁用优先于开关和模板，宿主内置工具请另核对');
  ban.setAttribute('aria-pressed',String(blocked));row.append(pin,ban)
 }else row.append(el('small','',r.missing?'路径失效':'来源停用'));
 row.append(toggle('指定 '+r.label,picked?'all':'none',()=>{C.pick(s,k,!picked);changed()},!!locked||blocked||paused));
 entry.append(row);if(open)renderDetail(r,entry);group.append(entry)
}
function render(reset=false){
 const box=$('list'),pos=reset?0:box.scrollTop,rows=C.ranked(currentRows(),stats,$('order').value,ascending),search=!!$('find').value.trim()||!!$('scope').value||!!$('category').value;
 if(reset)limit=80;
 const gs=new Map();if(grouped)for(const r of rows){if(!gs.has(r.group))gs.set(r.group,[]);gs.get(r.group).push(r)}
 const frag=document.createDocumentFragment();
 $('stats').textContent=rows.length+' / '+s.index.size+' 项';
 const keys=rows.filter(x=>!C.paused(x,target())).map(r=>r.key);
 $('all').disabled=!C.eligible(s,keys).length;$('none').disabled=!rows.some(r=>s.picks.has(r.key)&&!s.retained.has(r.key));
 $('batch').disabled=!rows.length;
 if(!grouped){
  for(const r of rows.slice(0,limit))displayRow(r,frag);
  if(rows.length>limit)frag.append(btn('显示更多 · 剩余 '+(rows.length-limit)+' 项','nextRows',()=>{limit+=80;render()}))
 }else if(!search&&(reset||!opened.size&&!collapsed.size)&&gs.size){
  opened.clear();opened.add(gs.keys().next().value)
 }
 for(const [name,items] of gs){
  const g=el('div','group'),head=el('div','grouphead flex');
  const list=items.filter(x=>!C.paused(x,target())).map(x=>x.key),ok=C.eligible(s,list),picked=ok.filter(k=>s.picks.has(k)).length;
  const wantOpen=search?!collapsed.has(name):opened.has(name);
  const open=btn('','open grow',()=>{const set=search?collapsed:opened;if(set.has(name))set.delete(name);else set.add(name);if(!search){if(set.has(name))collapsed.delete(name);else collapsed.add(name)}render()});
  open.setAttribute('aria-expanded',String(wantOpen));open.append(el('span','chev'),el('span','',name),el('small','',items.length+' 项'));
  const state=C.mixed(s,list);
  head.append(open,el('small','',picked+' / '+ok.length+' 可用'),toggle('整组指定 '+name,state,()=>{if(state!=='all'){opened.add(name);collapsed.delete(name)}C.bulk(s,list,state!=='all');changed()},!ok.length));
  g.append(head);if(wantOpen)for(const r of items)displayRow(r,g);frag.append(g)
 }
 if(!rows.length)frag.append(el('div','zero','没找到匹配项。可改用英文 ID 搜索，或手动添加。'));
 box.textContent='';box.append(frag);box.scrollTop=pos
}
function setKind(val){
 kind=val;
 for(const [id,v] of [['both',''],['skill','Skill'],['mcp','MCP']])$(id).setAttribute('aria-pressed',String(v===kind))
}
function clearLive(){
 previewTicket='';$('liveApply').disabled=true;
 if(!undoTicket){$('liveActions').hidden=true;$('liveChanges').hidden=true}
}
function changed(){
 clearLive();persist();updateComposer();render();policySummary()
}
function syncRecords(items,focus){
 records=items||[];C.syncManual(s,records);categories();
 if(focus){$('category').value='';setKind('');$('scope').value='add';$('find').value=focus;collapsed.clear()}
 changed()
}
function scopeKeys(){return currentRows().filter(r=>!r.locked&&!r.restricted&&!C.paused(r,target())).map(r=>r.key)}
for(const [id,v] of [['both',''],['skill','Skill'],['mcp','MCP']])$(id).onclick=()=>{setKind(v);collapsed.clear();render(true)};
$('scope').onchange=()=>{collapsed.clear();render(true)};
$('find').oninput=()=>{collapsed.clear();render(true)};
$('all').onclick=()=>{C.bulk(s,scopeKeys(),true);changed()};
$('none').onclick=()=>{C.bulk(s,scopeKeys(),false);changed()};
$('batch').onclick=()=>{
 const keys=scopeKeys();
 const act=(p,v)=>{if(p==='block'&&!confirm((v?'禁用':'解除禁用')+'当前结果中 '+keys.length+' 项？该操作会影响面板和本项目的 MCP 桥。'))return;
 for(const k of keys)C[p](s,k,v);changed();
 if(p==='block')applyPolicies(keys.filter(k=>k.startsWith('MCP:')))};
 choose('批量处理 '+keys.length+' 个可用项',[
 {text:'固定技能、常驻 MCP',fn:()=>act('pin',true)},
 {text:'取消固定、改为按需',fn:()=>act('pin',false)},
 {text:'禁用这些项目',fn:()=>act('block',true)},
 {text:'解除这些项目的禁用',fn:()=>act('block',false)}],
 '仅针对当前筛选结果。批量固定不会解除禁用。')
};
function policySummary(){
 const ps=C.policies(s),values=Object.values(ps),h=target();
 $('policyHost').textContent=h;
 const count=Object.values(snap.states||{}).filter(v=>/休眠|按需|处理中|已运行|已唤醒|保留中|^启动中/.test(v.status)).length;
 const extra=policyAt===h&&policyAck===JSON.stringify(ps)?'已保存到本地代理。':'';
 for(const mode of ['keep','auto','deny'])$(mode+'Count').textContent=values.filter(v=>v===mode).length;
 $('verifiedCount').textContent='已核实活动或休眠 '+count+' 项。'+extra;
}
async function applyPolicies(keys){
 const ps=C.policies(s),h=target();
 if(keys){const only=new Set(keys);for(const id of Object.keys(ps))if(!only.has('MCP:'+id))delete ps[id]}
 if(!Object.keys(ps).length)return;
 if(keys){pendingGate++;updateComposer()}
 const r=keys?await ask('panelGate',{host:h,flags:Object.fromEntries(Object.keys(ps).map(k=>[k,ps[k]==='deny']))}):await ask('optimize',{host:h,policies:ps});
 if(keys){pendingGate--;updateComposer()}
 if(r.ok&&!keys){policyAck=JSON.stringify(ps);policyAt=h}
 if(h===target()){
  $('liveStatus').textContent=r.message||'已保存本项目的策略。';
  if(r.states)snap.states=r.states;
  policySummary();if(expanded)render()
 }
 if(!r.ok||!keys)toast(r.message||'已保存。')
}
function applyOne(r){return applyPolicies([r.key])}
function translated(v){return ({auto:'按需',keep:'常驻',deny:'禁用'})[v]||v}
async function live(op){
 if(liveBusy)return;
 const h=target(),isPreview=op==='livePreview',apply=op==='liveApply',token=apply?previewTicket:undoTicket;
 if(!isPreview&&(!token||liveHost!==h))return toast('请重新预览。');
 const ps=C.policies(s),policies={};for(const id of managed)if(ps[id])policies[id]=ps[id];
 const before=JSON.stringify(ps);
 liveBusy=true;$('liveStatus').textContent='正在核验工作台状态…';
 const r=await ask(op,isPreview?{policies}:{token,confirmed:true});
 liveBusy=false;
 if(h!==target())return toast('目标助手已变更，请重新核对工作台状态。');
 if(isPreview&&JSON.stringify(C.policies(s))!==before){clearLive();$('liveStatus').textContent='选择已变更，请重新预览。';return}
 liveHost=h;
 if(isPreview)previewTicket=r.ok?r.token||'':'';
 else if(apply&&r.token){previewTicket='';undoTicket=r.token}
 else if(!apply&&r.ok)undoTicket='';
 $('liveStatus').textContent=r.message||'已读取工作台策略。';
 const lines=[...(r.changes||[]).map(x=>x.name+'　'+translated(x.before)+' → '+translated(x.after)+'\n'+x.scope),...(r.skipped||[]).map(x=>x.name+'　'+x.reason)];
 $('liveChanges').textContent=lines.join('\n');$('liveChanges').hidden=!lines.length;
 $('liveActions').hidden=!previewTicket&&!undoTicket;
 $('liveApply').disabled=!previewTicket;$('liveRollback').disabled=!undoTicket
}
for(const id of ['livePreview','liveApply','liveRollback'])$(id).onclick=()=>live(id);
$('applyPolicy').onclick=()=>applyPolicies();
function switchPane(settings){
 $('drawer').classList.toggle('show-settings',settings);
 $('libraryTab').setAttribute('aria-pressed',String(!settings));
 $('settingsTab').setAttribute('aria-pressed',String(settings));
}
$('libraryTab').onclick=()=>switchPane(false);
$('settingsTab').onclick=()=>switchPane(true);
function resize(){
 const preview=!$('preview').hidden;
 $('drawer').hidden=!expanded;updateComposer();
 $('drawerBtn').setAttribute('aria-expanded',String(expanded));$('showPreview').setAttribute('aria-expanded',String(preview));
 ask('resize',{expanded,preview});
}
$('drawerBtn').onclick=()=>{expanded=!expanded;resize();if(expanded){switchPane(false);render()}};
$('n').onclick=()=>{expanded=true;switchPane(false);$('category').value='';setKind('');$('find').value='';$('scope').value='pick';collapsed.clear();resize();render(true)};
$('showPreview').onclick=()=>{$('preview').hidden=!$('preview').hidden;updateComposer();resize()};
$('collapsePreview').onclick=()=>$('showPreview').click();
$('dock').onclick=async()=>{
 const value=!snap.docked;if(value){expanded=false;$('preview').hidden=true;resize()}
 const r=await ask('dock',{value});
 if(r.ok){snap.docked=r.docked;updateComposer()}else toast(r.message)
};
$('fold').onclick=async()=>{
 const r=await ask('fold');if(!r.ok)toast(r.message)
};
$('close').onclick=()=>ask('close');
$('prefix').oninput=updateComposer;
$('body').oninput=()=>{
 if(!$('body').value){draftToken='';blockedSubmit=false}
 else if(!draftToken)draftToken=verified()?snap.token:'unbound';
 updateComposer()
};
$('body').oncompositionstart=()=>{justComposed=true};
$('body').oncompositionend=()=>setTimeout(()=>{justComposed=false},65);
$('body').onkeydown=e=>{
 if(!justComposed&&C.shouldSubmit(e)){e.preventDefault();deliver('send')}
};
async function deliver(op){
 if(waiting||gate.busy)return;
 if(pendingGate)return toast('正在保存 MCP 禁用状态，请稍后发送。');
 updateComposer();
 if(!s.body.trim())return toast('请先填写任务正文。');
 if(!verified()||(op==='send'&&snap.busy))return toast($('hint').textContent);
 const h=target(),token=snap.token,txt=$('out').textContent,initial=s.body,keys=selected().map(r=>r.key);
 waiting=true;updateComposer();
 const r=await gate.run(()=>ask(op,{text:txt,host:h,token}),()=>{
  if(op==='send'){C.recordSent(sent,h,keys);refreshRanking();saveRanking()}
  if($('body').value===initial){$('body').value='';draftToken='';blockedSubmit=false;C.restart(s);refreshTpl();render()}
 });
 waiting=false;
 if(!r.sent&&(r.filled||/重复|未确认|已点击/.test(r.message||'')))blockedSubmit=true;
 if(r.sent||r.filled)snap.token='';
 updateComposer();toast(r.message||'请检查原聊天框。');refreshStatus()
}
$('send').onclick=()=>deliver('send');$('fill').onclick=()=>deliver('fill');
$('copy').onclick=async()=>{
 updateComposer();const txt=$('out').textContent;if(!txt)return;
 if(bridge){const r=await ask('copy',{text:txt});toast(r.message);return}
 try{await navigator.clipboard.writeText(txt);toast('已复制完整消息。')}catch{toast('请展开预览手动复制。')}
};
function loadPreset(name){C.apply(s,name);refreshTpl();changed()}
$('tpl').onchange=()=>loadPreset($('tpl').value);
$('recommend').onclick=async()=>{loadPreset(C.defaults.name);await applyPolicies()};
$('newTpl').onclick=()=>{
 if(($('prefix').value!==([...C.builtins,...s.presets].find(p=>p.name===s.active)?.prefix||''))&&!confirm('放弃未保存的前置文字？'))return;
 loadPreset('空白模板');$('name').value='';$('prefix').focus()
};
$('save').onclick=()=>{
 try{const n=$('name').value.trim();if(s.presets.some(p=>p.name===n)&&!confirm('覆盖同名模板？'))return;
 C.saveAs(s,n);refreshTpl();if(persist())toast('已保存模板和常驻选择。')}
 catch(e){toast(e.message)}
};
$('delTpl').onclick=()=>{if(confirm('删除当前自定义模板？')&&C.deletePreset(s,s.active)){refreshTpl();changed()}};
$('reset').onclick=()=>{
 if($('body').value&&!confirm('清空本条正文，并重新载入当前模板？'))return;
 $('body').value='';draftToken='';blockedSubmit=false;C.restart(s);refreshTpl();changed()
};
function stateFingerprint(x){
 return JSON.stringify(Object.entries(x||{}).map(([k,v])=>[k,v.status,v.detail,v.policy]))
}
async function refreshStatus(explicit=false){
 if(!bridge||reading&&!explicit)return;
 const seq=++statusSeq;reading=true;
 const r=await ask('status',{host:$('host').value});if(seq!==statusSeq)return;
 reading=false;if(!r.ok){snap={};updateComposer();return}
 const previous=shownHost,diff=stateFingerprint(snap.states)!==stateFingerprint(r.states);
 snap=r;shownHost=target();
 if(previous!==target()){
  undoTicket='';clearLive();$('liveRollback').disabled=true;$('liveStatus').textContent=''
 }
 if(explicit){
  draftToken=$('body').value?r.token||'unbound':'';blockedSubmit=false;
  toast(verified()?'已核对 '+target()+' 聊天框。':r.message||'请先切到目标会话。')
 }
 updateComposer();policySummary();if((diff||previous!==target())&&expanded)render()
}
$('host').onchange=()=>{draftToken=$('body').value?'unbound':'';snap.token='';updateComposer();refreshStatus(true)};
$('bind').onclick=()=>refreshStatus(true);
$('refresh').onclick=async()=>{
  const r=await ask('manualList');if(r.ok){refreshRanking({});syncRecords(r.items);toast('已刷新手动登记。')}else toast(r.message)
 };
 $('configureHost').onclick=async()=>{const r=await ask('configureHost',{host:target()});toast(r.message);if(r.ok)refreshStatus(true)};
 $('configureWorkbench').onclick=async()=>{const r=await ask('configureWorkbench');toast(r.message);if(r.ok)refreshStatus()};
 $('observe').onclick=async()=>{const r=await ask('observe',{host:target()});toast(r.message);if(r.ok&&r.states){snap.states=r.states;render();policySummary()}};
async function attached(){
 if(!window.deck||bridge===window.deck)return;
 bridge=window.deck;refreshStatus();
 const r=await ask('manualList');if(r.ok){refreshRanking(r.activity);syncRecords(r.items)}else toast(r.message);
 clearInterval(queryTimer);queryTimer=setInterval(()=>{if(!waiting)refreshStatus()},850)
}
window.panel={$,el,btn,ask,choose,s,C,toast,render,target,loadPreset,changed,applyOne,syncRecords,refreshTpl,manual:()=>records};
window.addEventListener('deck-ready',attached);
refreshTpl();updateComposer();render();policySummary();attached();
})();
