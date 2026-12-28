'use strict';
(()=>{
const {$,el,btn,ask,choose,s,C,toast,render,target,loadPreset,changed,syncRecords,refreshTpl,manual}=window.panel;
let old=null,found=[],chosen=null,verified='',busy=false;
const hint=(t,error=false)=>{$('mCheck').textContent=t;$('mCheck').classList.toggle('error',error)};
function resetSource(){
 verified='';found=[];chosen=null;$('mFound').textContent='';
 const kind=$('mKind').value;$('mProgram').hidden=kind!=='program';$('mId').readOnly=!!old||kind!=='program';
 $('mPath').placeholder=({skill:'选择单个 SKILL.md',folder:'选择技能目录或含多个技能的上一级目录',mcp:'选择 JSON、TOML、YAML 或 DSH 配置',program:'选择 MCP 的 .py、.js 或 .exe 入口'})[kind];
 if(!old)$('mId').value='';
 hint(kind==='program'?'这里只登记位置。需要接入按需代理时，还要核对实际命令。':'核验后可设置中文名和分类。保存登记不会执行文件或改变宿主配置。')
}
function open(key){
 old=manual().find(x=>x.key===key)||null;
 $('mTitle').textContent=old?'编辑登记':'手动添加';
 $('mKind').disabled=!!old;$('mKind').value=old?.sourceKind||'skill';
 for(const [id,k] of [['mPath','path'],['mId','id'],['mLabel','label'],['mDesc','desc'],['mCwd','cwd']])$(id).value=old?.[k]||'';
 $('mGroup').value=old?.group||'手动添加';$('mHosts').value=old?.hosts||'Codex、DSH、T3';
 $('mLinks').value=(old?.links||[]).join(', ');$('mArgs').value=JSON.stringify(old?.args||[]);
 $('mGroups').textContent='';for(const name of new Set([...s.index.values()].map(r=>r.group))){const o=el('option');o.value=name;$('mGroups').append(o)}
 resetSource();$('manualDlg').showModal();$('manualDlg').scrollTop=0
}
$('manAdd').onclick=()=>open('');
$('mCancel').onclick=$('mClose').onclick=()=>$('manualDlg').close();
$('mKind').onchange=()=>{$('mPath').value='';$('mLabel').value='';$('mDesc').value='';resetSource()};
$('mPath').oninput=resetSource;
async function browse(cwd){
 const r=await ask('browse',{kind:cwd?'cwd':$('mKind').value});
 if(!r.ok)return hint(r.message,true);
 if(cwd){$('mCwd').value=r.path;return}
 $('mPath').value=r.path;resetSource();await inspect()
}
$('mBrowse').onclick=()=>browse(false);$('mBrowseCwd').onclick=()=>browse(true);
function selectFound(i){
 chosen=found[i];if(!chosen)return;
 const existing=s.index.has(chosen.kind+':'+chosen.id)&&!old;
 if(!old){$('mId').value=chosen.id;$('mLabel').value=chosen.label||chosen.id;$('mDesc').value=chosen.desc||''}
 hint((existing?'已有相同 ID，原项目会保留。':'已核验 '+found.length+' 项。')+(chosen.path?'\n'+chosen.path:'')+(old&&chosen.id!==old.id?'　ID 已变更，请另行添加。':''),existing)
}
async function inspect(){
 const path=$('mPath').value.trim().replace(/^"(.*)"$/,'$1'),kind=$('mKind').value;
 if(!path)return hint('请先填入本机路径或点浏览。',true);
 $('mPath').value=path;resetSource();hint('正在读取项目名称…');
 const r=await ask('inspect',{kind,path});
 if($('mPath').value.trim()!==path||$('mKind').value!==kind||!$('manualDlg').open)return;
 if(!r.ok)return hint(r.message,true);
 found=r.items||[];
 if(!found.length)return hint('没找到可用条目。请核对技能文件头中的 name 或 MCP 配置中的 servers 表。',true);
 verified=path;
 let i=old?found.findIndex(v=>v.id===old.id):found.findIndex(v=>!s.index.has(v.kind+':'+v.id));
 if(i<0)i=0;
 if(found.length>1){
  const pick=el('select');pick.setAttribute('aria-label','选择一个候选');
  found.forEach((v,index)=>{const o=el('option','',v.id+(s.index.has(v.kind+':'+v.id)?' · 已登记':''));o.value=String(index);pick.append(o)});
  pick.value=String(i);pick.onchange=()=>selectFound(Number(pick.value));$('mFound').append(pick);
  if(!old){
   const count=found.filter(v=>!s.index.has(v.kind+':'+v.id)).length;
   if(count)$('mFound').append(btn('批量添加 '+count+' 个新项目','link',batchAdd,'保留现有登记，统一使用下方分类和适用助手'))
  }
 }
 selectFound(i)
}
$('mInspect').onclick=inspect;
function candidate(row){
 const kind=row.kind,id=row.id,sourceKind=kind==='Skill'?'skill':$('mKind').value;
 return {key:kind+':'+id,kind,id,label:row.label||id,desc:row.desc||'',sourceKind,path:row.path||verified,
         group:$('mGroup').value.trim()||'手动添加',hosts:$('mHosts').value,args:[],cwd:'',links:[]}
}
async function batchAdd(){
 if(busy||old||verified!==$('mPath').value)return;
 const items=found.filter(v=>!s.index.has(v.kind+':'+v.id)).map(candidate);
 if(!items.length||!confirm('登记 '+items.length+' 个新项目？现有同名项目保持不变，之后可单独改名。'))return;
 await save('manualBatch',{items},'')
}
async function save(op,data,id){
 busy=true;$('mSave').disabled=true;
 try{
  const r=await ask(op,data);if(!r.ok)return hint(r.message,true);
  $('manualDlg').close();syncRecords(r.items,id);$('scope').value='add';render(true);toast(r.message||'已保存到本地目录。')
 }finally{busy=false;$('mSave').disabled=false}
}
$('mSave').onclick=async()=>{
 if(busy)return;
 const path=$('mPath').value.trim(),source=$('mKind').value,program=source==='program';
 let args=[];try{args=program?JSON.parse($('mArgs').value.trim()||'[]'):[]}catch{return hint('参数需要用 JSON 数组，例如 ["--stdio"]。',true)}
 if(!Array.isArray(args)||args.some(v=>typeof v!=='string'))return hint('每个参数必须是字符串。',true);
 const cwd=program?$('mCwd').value.trim():'';
 const preserve=!!old&&old.path===path&&old.cwd===cwd&&JSON.stringify(old.args)===JSON.stringify(args);
 if(!preserve&&(!chosen||verified!==path))return hint('来源变化后请先点「核验」。',true);
 const id=$('mId').value.trim(),kind=['skill','folder'].includes(source)?'Skill':'MCP',k=kind+':'+id;
 if(!C.safeId(id)||old&&old.key!==k)return hint('ID 不正确。修改真实 ID 需要重新添加。',true);
 if(!old&&[...s.index.keys()].some(x=>x.toLowerCase()===k.toLowerCase()))return hint('已有相同 ID，可在列表搜索原条目。',true);
 const links=[...new Set($('mLinks').value.split(/[,，\s]+/).filter(Boolean))];
 if(links.some(x=>!s.index.has(x)||x===k))return hint('关联 ID 需是目录中的其他项目，格式为 Skill:名称 或 MCP:名称。',true);
 const item={...candidate({id,kind,path:chosen?.path||path}),label:$('mLabel').value.trim()||id,desc:$('mDesc').value.trim(),
             links,cwd,args,edit:!!old,preserveSource:preserve};
 await save('manualSave',{item},id)
};
async function remove(key){
 if(!confirm('删除该项目的面板登记？原文件会保留。手动 MCP 的本地启动授权也会撤销。'))return;
 const r=await ask('manualDelete',{key});if(!r.ok)return toast(r.message);
 syncRecords(r.items);toast(r.message||'已删除登记。')
}
function importItems(items){
 const rows=items.filter(p=>p&&typeof (p.prefix??p.body)==='string'&&String(p.prefix??p.body).trim()).slice(0,250);
 if(!rows.length)return toast('没有找到含正文的模板。');
 choose('导入前置模板',rows.map((p,i)=>{
  const text=p.prefix??p.body;
  const name=String(p.name||'导入模板 '+(i+1)).trim().slice(0,64);
  return {text:name,title:text.slice(0,170),fn:()=>{
   if(text.length>40000)return toast('模板超过 40000 字符。');
   $('prefix').value=text;s.prefix=text;$('name').value=name;changed();
   toast('已载入前置文字。核对内容后点保存，原模板未改变。')
  }}
 }),'只复制选定的前置文字，不执行导入内容。')
}
$('importDots').onclick=async()=>{
 const r=await ask('dots');if(!r.ok)return toast(r.message);importItems(r.items||[])
};
$('importTpl').onclick=()=>$('tplFile').click();
$('tplFile').onchange=async e=>{
 const f=e.target.files[0];if(!f)return;e.target.value='';
 try{
  if(f.size>1000000)return toast('模板文件不能超过 1 MB。');
  const text=await f.text();if(!/\.json$/i.test(f.name))return importItems([{name:f.name.replace(/\.[^.]*$/,''),prefix:text}]);
  const data=JSON.parse(text);
  importItems(Array.isArray(data)?data:Array.isArray(data.templates)?data.templates:Array.isArray(data.presets)?data.presets:[data])
 }catch{toast('模板文件格式错误，请选择 TXT、Markdown 或包含 name 和 body 的 JSON。')}
};
async function install(k){
 const h=target(),r=await ask('installPlan',{key:k,host:h});
 if(!r.ok)return toast(r.message);
 choose('安装技能副本',r.items.map(it=>({text:it.text,title:it.note,fn:async()=>{
  const done=await ask('installCommit',{token:it.token,host:h});toast(done.message);if(done.ok)$('refresh').click()
 }})),r.message)
}
async function trust(k){
 const r=await ask('trust',{key:k});toast(r.message);if(r.ok)hostControl(k)
}
async function hostControl(k){
 const h=target(),row=s.index.get(k);
 const r=await ask('hostPlan',{key:k,host:h});if(!r.ok)return toast(r.message);
 choose(h+' · '+row.label,(r.items||[]).map(it=>({text:it.text,disabled:it.disabled,title:it.note,fn:async()=>{
  const done=await ask('hostCommit',{host:h,token:it.token});toast(done.message);
  // Changing one host setting must never grant access on another host or remove a global ban.
  if(done.ok)$('refresh').click()
 }})),r.message)
}
window.forms={edit:open,remove,trust,hostControl,install};
})();
