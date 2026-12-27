"use strict";
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const main=$('#main'),topbar=$('#top'),modal=$('#modal'),tray=$('#tray'),upload=$('#upload');
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const button=(action,label,cls='',attrs='')=>'<button type="button" class="'+cls+'" data-act="'+action+'" '+attrs+'>'+label+'</button>';
const option=(value,label,on)=>'<option value="'+esc(value)+'" '+(on?'selected':'')+'>'+esc(label)+'</option>';
const count=(n,unit='item')=>n+' '+unit+(n===1?'':'s');
const flag=(on)=>on?' checked':'';
const oneMin=60000;
let profiles=[], me, owner=false, canCreate=false, token='', page='photos', mode='family', lang='en';
try{lang=localStorage.folioLang==='da'?'da':'en';}catch{}
let remembered=false,expires=0;
let catalog,items=new Map(),visible=[],selected=new Set(),selecting=false, order='new',folder='',year='',kind='',query='';
let book,editing=false,slideIndex,slides=[],timer,toastTimer,hideTimer,epoch=0,lastActivity=Date.now(),busy=false;
const base=()=>'/api/'+me.id;
const blank=()=>({items:[],trips:[],books:[]});
const dateKnown=p=>p.source!=='file'&&p.source!=='unknown';
const stamp=p=>dateKnown(p)?new Date(p.taken).toLocaleString('en-GB',{dateStyle:'long',timeStyle:'short'}):'Date unknown';
const lockIcon='<svg class="inline" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>';
const status=p=>p.private?lockIcon+' Private':'Family';
const months=['January','February','March','April','May','June','July','August','September','October','November','December'];
function notify(text){
  const n=$('#notices');n.textContent=text; clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>n.textContent='',5500);
}
function report(err){if(!(err instanceof Stale))notify(err.message||'Try again.');}
class Stale extends Error {}
async function api(url,body,blob=false,leaving=false){
  const start=epoch, headers={'X-Folio':'1'},opts={headers,credentials:'same-origin',cache:'no-store'};
  if(token)headers['X-Album-Session']=token;
  if(body!==undefined){
    opts.method='POST';
    if(body instanceof FormData)opts.body=body;
    else{headers['Content-Type']='application/json';opts.body=JSON.stringify(body);}
  }
  const r=await fetch(url,opts);
  if(!leaving&&start!==epoch)throw new Stale();
  if(!r.ok){
    if(r.status===401){
      if(remembered)resume().catch(report);
      else lockNow();
      throw new Stale();
    }
    const err=await r.json().catch(()=>({}));
    throw new Error(err.error||'Folio could not complete that request.');
  }
  const result=await (blob?r.blob():r.json());
  if(!leaving&&start!==epoch)throw new Stale();
  return result;
}
const thumb=id=>'<img data-pic="'+id+'" alt="" decoding="async">';
const urls=new Map(),pending=new Map();
let jobs=0;
const waiting=[];
const observer=new IntersectionObserver(entries=>{
  for(const entry of entries){
    if(entry.isIntersecting){
      observer.unobserve(entry.target);
      waiting.push(entry.target);
    }
  }
  pump();
},{rootMargin:'500px'});
function pump(){
  while(jobs<5 && waiting.length){
    const image=waiting.shift();
    if(!image.isConnected)continue;
    const id=image.dataset.pic, kind=image.dataset.kind||'thumb',key=id+kind;
    if(urls.has(key)){image.src=urls.get(key);continue;}
    jobs++;
    if(!pending.has(key)){
      const start=epoch;
      const task=api(image.dataset.resource||base()+'/media/'+id+'/'+kind,undefined,true).then(blob=>{
        if(start!==epoch)throw new Stale();
        const url=URL.createObjectURL(blob);
        urls.set(key,url);
        return url;
      }).finally(()=>{if(start===epoch)pending.delete(key);});
      pending.set(key,task);
    }
    pending.get(key).then(url=>{if(image.isConnected)image.src=url;}).catch(err=>{
      if(image.isConnected && !(err instanceof Stale))image.alt='Unavailable';
    }).finally(()=>{jobs--;pump();});
  }
}
function observe(){for(const image of $$('[data-pic]:not([src])'))observer.observe(image);}
function free(full=false){
  observer.disconnect();waiting.length=0;
  for(const [key,url] of urls)if(full||!key.endsWith('thumb')){
    URL.revokeObjectURL(url);urls.delete(key);
  }
  if(full){epoch++;pending.clear();}
}
function closeModal(){
  clearInterval(timer);timer=null;
  modal.querySelectorAll('video').forEach(v=>v.pause());
  modal.close();modal.innerHTML='';modal.className='';slides=[];
}
function dialog(title,content,cls=''){
  closeModal();
  modal.className=cls;
  modal.innerHTML='<div class="row spread"><h2>'+esc(title)+'</h2>'+button('close','×','round','aria-label="Close"')+'</div>'+content;
  modal.showModal();observe();
}
function reset(){
  focusPerson='';randomOrder=null;memories.clear();closeModal();free(true);catalog=blank();items.clear();visible=[];book=null;editing=false;
  selected.clear();selecting=false;folder=year=kind=query='';page='photos';
  tray.innerHTML='';main.innerHTML='';upload.value='';$('#notices').textContent='';
}
async function people(){
  const data=await api('/api/profiles');
  profiles=data.people;owner=data.owner;canCreate=data.canCreate;
  me=profiles.find(p=>p.id===me?.id)||profiles[0];
}
function header(){
  const tabs=[['photos','Timeline'],['folders','Folders'],['books','Books']];
  if(token)tabs.push(['people','People'],['trash','Recently deleted']);
  topbar.innerHTML='<div class="bar"><a href="#/timeline" data-act="page:photos" class="brand"><img src="/icon.svg" width="35" height="35" alt="">Folio</a>'+
    '<nav>'+tabs.map(([a,t])=>button('page:'+a,t,page===a?'current':'')).join('')+'</nav>'+
    '<div class="row actions">'+button('profiles','<span class="avatar">'+esc(me.name[0].toUpperCase())+'</span><span class="username">'+esc(me.name)+'</span>⌄','plain')+
    (token?button('settings','Settings','plain')+button('lock',lockIcon+' Lock') :
      (me.editable?button('unlock',me.setup?'Set password':me.locked?lockIcon+' Unlock':'Manage','primary'):''))+'</div></div>';
}
async function load(paint=true){
  const prior=epoch;
  const data=await api(base()+'/library?mode='+(page==='trash'?'trash':mode));
  if(epoch!==prior)return;
  catalog=data;items=new Map(catalog.items.map(x=>[x.id,x]));
  for(const id of selected)if(!items.has(id))selected.delete(id);
  if(paint)render();
}
// If a device goes offline during Lock, retry revocation before resuming.
async function lockNow(switchTo){
  try{if(token)localStorage.setItem('folioForget','1');}catch{}
  const logout=token?api('/api/device',{action:'forget'},false,true):null;
  remembered=false;expires=0;
  token='';reset();topbar.innerHTML='';mode='family';
  if(switchTo)me=switchTo;
  try{
    await logout;
    try{if(logout)localStorage.removeItem('folioForget');}catch{}
    await people();await load();route(true);
  }catch(e){main.textContent='Locked locally. Reconnect and lock again to remove remembered access.';}
}
function langMenu(){
  return '<select aria-label="Book language" id="lang">'+option('en','English',lang==='en')+option('da','Dansk',lang==='da')+'</select>';
}
function filters(){
  return token && page!=='trash'?'<div class="modes">'+[['all','All'],['family','Family friendly'],['private',lockIcon+' Private only']].map(([m,t])=>button('mode:'+m,t,m===mode?'active':'')).join('')+'</div>':'';
}
function render(){
  header();observer.disconnect();waiting.length=0;tray.innerHTML='';
  if(page==='books')renderBooks();
  else if(page==='folders')renderFolders();
  else if(page==='people')renderPeople();
  else renderTimeline();
  observe();
}


function welcome(){
  return '<section class="welcome"><div><p class="eyebrow">Folio &nbsp; / &nbsp; Family library</p><h1>'+esc(me.name)+'’s photographs</h1><p>'+
    (me.setup?'Choose a password to open your imported photos and videos. Everything starts private. You decide what appears in the family view.':
    'No family photos here yet.'+(me.locked?' Unlock the profile to see private photos, albums and books.':''))+'</p>'+
    (me.editable?button('unlock',me.setup?'Set my password':me.locked?'Unlock profile':'Manage profile','primary large'):'')+
    button('profiles','Switch profile','plain large')+'</div><div class="landscape" aria-hidden="true"><div class="sun"></div></div></section>';
}
function heading(title,sub,actions=''){
  return '<div class="heading"><div><p class="eyebrow">'+esc(sub)+'</p><h1>'+esc(title)+'</h1></div><div class="row">'+actions+'</div></div>';
}
function empty(text){return '<p class="empty">'+esc(text)+'</p>';}
const folderNames=()=>[...new Set([...catalog.items.map(x=>x.folder),...(catalog.folders||[]).map(x=>x.name)])].sort();
function renderFolders(){
  const controls=token?button('newfolder','＋ New folder')+button('organize','Auto organize','primary'):'';
  main.innerHTML=heading('Folders',me.name,controls)+
    '<div class="row spread folderbar">'+filters()+(token&&catalog.undo?button('undoSort','Undo last sort · '+catalog.undo):'')+'</div>'+
    '<div class="cards">'+folderNames().map((name,i)=>{
    const list=catalog.items.filter(p=>p.folder===name);
    return button('folder:'+i,(list.length?thumb(list.at(-1).id):'<span class="placehold">＋</span>')+
      '<strong>'+esc(name||'Unfiled')+'</strong><small>'+count(list.length)+'</small>','card');
  }).join('')+'</div>'+(!folderNames().length?empty('No folders in this view.'):'');
}
function newFolder(){
  dialog('New folder','<form data-form="newfolder"><label>Folder name<input required maxlength="120" name="name" placeholder="Summer holiday"></label>'+
    '<button class="primary">Create folder</button></form>');
}
async function createFolder(form){
  const name=form.elements.name.value.trim();
  await api(base()+'/folder',{name});closeModal();folder=name;page='photos';
  await load();route();notify('Folder created.');
}
function addToFolder(){
  const options=catalog.items.filter(p=>p.folder!==folder).reverse();
  if(!options.length)return dialog('Move here',empty('No other items in this view.'));
  dialog('Move into '+folder,'<form data-form="fillFolder"><div class="picker-scroll"><div class="picker">'+
    options.map(p=>'<label title="'+esc(stamp(p))+'">'+thumb(p.id)+'<input type="checkbox" name="photos" value="'+p.id+
    '" aria-label="'+esc(p.caption||stamp(p))+'">'+(p.video?'<small class="expiry">Video</small>':'')+'</label>').join('')+
    '</div></div><div class="row picker-actions"><output aria-live="polite">0 selected</output><button class="primary" disabled>Move here</button></div></form>','wide');
}
let sortPlan=null,sortRequest=0;
function autoOrganize(){
  dialog('Auto organize','<form data-form="organizer"><label>Group by<select name="method">'+
    option('smart','Year and country · separate busy months',true)+option('date','Year and month')+
    option('place','Country')+option('topic','Visual topic')+'</select></label>'+
    '<label class="row"><input type="checkbox" name="replace"> Include items already in folders</label>'+
    '<small>Undated items use visual topics in the suggested sort. Sorting includes this entire profile, including private items. Visibility stays the same. Family items show their folder names.</small>'+
    '<div id="proposal"></div><button class="primary" disabled>Apply folders</button></form>','wide');
  return previewFolders();
}
async function previewFolders(){
  const form=$('form[data-form=organizer]'),output=$('#proposal'),n=++sortRequest;
  sortPlan=null;form.querySelector('button').disabled=true;
  const opts={method:form.elements.method.value,replace:form.elements.replace.checked};
  const result=await api(base()+'/organize',{action:'preview',...opts});
  if(n!==sortRequest||!output.isConnected)return;
  sortPlan={...opts,groups:result.groups};
  output.innerHTML='<strong>'+count(result.count)+' → '+count(result.groups.length,'folder')+'</strong>'+
    (result.count?'<div class="proposal">'+result.groups.map(group=>'<div class="row spread"><span>'+esc(group.name)+'</span><b>'+group.count+'</b></div>').join('')+'</div>':
    '<p>Nothing to move. Try including items already filed.</p>');
  form.querySelector('button').disabled=!result.count;
}
async function applyFolders(undo=false){
  if(!undo&&!sortPlan)return;
  const result=await api(base()+'/organize',undo?{action:'undo'}:{action:'apply',...sortPlan});
  closeModal();await load();notify(count(result.count)+(undo?' restored to their previous folders.':' organized. You can undo this sort.'));
}

let focusPerson='',randomOrder=null;
const personData=id=>catalog.people?.find(p=>p.id===id);
const portrait=f=>'<img data-pic="'+f.id+'" data-kind="face" data-resource="'+base()+'/faces/'+f.id+'" alt="">';
function renderPeople(){
  const controls=filters();
  const headingText=heading('People',me.name+' / Only in your unlocked profile',controls);
  if(!catalog.enabled){
    main.innerHTML=headingText+'<p>Enable local search to group similar faces and look for subjects in your photos. Labels and matches stay inside this profile.</p>'+
      button('enableIndex','Enable local indexing','primary');
    return;
  }
  const who=personData(focusPerson);
  if(who){
    const members=new Set(who.faces.map(f=>f.photo));
    visible=catalog.items.filter(p=>members.has(p.id)).reverse();
    main.innerHTML=button('allPeople','‹ People')+heading(who.name||'Unknown',count(visible.length),
      button('name:'+who.id,'Name or rename','primary')+button('combine:'+who.id,'Merge with…'))+
      '<p>Select a picture to open it. Use “People in photo” to correct an individual match.</p>'+
      '<div class="tiles">'+visible.map(tile).join('')+'</div>';
    return;
  }
  const named=catalog.people.filter(g=>g.name).sort((a,b)=>a.name.localeCompare(b.name));
  const unknown=catalog.people.filter(g=>!g.name);
  unknown.sort((a,b)=>randomOrder?(randomOrder.get(a.id)??1)-(randomOrder.get(b.id)??1):b.faces.length-a.faces.length);
  const card=g=>'<div class="facecard">'+button('person:'+g.id,portrait(g.faces[0])+'<strong>'+esc(g.name||'Unknown')+'</strong><small>'+
    count(g.faces.length,'match').replace('matchs','matches')+'</small>','facebutton')+
    button('name:'+g.id,g.name?'Rename':'Add name','plain')+'</div>';
  const indexed=Object.keys(catalog.categories).length;
  main.innerHTML=headingText+'<div class="row spread"><p>Review suggested groups before naming them. Names are private to this profile.</p>'+
    '<small>'+indexed+' / '+catalog.items.length+' indexed · '+button('reloadIndex','Refresh','plain')+'</small></div>'+
    (named.length?'<h2>Named</h2><div class="faces">'+named.map(card).join('')+'</div>':'')+
    '<div class="row spread"><h2>Unknown</h2>'+button('shuffle','Shuffle unknown faces')+'</div>'+
    (unknown.length?'<div class="faces">'+unknown.map(card).join('')+'</div>':empty('No unnamed groups in this view.'));
}
function facesFor(id){
  return catalog.people.flatMap(g=>g.faces.filter(f=>f.photo===id).map(f=>({g,f})));
}
function photoPeople(id){
  const found=facesFor(id);
  dialog('People in photo',found.length?found.map(({f,g})=>'<div class="row matchrow">'+portrait(f)+'<div><strong>'+esc(g.name||'Unknown')+'</strong>'+
    '<div class="row">'+button('name:'+g.id,'Name group')+button('separate:'+g.id+'-'+f.id,'Separate')+
    button('ignore:'+g.id+'-'+f.id,'Ignore','plain')+'</div></div></div>').join('')+
    '<p>Name a group to find similar photos. Separate a wrong match first, or ignore a false detection.</p>':
    empty('No faces detected in this item. You can add a name to its caption under Edit details.'));
}
function namePerson(key,action){
  const [id,face]=key.split('-'),g=personData(id);
  const merge=action==='merge',split=action==='separate';
  const faceRow=split?g.faces.find(f=>f.id===face):g.faces[0];
  const options=catalog.people.filter(other=>other.id!==id&&other.name);
  if(merge&&!options.length){notify('Give the other group a name first.');return;}
  dialog(merge?'Merge groups':split?'Separate this face':'Name this group',
    '<form data-form="identify" data-id="'+id+'" data-action="'+action+'">'+
    '<div class="samples">'+(split?[faceRow]:g.faces.slice(0,8)).map(portrait).join('')+'</div>'+
    (merge?'<label>Move all matches to<select name="dest">'+options.map(o=>option(o.id,o.name+' · '+o.faces.length)).join('')+'</select></label>':
     '<label>Name<input name="name" maxlength="80" autocomplete="off" placeholder="First and last name" value="'+esc(split?'':g.name)+'"></label>'+
     '<small>'+(split?'This face will become its own group.':'Applies to the entire group, including hidden matches. Leave blank for Unknown.')+'</small>')+
    (split?'<input type="hidden" name="face" value="'+face+'">':'')+
    '<button class="primary">'+(merge?'Merge all matches':split?'Separate face':'Save name')+'</button></form>');
}
async function personEdit(body){
  await api(base()+'/person',body);
  closeModal();
  if(body.action==='merge')focusPerson=body.dest;
  await load();route(true);notify('People updated.');
}
function indexOptions(){
  if(!catalog.enabled)return enableIndex(true);
  dialog('Turn off local search?','<p>This removes visual search data, suggested faces and all person names for this profile. Original photos, folders, captions and books stay intact.</p>'+
    button('clearIndex','Remove index and names','danger')+button('close','Cancel','plain'));
}
async function enableIndex(enabled){
  await api(base()+'/index',{enabled});closeModal();focusPerson='';await load();
  notify(enabled?'The LPS will index this library in the next few minutes.':'Search data removed.');
}
function simple(value){
  return (value||'').normalize('NFD').replace(/\p{M}/gu,'').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
}
function prefixMatch(name,term){
  const words=simple(name).split(' '),parts=simple(term).split(' ');
  return !!name&&parts[0]&&parts.every(part=>words.some(w=>w.startsWith(part)));
}

let lookupSeq=0,lookupTimer;
function searchSuggestions(term,eligible,seq){
  const area=$('#suggestions');
  if(!area)return;
  area.innerHTML='<small>Comparing photos locally…</small>';
  lookupTimer=setTimeout(async()=>{
    try{
      const data=await api(base()+'/search',{query:term,mode});
      if(seq!==lookupSeq||!area.isConnected)return;
      const shown=new Set(visible.map(p=>p.id));
      const more=data.ids.filter(id=>eligible.has(id)&&!shown.has(id)).map(id=>items.get(id));
      const offset=visible.length;
      visible.push(...more);
      if(!offset&&more.length)$('#grid').innerHTML='';
      area.innerHTML=(more.length?'<div class="group"><h2>Visually similar</h2><small>Suggested matches · '+more.length+
        '</small></div><div class="tiles">'+more.map((p,i)=>tile(p,offset+i)).join('')+'</div>':'')+
        '<div class="row"><p>Looking for a person?</p>'+button('page:people','Name faces in People','plain')+'</div>';
      observe();
    }catch(err){
      if(area.isConnected&&seq===lookupSeq)area.textContent='Visual search unavailable. Exact matches are still shown.';
    }
  },340);
}

function renderTimeline(){
  const trash=page==='trash', entries=catalog.items;
  if(!trash&&!token&&entries.length===0){main.innerHTML=welcome();return;}
  if(trash&&!entries.length&&catalog.removed?.length){
    main.innerHTML=heading('Recently deleted','Restorable for 30 days')+
      '<p>Restoring a book brings back its layout and text. Library photos are unaffected.</p>'+deletedBooks();
    visible=[];return;
  }
  const years=[...new Set(entries.filter(dateKnown).map(p=>p.taken.slice(0,4)))].sort().reverse();
  if(year&&year!=='?'&&!years.includes(year))year='';
  if(folder&&!folderNames().includes(folder==='•'?'':folder))folder='';
  const sub=trash?'Restorable for 30 days':me.name+'  /  '+count(entries.length)+'  /  '+(token?'My library':'Family friendly');
  const controls=(token&&!trash?button('upload','＋ Add photos','primary'):'')+
    (token&&entries.length?button('select',selecting?'Done':'Select'):'');
  const current=entries.filter(p=>(p.folder||'•')===folder);
  const more=token&&folder&&!trash?(folder!=='•'?button('fillFolder','Move items here'):'')+
    (current.length?button('zipFolder','Download folder'):''):'';
  main.innerHTML=heading(trash?'Recently deleted':folder?(folder==='•'?'Unfiled':folder):'Timeline',sub,controls+more)+
    (trash?'<p>Only you can see these items. After 30 days they are automatically removed from this library. Separate backups are unchanged.</p>':'')+
    (trash?deletedBooks():'')+'<div class="tools">'+filters()+'<input type="search" id="search" maxlength="120" placeholder="Person, place or subject" aria-label="Search" value="'+esc(query)+'">'+
    '<select id="sort" aria-label="Sort order">'+option('new','Newest first',order==='new')+option('old','Oldest first',order==='old')+(token?option('added','Recently added',order==='added'):'')+'</select>'+
    '<select id="years" aria-label="Year">'+option('','All years',!year)+years.map(y=>option(y,y,year===y)).join('')+option('?','Undated',year==='?')+'</select>'+
    '<select id="kind" aria-label="Media type">'+['','Photos','Videos','Favorites'].map(k=>option(k,k||'All media',kind===k)).join('')+'</select>'+
    '<select id="folder" aria-label="Folder">'+option('','All folders',!folder)+folderNames().map(f=>option(f||'\u2022',f||'Unfiled',folder===(f||'\u2022'))).join('')+'</select></div><div id="grid"></div><div id="suggestions"></div>';
  grid();
}
function tile(p,i){
  const tags=(p.video?'<span>▶ '+Math.floor(p.duration/60)+':'+String(Math.floor(p.duration%60)).padStart(2,'0')+'</span>':'')+
    (p.favorite?'<span>★</span>':'')+(p.private?'<span>'+lockIcon+'</span>':'');
  return button('view:'+i,thumb(p.id)+'<span class="tags">'+tags+'</span>'+
    (p.deleted?'<span class="expiry">'+Math.max(1,Math.ceil((p.deleted*1000+30*86400000-Date.now())/86400000))+'d left</span>':'')+
    (selecting?'<span class="check">'+(selected.has(p.id)?'✓':'')+'</span>':''),
    'tile'+(selected.has(p.id)?' chosen':''),'aria-label="'+esc((p.caption||stamp(p))+(p.video?', video':', photo'))+'" data-id="'+p.id+'"');
}
function grid(){
  const trash=page==='trash', term=query.trim().toLowerCase();
  clearTimeout(lookupTimer);const seq=++lookupSeq;
  if($('#suggestions'))$('#suggestions').innerHTML='';
  const named=new Set(term?(catalog.people||[]).filter(g=>prefixMatch(g.name,term)).flatMap(g=>g.faces.map(f=>f.photo)):[]);
  const eligible=new Set();
  visible=catalog.items.filter(p=>{
    if(folder&&(p.folder||'\u2022')!==folder)return false;
    if(year&&year!==(dateKnown(p)?p.taken.slice(0,4):'?'))return false;
    if(kind==='Favorites'&&!p.favorite||kind==='Videos'&&!p.video||kind==='Photos'&&p.video)return false;
    eligible.add(p.id);
    if(named.size)return named.has(p.id);
    return !term||[p.en,p.da,p.caption,p.folder,p.original,p.name,p.taken,catalog.categories?.[p.id]].join(' ').toLowerCase().includes(term);
  });
  const dir=order==='old'?1:-1;
  visible.sort((a,b)=>trash?b.deleted-a.deleted:order==='added'?b.imported-a.imported:
    Number(dateKnown(b))-Number(dateKnown(a))||dir*(a.taken.localeCompare(b.taken)||a.id.localeCompare(b.id)));
  const groups=new Map();
  visible.forEach((p,i)=>{
    const group=trash?'Removed from library':order==='added'?'By import date':dateKnown(p)?
      months[Number(p.taken.slice(5,7))-1]+' '+p.taken.slice(0,4):'Undated';
    if(!groups.has(group))groups.set(group,[]);
    groups.get(group).push(tile(p,i));
  });
  $('#grid').innerHTML=[...groups].map(([label,tiles])=>'<div class="group">'+
    '<h2>'+esc(label)+'</h2><small>'+tiles.length+'</small></div><div class="tiles">'+tiles.join('')+'</div>').join('')||
    empty(!catalog.items.length&&trash?'Nothing in Recently deleted.':catalog.items.length?'No matches. Try clearing filters.':'No items in this view.');
  selectionTray();observe();
  if(token&&!trash&&catalog.enabled&&!named.size&&term.length>=3)searchSuggestions(term,eligible,seq);
}
function selectionTray(){
  if(!selecting){tray.innerHTML='';return;}
  const n=selected.size;
  tray.innerHTML='<div class="selection row"><b>'+n+' selected</b>'+button('selectall','Select visible')+button('clear','Clear','plain')+
    (n?(page==='trash'?button('restore','Restore','primary'):
      button('move','Move to folder')+button('make','Make book')+
      (me.locked?button('share','Family friendly')+button('private','Make private'):'')+
      button('zip','Download')+button('delete','Delete','danger')):'')+'</div>';
}
function show(list,index,play=false,restoring=false){
  if(!list.length)return;
  const swapping=slides.length>0;
  if(!swapping&&!restoring)snapshot();
  closeModal();slides=list;slideIndex=(index+slides.length)%slides.length;
  const p=slides[slideIndex],id=p.id,trash=page==='trash';
  const actions=token?(trash?button('recover:'+id,'Restore','primary'):
    (catalog.enabled?button('photoPeople:'+id,'People in photo'):'')+button('fave:'+id,p.favorite?'★ Favorite':'☆ Favorite')+button('details:'+id,'Edit details')+
    (me.locked?button('privacy:'+id,p.private?'Make family friendly':'Make private'):'')+
    button('savefile:'+id,'Save original')+button('remove:'+id,'Delete','danger')):'';
  modal.className='viewer';
  modal.innerHTML='<div class="viewerbar row spread"><small>'+(slideIndex+1)+' / '+slides.length+'</small><div class="row">'+
    button('play',play?'Pause':'Slideshow')+button('close','×','round','aria-label="Close"')+'</div></div>'+
    '<div id="stage">'+button('prev','‹','round','aria-label="Previous"')+
    (p.video?'<video playsinline controls data-pic="'+id+'" data-kind="view"></video>':
      '<img alt="'+esc(p.caption||'Photo')+'" data-pic="'+id+'" data-kind="view">')+button('next','›','round','aria-label="Next"')+'</div>'+
    '<div class="viewerfoot"><strong>'+esc(p.caption)+'</strong><p>'+esc([stamp(p),p.en,p.folder].filter(Boolean).join('  ·  '))+' &nbsp; '+status(p)+'</p><div class="row">'+actions+'</div></div>';
  modal.showModal();observe();
  for(const [key,url] of urls)if(key.endsWith('view')&&key!==id+'view'){
    URL.revokeObjectURL(url);urls.delete(key);
  }
  if(!restoring)route(swapping);
  if(play)timer=setInterval(()=>show(slides,slideIndex+1,true),4500);
}
function details(p){
  dialog('Photo details','<form data-form="details" data-id="'+p.id+'"><p class="filename">'+esc(p.original)+'<br>'+esc(p.name)+'</p>'+
    '<label>Caption<input name="caption" maxlength="400" value="'+esc(p.caption)+'"></label>'+
    '<label>Folder<input name="folder" maxlength="120" value="'+esc(p.folder)+'" list="folders"></label>'+folderList()+
    '<label>Date taken<input type="datetime-local" step="1" name="date" value="'+(dateKnown(p)?esc(p.taken):'')+'"></label>'+
    '<p>'+esc(p.source==='file'?'Only a file date was available ('+p.taken.slice(0,10)+'). Set the date here to include it in trip suggestions.':'Date source · '+p.source)+'</p>'+
    '<button class="primary">Save changes</button></form>');
}
function folderList(){return '<datalist id="folders">'+folderNames().map(n=>option(n,n,false)).join('')+'</datalist>';}
async function change(action,value,ids=[...selected]){
  await api(base()+'/edit',{action,value,ids});
  closeModal();selected.clear();selecting=false;
  await load();route(true);notify(action==='delete'?'Moved to Recently deleted for 30 days.':action==='restore'?'Restored to the library.':'Changes saved.');
}
function confirmChange(action,ids){
  pendingIds=ids;
  const del=action==='delete';
  dialog(del?'Move to Recently deleted?':'Make family friendly?',
    '<p>'+count(ids.length)+' '+(del?'will be hidden from the timeline and books for 30 days before removal. You can restore them during this time.':
    'will be visible to approved family accounts, including captions, folder names and any shared book they appear in.')+'</p>'+
    button(del?'confirmDelete':'confirmShare',del?'Move to Recently deleted':'Make family friendly',del?'danger':'primary')+button('close','Cancel','plain'));
}
let pendingIds=[];


function renderBooks(){
  if(book){editing?editor():reader();return;}
  main.innerHTML=heading('Photo books',me.name+'  /  '+count(catalog.books.length,'book'),filters()+(token?button('newbook','＋ New book','primary'):''))+
    (catalog.books.length?'<div class="cards">'+catalog.books.map((b,i)=>button('read:'+i,thumb(b.sections[0].ids[0])+
      '<strong>'+esc(b.title)+'</strong><small>'+status(b)+' · '+count(b.sections.length,'section')+'</small>','card book')).join('')+'</div>':
    empty(token?'Choose a trip below or select your own photos from the timeline.':'No family books in this profile.'))+
    (token?'<div class="heading"><div><p class="eyebrow">From dates and places</p><h2>Suggested trips</h2></div>'+langMenu()+'</div><div class="cards">'+
    catalog.trips.map((ids,i)=>{
      const first=items.get(ids[0]),last=items.get(ids.at(-1)),place=ids.map(id=>items.get(id)[lang]).find(Boolean);
      return button('trip:'+i,thumb(first.id)+'<strong>'+esc(place||months[+first.taken.slice(5,7)-1]+' '+first.taken.slice(0,4))+'</strong>'+
        '<small>'+esc(first.taken.slice(0,10)+(first.taken.slice(0,10)!==last.taken.slice(0,10)?' – '+last.taken.slice(0,10):''))+
        ' · '+ids.length+'</small>','card');
    }).join('')+'</div>':'');
}
function pdfMenu(){
  return '<select aria-label="Paper size" id="paper"><option>A4</option><option>A5</option></select>'+button('pdf','Download PDF','primary');
}
let pressNumber=1,pressMode='auto',pressCount=0,pressSequence=0;
const narrow=matchMedia('(max-width: 700px)');
function reader(){
  main.innerHTML='<div class="row spread readerbar">'+button('backbooks','‹ Books')+'<div class="row">'+
    (token?button('editor','Edit book')+button('deletebook:'+book.id,'Delete book','danger'):'')+pdfMenu()+'</div></div>'+
    '<article class="press"><div class="row spread"><h2>'+esc(book.title)+'</h2><div class="row">'+
    '<small>'+status(book)+'</small><select id="spreads" aria-label="Page layout">'+
    option('auto','Auto layout',pressMode==='auto')+option('one','Single page',pressMode==='one')+
    option('two','Two pages',pressMode==='two')+'</select></div></div>'+
    '<div id="leaves" aria-label="Printed pages"><p>Preparing print preview…</p></div>'+
    '<div class="turns">'+button('previousSpread','‹','round','aria-label="Previous pages"')+
    '<output id="pageNo" aria-live="polite"></output><input type="range" min="1" value="1" aria-label="Go to page" id="bookPage">'+
    button('nextSpread','›','round','aria-label="Next pages"')+'</div></article>';
  loadPages().catch(report);
}
async function loadPages(){
  const seq=++pressSequence,panel=$('#leaves'),paper=$('#paper').value;
  const prefix=base()+'/books/'+book.id+'/'+paper+'?mode='+mode+'&page=';
  const pages=await api(prefix+0);
  if(!panel.isConnected||seq!==pressSequence)return;
  pressCount=pages.pages;
  const two=pressMode==='two'||(pressMode==='auto'&&!narrow.matches);
  const groups=[[1]];
  for(let i=2;i<=pressCount;i+=two?2:1)groups.push(two&&i<pressCount?[i,i+1]:[i]);
  panel.className=two?'paired':'single';
  panel.innerHTML=groups.map(pair=>{
    const leaves=pair.map(n=>button('zoompage:'+n,
      '<img alt="Printed page '+n+'" data-pic="'+book.id+'-'+book.version+'-'+mode+'-'+paper+'-'+n+'" data-kind="page" data-resource="'+prefix+n+'">',
      'leaf','aria-label="Enlarge page '+n+'"')).join('');
    return '<div class="spreadpage" data-from="'+pair[0]+'" data-to="'+pair.at(-1)+'"><div class="binding '+(pair.length===2?'open':'cover')+'">'+leaves+'</div></div>';
  }).join('');
  $('#bookPage').max=pressCount;
  panel.addEventListener('scroll',()=>requestAnimationFrame(updateSpread),{passive:true});
  const target=groups.findIndex(pair=>pair.includes(pressNumber));
  panel.scrollLeft=Math.max(0,target)*panel.clientWidth;
  updateSpread();observe();
}
function updateSpread(){
  const panel=$('#leaves');
  if(!panel?.firstElementChild?.dataset.from)return;
  const index=Math.max(0,Math.min(panel.childElementCount-1,Math.round(panel.scrollLeft/panel.clientWidth)));
  const {from,to}=panel.children[index].dataset;
  pressNumber=+from;
  $('#pageNo').textContent=(from===to?from:from+'–'+to)+' / '+pressCount;
  $('#bookPage').value=from;
  $('[data-act=previousSpread]').disabled=index===0;
  $('[data-act=nextSpread]').disabled=index===panel.childElementCount-1;
}
function turn(by,n){
  const panel=$('#leaves');
  if(!panel)return;
  const target=n?[...panel.children].findIndex(x=>+x.dataset.from<=n&&n<=+x.dataset.to):
    Math.round(panel.scrollLeft/panel.clientWidth)+by;
  panel.scrollTo({left:target*panel.clientWidth,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
}
function enlarge(n){
  const src=$('[data-act="zoompage:'+n+'"] img')?.src;
  if(src)dialog('Page '+n+' of '+pressCount,'<img class="enlarged" src="'+esc(src)+'" alt="Page '+n+'">','wide');
}
let resizing;
window.addEventListener('resize',()=>{
  clearTimeout(resizing);
  resizing=setTimeout(()=>{if($('#leaves'))loadPages().catch(report);},160);
});
function requestDeleteBook(id){
  const doc=catalog.books.find(b=>b.id===id);
  dialog('Delete book?','<p>“'+esc(doc.title)+'” will stay in Recently deleted for 30 days. All original photos stay in your library.</p>'+
    button('removeBook:'+id,'Delete book','danger')+button('close','Cancel','plain'));
}
async function bookAction(id,restore){
  const doc=(restore?catalog.removed:catalog.books).find(b=>b.id===id);
  await api(base()+'/books/'+id+'/change',{action:restore?'restore':'remove',version:doc.version});
  closeModal();book=null;editing=false;await load();route(true);
  notify(restore?'Book restored.':'Book moved to Recently deleted.');
}
function deletedBooks(){
  return (catalog.removed||[]).map(b=>'<div class="deleted-book row spread"><strong>'+esc(b.title)+'</strong><small>Book · '+
    Math.max(1,Math.ceil((b.deleted*1000+30*86400000-Date.now())/86400000))+' days left</small>'+button('restoreBook:'+b.id,'Restore book')+'</div>').join('');
}


function setBook(value,edit,replace=false){
  if(value?.id!==book?.id)pressNumber=1;
  $('#notices').textContent='';
  closeModal();book=value;editing=edit;page='books';selected.clear();selecting=false;
  window.scrollTo(0,0);render();route(replace);
}
async function draft(ids){
  const pictures=ids.filter(i=>!items.get(i).video);
  if(!pictures.length)throw new Error('Choose at least one still photo.');
  if(pictures.length>500)throw new Error('Choose up to 500 photos per book.');
  const doc=await api(base()+'/draft',{ids:pictures,lang});
  setBook(doc,true,!!history.state?.layer||editing);
  if(pictures.length<ids.length)notify('Videos stay in the timeline.');
}
function editor(){
  main.innerHTML='<div class="row spread editnav">'+button('discard','‹ Cancel')+'<div class="row">'+
    (!book.id?langMenu():'')+button('savebook','Save book','primary')+'</div></div>'+
    '<div class="editbook"><p class="eyebrow">Cover · '+(book.lang==='da'?'Dansk':'English')+'</p>'+
    '<label>Title<input id="btitle" maxlength="120" value="'+esc(book.title)+'"></label>'+
    '<label>Introduction<textarea id="btext" maxlength="4000">'+esc(book.text)+'</textarea></label>'+
    (me.locked?'<label class="row"><input type="checkbox" id="bprivate"'+flag(book.private)+'> Keep this book private</label>':'')+
    '<p class="hint">A family book shares its title, text and captions. Private photos stay hidden. Empty chapters are skipped in the family view.</p>'+
    book.sections.map((s,i)=>'<section class="chapter"><div class="row spread"><b>Section '+(i+1)+'</b><div class="row">'+
      button('secup:'+i,'↑','','aria-label="Move section up"')+button('secdown:'+i,'↓','','aria-label="Move section down"')+
      button('drop:'+i,'Remove section','danger')+'</div></div><label>Heading<input data-chapter="'+i+'" maxlength="120" value="'+esc(s.title)+'"></label>'+
      '<label>Note<textarea data-note="'+i+'" maxlength="4000">'+esc(s.text)+'</textarea></label>'+
      '<div class="editgrid">'+s.ids.map((id,j)=>'<div>'+thumb(id)+'<div class="row">'+
        button('earlier:'+i+'-'+j,'‹','','aria-label="Earlier"')+button('later:'+i+'-'+j,'›','','aria-label="Later"')+
        button('omit:'+i+'-'+j,'×','','aria-label="Remove photo"')+'</div></div>').join('')+'</div>'+
      button('insert:'+i,'＋ Add photos')+'</section>').join('')+
    button('addsec','＋ Add section')+'</div>';
}
function syncBook(){
  book.title=$('#btitle').value;book.text=$('#btext').value;book.private=!!$('#bprivate')?.checked;
  for(const node of $$('[data-chapter]'))book.sections[node.dataset.chapter].title=node.value;
  for(const node of $$('[data-note]'))book.sections[node.dataset.note].text=node.value;
}
function rearrange(a,param){
  syncBook();
  const [i,j]=param.split('-').map(Number),sec=book.sections[i];
  const swap=(arr,k,step)=>{if(arr[k+step]!==undefined)[arr[k],arr[k+step]]=[arr[k+step],arr[k]];};
  if(a==='secup'||a==='secdown')swap(book.sections,i,a==='secup'?-1:1);
  if(a==='earlier'||a==='later')swap(sec.ids,j,a==='earlier'?-1:1);
  if(a==='omit')sec.ids.splice(j,1);
  if(a==='drop')book.sections.splice(i,1);
  if(a==='addsec')book.sections.push({title:'',text:'',ids:[]});
  editor();observe();
  if(a==='addsec')$('.chapter:last-of-type')?.scrollIntoView();
}
async function saveBook(){
  syncBook();
  if(!book.title.trim()||!book.sections.length||book.sections.some(s=>!s.title.trim()||!s.ids.length))
    throw new Error('Give the book and each section a title. Each section needs a photo.');
  if(!book.private && !confirm('Share the book text and family-friendly photos with approved family accounts?'))return;
  const result=await api(base()+'/books',book);
  mode='all';editing=false;book=null;
  await load();setBook(catalog.books.find(b=>b.id===result.id),false,true);
  notify('Book saved.');
}
function choose(section){
  if(editing)syncBook();
  const listed=new Set(section>=0?book.sections[section].ids:[]);
  const choices=catalog.items.filter(p=>!p.video&&!listed.has(p.id)).reverse();
  if(!choices.length)return dialog('Choose photos',empty('No other photos in this view.'));
  dialog('Choose photos','<form data-form="picker" data-sec="'+section+'"><div class="picker-scroll"><div class="picker">'+
    choices.map(p=>'<label title="'+esc(stamp(p))+'">'+thumb(p.id)+
    '<input type="checkbox" name="photos" aria-label="'+esc(p.caption||stamp(p))+'" value="'+p.id+'"></label>').join('')+
    '</div></div><div class="row picker-actions"><output aria-live="polite">0 selected</output>'+
    (section<0?langMenu():'')+'<button class="primary" disabled>'+(section<0?'Create draft':'Add selected')+'</button></div></form>','wide');
}
function updatePicker(form){
  const n=form.querySelectorAll('input:checked').length;
  form.querySelector('output').textContent=n+' selected';
  form.querySelector('button').disabled=n===0;
}

function auth(create=false){
  const first=create||me.setup;
  dialog(create?'Create a profile':me.setup?'Protect your library':me.locked?'Unlock '+me.name:'Manage '+me.name,
    '<form data-form="'+(create?'create':'unlock')+'">'+
    (create?'<label>Profile name<input name="name" autocomplete="off" maxlength="40" required></label>':'')+
    (first?'<p>'+(create?'A password keeps new photos private. Without one, this profile is family-only and its creator manages it.':
      'Only your Hub owner login can set the initial password. Choose at least 10 characters. Your imported files will stay private.')+'</p>':'')+
    (first||me.locked?passwordField(first?'New password'+(create?' (optional)':''):'Password','password',!create,first):'')+
    (first?passwordField('Repeat password','repeat',!create,true):'')+
    (first||me.locked?'<label class="row"><input type="checkbox" name="remember"> Remember this device for 30 days</label><small>Use only on a trusted device. Lock or switch profiles to forget it.</small>':'')+
    '<button class="primary">'+(create?'Create profile':first?'Set password and open':'Open library')+'</button></form>');
}
function passwordField(label,name,required=true,fresh=false){
  return '<label>'+label+'<input autocomplete="'+(fresh?'new':'current')+'-password" type="password" minlength="10" maxlength="256" name="'+name+'" '+(required?'required':'')+'></label>';
}
function switcher(){
  dialog('Family profiles','<div class="stack">'+profiles.map((p,i)=>button('profile:'+i,'<span class="avatar">'+esc(p.name[0].toUpperCase())+'</span> '+esc(p.name)+(me.id===p.id?' · current':'')+(p.locked?' '+lockIcon:''))).join('')+
    (canCreate?button('create','＋ New profile','primary'):'')+'</div><p>Switching profiles locks the current one. Only family-friendly photos appear before you unlock.</p>');
}
function settings(){
  dialog(me.name,'<div class="stack">'+button('password',me.locked?'Change password':'Set password')+
    (remembered?'<small>Remembered until '+new Date(expires*1000).toLocaleDateString()+'</small>'+button('lock','Lock and forget this device'):'<small>To stay signed in, choose Remember this device when unlocking.</small>')+
    (owner&&me.id==='hjalte'?button('members','Family access'):'')+
    (me.locked&&page!=='trash'?button('indexOptions',catalog.enabled?'Manage local search and faces':'Enable local search and faces'):'')+
    button('backup','Download full backup','primary')+
    '<p>Copy every active original, including private files, plus folders, dates and books in a ZIP. Recently deleted files are excluded. Keep it on a trusted device.</p>'+
    '<a href="https://mobile-dev.tail55f864.ts.net/">Return to VPS Hub ↗</a></div>');
}
async function members(){
  const {logins}=await api('/api/members');
  dialog('Family access','<p>Approve a Tailscale login for the family view. They still need a private connection to the photo service. No invitations are sent.</p>'+
    '<form data-form="members"><label>Family member’s Tailscale email<input name="login" type="email" required></label><button class="primary">Allow family access</button></form>'+
    logins.map(l=>'<div class="row spread"><span>'+esc(l)+'</span>'+button('revoke','Remove','danger','data-login="'+esc(l)+'"')+'</div>').join(''));
}
async function sendFiles(files){
  if(!files.length)return;
  const start=epoch,pid=me.id;
  let imported=0,skipped=0,failed=0;
  dialog('Importing','<p id="progress"></p><progress max="'+files.length+'" value="0"></progress><p>Keep this page open while videos are prepared.</p>');
  for(const [index,f] of files.entries()){
    if(start!==epoch||!token||me.id!==pid)return;
    const fd=new FormData();
    fd.set('file',f);fd.set('modified',f.lastModified);fd.set('folder',folder==='\u2022'?'':folder);
    if($('#progress'))$('#progress').textContent='Processing '+(index+1)+' of '+files.length;
    try{(await api(base()+'/upload',fd)).added?imported++:skipped++;}
    catch(e){if(start!==epoch)return;failed++;}
    if($('progress'))$('progress').value=index+1;
  }
  if(start!==epoch)return;
  closeModal();mode='all';year=kind=query='';await load();
  dialog('Import complete','<p>'+imported+' added · '+skipped+' duplicates skipped · '+failed+' failed</p><p>'+
    (me.locked?'New items are private.':'This is a family-only profile.')+'</p>'+button('close','Done','primary'));
}
async function zip(ids){
  const {href}=await api(base()+'/archive',ids?{ids}:{});
  const link=document.createElement('a');link.href=href;link.download='Folio.zip';link.click();
  closeModal();notify('Downloading originals. Keep this device connected.');
}
function deliver(blob,name){
  const href=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=href;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(href),60000);
}
async function saveOriginal(id){
  const blob=await api(base()+'/media/'+id+'/original',undefined,true);
  const name=items.get(id).name;
  const ext=name.split('.').pop();
  const type=({mov:'video/quicktime',mp4:'video/mp4',png:'image/png',heic:'image/heic',jpg:'image/jpeg',jpeg:'image/jpeg',webp:'image/webp'})[ext];
  if(type&&navigator.canShare){
    const files=[new File([blob],name,{type})];
    if(navigator.canShare({files})){
      dialog('Save original','<p>Choose Save Image or Save Video in the share sheet. Originals may contain location metadata.</p><button class="primary" id="sharefile">Share or save</button> <button id="fallback">Download</button>');
      $('#sharefile').onclick=()=>navigator.share({files}).catch(()=>{});
      $('#fallback').onclick=()=>deliver(blob,name);return;
    }
  }
  deliver(blob,name);
}
async function submit(form){
  const action=form.dataset.form,fd=new FormData(form),values=Object.fromEntries(fd);
  if('repeat' in values&&values.password!==values.repeat)throw new Error('Passwords do not match.');
  if(action==='unlock'||action==='create'){
    values.remember=values.remember==='on';
    const result=await api(action==='create'?'/api/create':base()+'/unlock',values);
    reset();signIn(result);
    await people();await restoreRoute(action==='create'?'#/timeline':location.hash);return;
  }
  if(action==='password'){
    await api(base()+'/password',values);await lockNow();notify('Password set. Sign in again.');return;
  }
  if(action==='members'){await api('/api/members',values);return members();}
  if(action==='details'){
    const id=form.dataset.id,p=items.get(id);
    for(const field of ['caption','folder','date']){
      const old=field==='date'?(dateKnown(p)?p.taken:''):p[field];
      let value=values[field];
      if(field==='date'&&value.length===16)value+=':00';
      if(old!==value)await api(base()+'/edit',{action:field,value,ids:[id]});
    }
    closeModal();await load();route(true);notify('Details saved.');return;
  }
  if(action==='move'){folder='';return change('folder',values.folder);}
  if(action==='identify')return personEdit({person:form.dataset.id,action:form.dataset.action,...values});
  if(action==='newfolder')return createFolder(form);
  if(action==='organizer')return applyFolders();
  if(action==='fillFolder')return change('folder',folder,fd.getAll('photos'));
  if(action==='picker'){
    const ids=fd.getAll('photos'),sec=Number(form.dataset.sec);
    if(!ids.length)throw new Error('Choose at least one photo.');
    if(sec<0)return draft(ids);
    book.sections[sec].ids.push(...ids);closeModal();editor();observe();
  }
}
function message(e){
  if(e instanceof Stale)return;
  if(modal.open){
    modal.querySelector('.error')?.remove();
    const p=document.createElement('p');p.className='error';p.setAttribute('role','alert');p.textContent=e.message;modal.append(p);
  }else report(e);
}
document.addEventListener('submit',async e=>{
  e.preventDefault();const btn=e.submitter;
  if(btn)btn.disabled=true;
  try{await submit(e.target);}catch(err){message(err);}finally{if(btn)btn.disabled=false;}
});


async function click(el){
  const [a,k='']=el.dataset.act.split(':'),id=k;
  snapshot();
  switch(a){
    case 'close':return closeLayer();
    case 'lock':return lockNow();
    case 'profiles':return switcher();
    case 'profile':return lockNow(profiles[Number(k)]);
    case 'unlock':return auth();
    case 'create':return auth(true);
    case 'settings':return settings();
    case 'members':return members();
    case 'revoke':await api('/api/members',{login:el.dataset.login,remove:true});return members();
    case 'password':return dialog('Set password','<form data-form="password">'+
      (me.locked?passwordField('Current password','old'):'')+passwordField('New password','password',true,true)+
      passwordField('Repeat password','repeat',true,true)+'<button class="primary">Save and lock</button></form>');
    case 'page':case 'mode':
      if(editing&&!confirm('Discard unsaved book changes?'))return;
      selected.clear();selecting=false;editing=false;book=null;year=folder=query=kind='';
      focusPerson='';if(a==='page')page=k;else mode=k;
      free(true);window.scrollTo(0,0);await load();route(a==='mode');return;
    case 'person':focusPerson=k;window.scrollTo(0,0);render();route();return;
    case 'allPeople':focusPerson='';render();route();return;
    case 'photoPeople':return photoPeople(k);
    case 'name':return namePerson(k,'rename');
    case 'combine':return namePerson(k,'merge');
    case 'separate':return namePerson(k,'separate');
    case 'ignore':{
      const [person,face]=k.split('-');return personEdit({person,face,action:'ignore'});
    }
    case 'shuffle':randomOrder=new Map(catalog.people.map(g=>[g.id,Math.random()]));render();return;
    case 'reloadIndex':return load();
    case 'indexOptions':return indexOptions();
    case 'enableIndex':return enableIndex(true);
    case 'clearIndex':return enableIndex(false);
    case 'newfolder':return newFolder();
    case 'fillFolder':return addToFolder();
    case 'organize':return autoOrganize();
    case 'undoSort':return applyFolders(true);
    case 'zipFolder':return zip(catalog.items.filter(p=>(p.folder||'•')===folder).map(p=>p.id));
    case 'folder':
      folder=folderNames()[Number(k)]||'\u2022';page='photos';render();window.scrollTo(0,0);route();return;
    case 'select':
      selected.clear();selecting=!selecting;return grid();
    case 'selectall':for(const p of visible)selected.add(p.id);return grid();
    case 'clear':selected.clear();return grid();
    case 'view':
      if(!selecting)return show(visible,Number(k));
      if(selected.has(el.dataset.id))selected.delete(el.dataset.id);else selected.add(el.dataset.id);
      el.classList.toggle('chosen',selected.has(el.dataset.id));
      el.querySelector('.check').textContent=selected.has(el.dataset.id)?'✓':'';
      return selectionTray();
    case 'prev':return show(slides,slideIndex-1);
    case 'next':return show(slides,slideIndex+1);
    case 'play':return show(slides,slideIndex,!timer);
    case 'details':return details(items.get(id));
    case 'savefile':return saveOriginal(id);
    case 'upload':upload.click();return;
    case 'zip':return zip([...selected]);
    case 'backup':return zip();
    case 'fave':return change('favorite',!items.get(id).favorite,[id]);
    case 'privacy':return items.get(id).private?confirmChange('share',[id]):change('private',true,[id]);
    case 'remove':return confirmChange('delete',[id]);
    case 'delete':case 'share':return confirmChange(a,[...selected]);
    case 'confirmDelete':return change('delete',null,pendingIds);
    case 'confirmShare':return change('private',false,pendingIds);
    case 'private':return change('private',true);
    case 'restore':return change('restore');
    case 'recover':return change('restore',null,[id]);
    case 'move':return dialog('Move to folder','<form data-form="move"><label>Folder name<input name="folder" list="folders" maxlength="120" placeholder="Leave empty to unfile"></label>'+
      folderList()+'<button class="primary">Move selected</button></form>');
    case 'nextSpread':return turn(1);
    case 'previousSpread':return turn(-1);
    case 'zoompage':return enlarge(k);
    case 'deletebook':return requestDeleteBook(k);
    case 'removeBook':return bookAction(k,false);
    case 'restoreBook':return bookAction(k,true);
    case 'read':return setBook(catalog.books[Number(k)],false);
    case 'backbooks':return setBook(null,false);
    case 'discard':
      if(confirm('Discard unsaved changes?'))setBook(null,false);return;
    case 'editor':{
      const uid=book.id;mode='all';book=null;await load();
      return setBook(structuredClone(catalog.books.find(b=>b.id===uid)),true);
    }
    case 'newbook':choose(-1);route();return;
    case 'insert':return choose(Number(k));
    case 'make':return draft([...selected]);
    case 'trip':return draft(catalog.trips[Number(k)]);
    case 'bookimg':{
      const [i,j]=k.split('-').map(Number);
      return show(book.sections[i].ids.map(uid=>items.get(uid)),j);
    }
    case 'savebook':return saveBook();
    case 'pdf':{
      const paper=$('#paper').value;
      notify('Preparing '+paper+' pages…');
      const blob=await api(base()+'/books/'+book.id+'/'+paper+'?mode='+mode,undefined,true);
      deliver(blob,'Folio-'+paper+'.pdf');notify('PDF ready.');return;
    }
    default:rearrange(a,k);
  }
}
document.addEventListener('click',async e=>{
  const btn=e.target.closest('[data-act]');if(!btn)return;
  e.preventDefault();btn.disabled=true;
  try{await click(btn);}catch(err){message(err);}finally{btn.disabled=false;if($('#leaves'))updateSpread();}
});
document.addEventListener('input',e=>{
  if(e.target.id==='search'){query=e.target.value;grid();}
});
document.addEventListener('change',async e=>{
  if(e.target.form?.dataset.form==='organizer')return previewFolders().catch(message);
  if(e.target.name==='photos')return updatePicker(e.target.form);
  const v=e.target.value;
  try{
    switch(e.target.id){
      case 'paper':return await loadPages();
      case 'spreads':pressMode=v;return await loadPages();
      case 'bookPage':return turn(0,Number(v));
      case 'years':year=v;break;
      case 'sort':order=v;break;
      case 'kind':kind=v;break;
      case 'folder':folder=v;route(true);break;
      case 'lang':
        if(editing&&!confirm('Regenerate the draft text and sections in this language?')){e.target.value=lang;return;}
        lang=v;try{localStorage.folioLang=lang;}catch{}
        if(editing)return await draft(book.sections.flatMap(s=>s.ids));
        if(!modal.open)render();return;
      case 'upload':{
        const files=[...upload.files];upload.value='';return await sendFiles(files);
      }
      default:return;
    }
    selected.clear();grid();
  }catch(err){message(err);}
});
modal.addEventListener('cancel',e=>{e.preventDefault();closeLayer();});
document.addEventListener('keydown',e=>{
  if($('#leaves')&&!modal.open&&!e.target.matches('select,input,textarea')&&['ArrowLeft','ArrowRight'].includes(e.key)){
    e.preventDefault();turn(e.key==='ArrowRight'?1:-1);return;
  }
  if(!slides.length)return;
  if(e.key==='ArrowRight')show(slides,slideIndex+1);
  if(e.key==='ArrowLeft')show(slides,slideIndex-1);
});
let touch;
modal.addEventListener('touchstart',e=>touch=e.touches.length===1?e.touches[0]:null,{passive:true});
modal.addEventListener('touchend',e=>{
  if(!touch||!slides.length||e.target.tagName==='VIDEO')return;
  const dx=e.changedTouches[0].clientX-touch.clientX,dy=e.changedTouches[0].clientY-touch.clientY;
  if(Math.abs(dx)>60&&Math.abs(dx)>Math.abs(dy)*1.5)show(slides,slideIndex+(dx>0?-1:1));
  touch=null;
},{passive:true});
for(const event of ['pointerdown','keydown','scroll'])document.addEventListener(event,()=>lastActivity=Date.now(),{passive:true});
let hiddenAt=0;
document.addEventListener('visibilitychange',()=>{
  clearTimeout(hideTimer);
  if(document.hidden){
    hiddenAt=Date.now();if(token&&!remembered)hideTimer=setTimeout(()=>lockNow(),5*oneMin);
  }else if(token&&!remembered&&Date.now()-hiddenAt>=5*oneMin)lockNow();
});
window.addEventListener('pagehide',()=>{if(token){reset();token='';topbar.innerHTML='';}});
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
setInterval(()=>{
  if(!token)return;
  if(remembered?Date.now()>expires*1000:Date.now()-lastActivity>30*oneMin)lockNow();
  else api('/api/check').catch(e=>{if(!(e instanceof Stale)&&token&&!remembered)lockNow();});
},oneMin);
function signIn(result){
  token=result.token;me={id:result.id};mode='all';lastActivity=Date.now();
  remembered=result.remembered;expires=result.expires;
}
async function resume(){
  token='';remembered=false;mode='family';reset();topbar.innerHTML='';
  let pendingLock=false;
  try{pendingLock=localStorage.getItem('folioForget')==='1';}catch{}
  const result=await api('/api/device',{action:pendingLock?'forget':'resume'});
  try{if(pendingLock)localStorage.removeItem('folioForget');}catch{}
  if(result.token)signIn(result);
  await people();await restoreRoute(location.hash);
}

// Only opaque record IDs and section names go in the address bar.
// Search, folder labels, selection and scroll state live in this tab's memory.
const memories=new Map();
history.scrollRestoration='manual';
const names={photos:'timeline',folders:'folders',books:'books',people:'people',trash:'recently-deleted'};
let entry=0,entrySeq=0;
function snapshot(){
  if(!entry)return;
  memories.set(entry,{mode,year,folder,query,kind,order,y:scrollY,selecting,ids:[...selected]});
}
function address(){
  let path=names[page];
  if(page==='photos'&&folder){
    const ref=catalog.folders?.find(f=>f.name===folder)||catalog.items.find(p=>(p.folder||'•')===folder);
    if(ref)path='folders/'+ref.id;
  }
  if(page==='people'&&focusPerson)path+='/'+focusPerson;
  if(page==='books'&&book){
    path+='/'+(book.id||'draft');
    if(editing&&book.id)path+='/edit';
  }
  if(slides.length)path+='/photo/'+slides[slideIndex].id;
  else if(modal.querySelector('form[data-form="picker"][data-sec="-1"]'))path+='/choose';
  return '#/'+path;
}
function route(replace=false){
  const hash=address();
  const same=location.hash===hash;
  const isLayer=slides.length>0||hash.endsWith('/choose');
  if(!entry||(!replace&&!same))entry=++entrySeq;
  const state={folio:entry,layer:isLayer};
  if(replace||same)history.replaceState(state,'',hash);
  else history.pushState(state,'',hash);
  const title=page==='photos'&&folder?'Folders':names[page].replaceAll('-',' ');
  document.title=title[0].toUpperCase()+title.slice(1)+' · Folio';
  snapshot();
}
async function restoreRoute(hash){
  const previous=history.state?.folio;
  const stored=memories.get(previous);
  closeModal();free(true);entry=previous||++entrySeq;
  entrySeq=Math.max(entrySeq,entry);
  const [path,photo]=hash.slice(2).split('/photo/');
  const [section,id,op]=path.split('/');
  page=Object.keys(names).find(key=>names[key]===section)||'photos';
  if((page==='trash'||page==='people')&&!token)page='photos';
  focusPerson=page==='people'&&id?id:'';
  mode=token?(stored?.mode||'all'):'family';
  folder='';kind=stored?.kind||'';year=stored?.year||'';query=stored?.query||'';
  order=stored?.order||'new';
  selected=new Set(token?stored?.ids||[]:[]);selecting=!!token&&!!stored?.selecting;
  book=null;editing=false;
  await load(false);
  if(page==='folders'&&id){
    const p=items.get(id);
    const bin=catalog.folders?.find(f=>f.id===id);
    if(bin||p){folder=bin?.name||p.folder||'•';page='photos';}
  }
  if(page==='books'&&id){
    book=catalog.books.find(b=>b.id===id)||null;
    if(book&&op==='edit'&&token&&mode==='all'){
      book=structuredClone(book);editing=true;
    }
  }
  render();
  window.scrollTo(0,stored?.y||0);
  if(page==='books'&&id==='choose'&&token)choose(-1);
  if(photo&&items.has(photo)){
    const list=book?book.sections.flatMap(s=>s.ids.map(i=>items.get(i))):visible;
    const i=list.findIndex(p=>p.id===photo);
    if(i>=0)show(list,i,false,true);
  }
  route(true);
}
function closeLayer(){
  if(history.state?.layer&&memories.has(entry-1)){history.back();return;}
  closeModal();route(true);
}
window.addEventListener('popstate',()=>{
  if(editing&&!confirm('Discard unsaved book changes?')){
    history.pushState({folio:entry},'',address());return;
  }
  snapshot();restoreRoute(location.hash).catch(report);
});
window.addEventListener('storage',e=>{
  if(e.key==='folioForget'&&e.newValue==='1'&&remembered){
    token='';remembered=false;mode='family';reset();topbar.innerHTML='';
    people().then(()=>load()).then(()=>route(true)).catch(report);
  }
});
resume().catch(err=>{if(!(err instanceof Stale))main.textContent=err.message;});
