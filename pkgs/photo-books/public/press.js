"use strict";

// Page numbers are one-based. The cover and its introduction use section -1.
const press=(()=>{
  let plan, panel, bookId, paper='A4', spreadMode='auto', proof=false;
  let number=1, section=-1, photo='', current=-1, groups=[], mounted=[];
  let request, typing, resize, observer, pairing;
  const controls=()=>editing&&!proof;
  const part=()=>section<0?book:book.sections[section];
  const icons={
    back:'M20 12H4m7-7-7 7 7 7',
    edit:'m4 15 12-12 5 5-12 12-6 1zM14 5l5 5',
    download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
    left:'m15 5-7 7 7 7', right:'m9 5 7 7-7 7',
    zoom:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6M7 10h6m-3-3v6',
    eye:'M2 12Q12 -3 22 12 12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
    more:'M5 11h1v1H5zm6.5 0h1v1h-1zm6.5 0h1v1h-1z',
    alignLeft:'M4 5h16M4 10h9M4 15h15M4 20h8',
    alignCenter:'M4 5h16M7 10h10M4 15h16M8 20h8',
    alignRight:'M4 5h16M11 10h9M5 15h15M12 20h8'
  };
  const icon=name=>'<svg class="press-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="'+icons[name]+'"/></svg>';
  const named=label=>'aria-label="'+label+'" title="'+label+'"';
  const select=(id,label,pairs,chosen)=>'<select id="'+id+'" '+named(label)+'>'+
    pairs.map(([v,t])=>option(v,t,v===chosen)).join('')+'</select>';

  function toolbar(){
    const read=button('backbooks',icon('back')+'<span>Books</span>','plain to-books',named('Back to books'));
    const edit=button('discard',icon('back')+'<span>Cancel</span>','plain to-books',named('Cancel editing'));
    const more=token?button('bookOptions',icon('more'),'plain icon-btn',named('Book options')):'';
    const tools=editing?
      button('proof',proof?icon('edit')+'Edit':icon('eye')+'Preview')+button('savebook','Save book','primary'):
      (token?button('editor',icon('edit')+'Edit book'):'')+button('pdf',icon('download')+'<span>Download PDF</span>','primary download',named('Download PDF'));
    return '<div class="bookbar">'+(editing?edit:read)+
      '<div class="book-name"><strong>'+esc(book.title)+'</strong><small>'+status(book)+'</small></div>'+
      '<div class="book-tools">'+select('paper','Paper size',[['A4','A4'],['A5','A5']],paper)+tools+more+'</div></div>';
  }

  function close(){
    clearTimeout(typing);clearTimeout(resize);request?.abort();observer?.disconnect();
    panel=plan=bookId=null;mounted=[];groups=[];current=-1;number=1;section=-1;photo='';
    bookImages.clear();
  }

  function open(){
    if(!panel||book.id!==bookId&&bookId)close();
    bookId=book.id;
    proof=false;
    observer?.disconnect();
    main.innerHTML='<div class="press">'+toolbar()+
      '<div class="studio"><div class="desk"><div id="leaves" aria-label="Book pages"><p>Preparing pages…</p></div>'+
      '<div class="turns">'+button('previousSpread',icon('left'),'round',named('Previous pages'))+
      '<output id="pageNo" aria-live="polite"></output><input type="range" min="1" value="1" aria-label="Go to page" id="bookPage">'+
      button('nextSpread',icon('right'),'round',named('Next pages'))+'</div>'+
      '<div class="desk-tools"><select id="chapters" aria-label="Go to section"></select>'+
      select('spreads','Page layout',[['auto','Auto layout'],['one','Single page'],['two','Two pages']],spreadMode)+
      button('enlarge',icon('zoom'),'plain icon-btn',named('Enlarge page'))+'</div></div>'+
      (editing?'<aside id="inspector" aria-label="Edit page"></aside>':'')+'</div></div>';
    panel=$('#leaves');
    panel.addEventListener('scroll',sync,{passive:true});
    observer=new ResizeObserver(()=>{
      clearTimeout(resize);
      resize=setTimeout(()=>{if(panel&&plan)arrange();},80);
    });
    observer.observe(panel);
    plan=null;
    refresh();
  }

  // Edits only request coordinates and line breaks. The media cache survives reflow.
  async function refresh(target){
    clearTimeout(typing);request?.abort();
    request=new AbortController();
    const {signal}=request;
    panel.setAttribute('aria-busy','true');
    try{
      const data=editing?await api(base()+'/layout/'+paper,book,false,false,signal):
        await api(base()+'/books/'+book.id+'/'+paper+'?mode='+mode+'&layout=1',undefined,false,false,signal);
      if(signal.aborted)return;
      plan=data;
      if(target){
        const index=plan.pages.findIndex(p=>p.section===target.section&&(!target.photo||p.photos.some(f=>f.id===target.photo)));
        if(index!==-1)number=index+1;
        photo=target.photo||'';
      }
      number=Math.min(number,plan.pages.length);
      $('#chapters').innerHTML=option(-1,'Cover',false)+book.sections.map((s,i)=>
        option(i,(i+1)+' · '+(s.title||'Untitled'),false)).join('');
      $('#bookPage').max=plan.pages.length;
      arrange(true);
      panel.inert=false;
      if(editing)$('#inspector').inert=false;
      if(target?.photo&&controls())$('.photo-tools')?.scrollIntoView({block:'nearest'});
      panel.removeAttribute('aria-busy');
    }catch(err){
      if(signal.aborted||err instanceof Stale)return;
      panel.removeAttribute('aria-busy');
      panel.inert=false;
      if(!plan)panel.innerHTML=button('reloadBook','Try again');
      report(err);
    }
  }

  function pageArt(n){
    const p=plan.pages[n-1];
    const rect=r=>' x="'+r.x+'" y="'+r.y+'" width="'+r.w+'" height="'+r.h+'"';
    return '<svg viewBox="0 0 '+plan.width+' '+plan.height+'" class="art" aria-hidden="true">'+
      '<rect width="100%" height="100%" fill="'+p.background+'"/>'+
      p.marks.map(r=>'<rect'+rect(r)+' fill="'+r.color+'"/>').join('')+
      p.lines.map(l=>'<text x="'+l.x+'" y="'+l.y+'" font-size="'+l.size+'" class="face-'+l.font+'" fill="'+l.color+
        '" data-field="'+l.field+'">'+esc(l.value)+'</text>').join('')+
      p.photos.map(f=>'<g data-id="'+f.id+'"><rect'+rect(f)+' fill="#dad8ce"/><image'+rect(f)+
        ' preserveAspectRatio="xMidYMid '+(f.fill?'slice':'meet')+'" data-photo="'+f.id+'"/></g>').join('')+'</svg>';
  }

  function spread(pair){
    const leaves=pair.map(n=>button('leaf:'+n,pageArt(n),'leaf',named((controls()?'Edit':'Enlarge')+' page '+n))).join('');
    return '<div class="binding '+(pair.length===2?'open':pair[0]===1?'cover':'single')+'">'+leaves+'</div>';
  }

  function arrange(force=false){
    const two=spreadMode==='two'||(spreadMode==='auto'&&panel.clientWidth>=720);
    if(force||two!==pairing){
      pairing=two;
      groups=[[1]];
      for(let n=2;n<=plan.pages.length;n+=two?2:1)groups.push(two&&n<plan.pages.length?[n,n+1]:[n]);
      panel.classList.toggle('paired',two);
      panel.innerHTML=groups.map((_,i)=>'<div class="spreadpage" data-index="'+i+'" inert></div>').join('');
      mounted=[];
    }
    const index=groups.findIndex(pair=>pair.includes(number));
    panel.scrollLeft=index*panel.clientWidth;
    current=-1;
    sync();
  }

  function sync(){
    if(!panel||!plan||!panel.clientWidth)return;
    const index=Math.max(0,Math.min(groups.length-1,Math.round(panel.scrollLeft/panel.clientWidth)));
    const pair=groups[index];
    $('[data-act=previousSpread]').disabled=index===0;
    $('[data-act=nextSpread]').disabled=index===groups.length-1;
    if(index===current)return;
    // Keep only this spread and three on either side mounted and decoded.
    const direction=index<current?-1:1, next=[panel.children[index]];
    for(let i=1;i<=3;i++){
      for(const j of [index+i*direction,index-i*direction]){
        if(groups[j])next.push(panel.children[j]);
      }
    }
    for(const node of mounted)if(!next.includes(node))node.replaceChildren();
    for(const node of next){
      node.inert=node!==next[0];
      if(!node.firstChild)node.innerHTML=spread(groups[+node.dataset.index]);
    }
    mounted=next;
    bookImages.show(next);
    current=index;
    $('#pageNo').textContent=pair.join('–')+' / '+plan.pages.length;
    $('#bookPage').value=pair[0];
    if(!pair.includes(number)){number=pair[0];photo='';}
    selectPage(number,photo);
  }

  function turn(by,n){
    if(!plan)return;
    const index=n?groups.findIndex(pair=>pair.includes(n)):current+by;
    if(!groups[index])return;
    if(n&&index===current)return selectPage(n);
    const instant=n||matchMedia('(prefers-reduced-motion: reduce)').matches;
    if(n){number=n;photo='';}
    panel.scrollTo({left:index*panel.clientWidth,behavior:instant?'instant':'smooth'});
    if(instant)sync();
  }

  function selectPage(n,id='',field=''){
    const p=plan.pages[n-1];
    number=n;
    section=p.section;
    $('#chapters').value=section;
    photo=p.photos.some(f=>f.id===id)?id:p.photos[0]?.id||'';
    if(!controls())return;
    const aside=$('#inspector');
    const key=[section,photo,n,p.photos.length].join('/');
    if(aside.dataset.key!==key){
      aside.dataset.key=key;
      inspect(aside.contains(document.activeElement)&&document.activeElement.matches('#btext,#btitle')&&
        aside.dataset.section===String(section));
    }
    for(const el of panel.querySelectorAll('.selected'))el.classList.remove('selected');
    const leaf=$('[data-act="leaf:'+n+'"]');
    leaf.classList.add('selected');
    if(photo)leaf.querySelector('g[data-id="'+photo+'"]').classList.add('selected');
    if(field){
      $('#b'+field).focus({preventScroll:true});
      $('#b'+field).scrollIntoView({block:'nearest'});
    }
  }

  function inspect(keepWriting=false){
    const cover=section===-1,s=part(),style=s.style||{};
    const align=style.align||(cover?'center':'left');
    const page=plan.pages[number-1],choice=page.photos.findIndex(f=>f.id===photo);
    const head=cover?'Cover':(s.textOnly?'Text':'Section')+' '+(section+1);
    const photoIndex=cover?-1:s.ids.indexOf(photo);
    const size=cover?book.coverSize:s.sizes?.[photo];
    const sizes=[['auto','Auto'],['small','Small'],['large','Large'],['fill','Fill frame']];
    const position=cover?'Cover photo':'Photo '+(photoIndex+1)+' of '+s.ids.length;
    const alignBtn=v=>button('align:'+v,icon('align'+v[0].toUpperCase()+v.slice(1)),'plain icon-btn',
      named('Align '+v)+' aria-pressed="'+(v===align)+'"');
    const photoTools=!photo?'':'<div class="edit-group photo-tools"><div class="row spread"><b>'+position+'</b>'+
      (page.photos.length>1?button('otherPhoto',choice?'Select top':'Select bottom','text-action'):'')+'</div>'+
      '<div class="row">'+select('photoSize','Photo size',sizes,size||'auto')+
      (cover?button('changeCover','Change photo'):button('earlier',icon('left'),'icon-btn',named('Move photo earlier')+(photoIndex===0?' disabled':''))+
      button('later',icon('right'),'icon-btn',named('Move photo later')+(photoIndex===s.ids.length-1?' disabled':''))+
      button('omit','Remove','danger plain'))+'</div>'+
      (size==='fill'?'<small>Fill frame crops the edges in the book.</small>':'')+'</div>';
    const aside=$('#inspector');
    // Text may push photos off this page mid-sentence. Keep the actual input
    // mounted so the caret, selection, IME composition and undo stack survive.
    if(keepWriting){
      aside.querySelector('.row small').textContent='Page '+number;
      aside.querySelector('.photo-slot').innerHTML=photoTools;
      return;
    }
    aside.dataset.section=section;
    aside.innerHTML='<div class="row spread"><h2>'+head+'</h2><small>Page '+number+'</small></div>'+
      '<label>'+(cover?'Title':'Heading')+'<input id="btitle" maxlength="120" value="'+esc(s.title)+'"></label>'+
      '<label>'+(cover?'Introduction':'Text')+'<textarea id="btext" maxlength="4000" placeholder="Write a few words…">'+esc(s.text)+'</textarea></label>'+
      '<div class="text-tools">'+select('font','Body font',[['serif','Serif'],['italic','Italic'],['sans','Sans']],style.font||'serif')+
      select('size','Body text size',[['small','Small'],['normal','Regular'],['large','Large']],style.size||'normal')+
      alignBtn('left')+alignBtn('center')+alignBtn('right')+'</div>'+
      '<div class="photo-slot">'+photoTools+'</div>'+(cover?'':'<div class="edit-group">'+button('insert:'+section,'＋ Add photos')+
      '<div class="row">'+button('secup','↑','',named('Move section up')+(section===0?' disabled':''))+
      button('secdown','↓','',named('Move section down')+(section===book.sections.length-1?' disabled':''))+
      button('drop','Remove section','danger plain')+'</div></div>')+
      '<div class="edit-group"><b>Insert after '+(cover?'cover':'section')+'</b><div class="row">'+
      button('addsec','＋ Section')+button('addtext','＋ Text section')+'</div></div>';
    aside.scrollTop=0;
  }

  function input(el){
    if(!controls())return;
    const s=part();
    if(el.id==='btitle'||el.id==='btext'){
      s[el.id.slice(1)]=el.value;
      if(section===-1)$('.book-name strong').textContent=book.title;
      clearTimeout(typing);request?.abort();
      const target={section};
      typing=setTimeout(()=>refresh(section===target.section?target:null),180);
    }
    if(el.id==='size'||el.id==='font'){
      (s.style??={})[el.id]=el.value;
      refresh({section});
    }
    if(el.id==='photoSize'){
      if(section<0)book.coverSize=el.value;
      else (s.sizes??={})[photo]=el.value;
      inspect();
      refresh({section,photo});
    }
  }

  function change(el){
    const value=el.value;
    if(el.id==='spreads'){spreadMode=value;if(plan)arrange(true);}
    if(el.id==='paper'){paper=value;refresh();}
    if(el.id==='bookPage')turn(0,+value);
    if(el.id==='chapters'&&plan)turn(0,plan.pages.findIndex(p=>p.section===+value)+1);
  }

  function options(){
    const content=editing?
      (!book.id?'<label>Book language'+langMenu()+'</label>':'')+
      (me.locked?'<label class="row"><input type="checkbox" id="bprivate"'+flag(book.private)+'> Keep this book private</label>':'')+
      '<small>A family book shares the title, introduction and text sections. Photo sections with only private photos stay hidden.</small>'+
      button('close','Done','primary'):
      button('deletebook:'+book.id,'Delete book','danger');
    dialog('Book options','<div class="stack">'+content+button('lock',lockIcon+' Lock Folio','plain')+'</div>');
    if($('#bprivate'))$('#bprivate').onchange=e=>{
      book.private=e.target.checked;
      $('.book-name small').innerHTML=status(book);
    };
  }

  function enlarge(n){
    dialog('Page '+n+' of '+plan.pages.length,
      '<div class="zoom-scroll" tabindex="0"><div class="enlarged">'+pageArt(n)+'</div></div>','wide page-zoom');
    bookImages.show([modal,...mounted]);
  }

  function insert(index,ids){
    if(book.sections.reduce((n,s)=>n+s.ids.length,0)+ids.length>500)
      throw new Error('Choose up to 500 photos per book.');
    const s=book.sections[index];
    s.ids.push(...ids);
    delete s.textOnly;
    update({section:index,photo:ids[0]});
  }

  function update(target){
    if(book.coverId&&!book.sections.some(s=>s.ids.includes(book.coverId)))delete book.coverId;
    // The old page's section and photo indexes are no longer safe to edit.
    plan=null;
    panel.inert=true;
    $('#inspector').inert=true;
    $('#inspector').dataset.key='';
    refresh(target);
  }

  function action(a,k,el){
    if(!panel)return;
    if(a==='reloadBook')return refresh();
    if(a==='nextSpread')return turn(1);
    if(a==='previousSpread')return turn(-1);
    if(a==='bookOptions')return options();
    if(!plan)return;
    if(a==='enlarge')return enlarge(number);
    if(a==='leaf'){
      if(!controls())return enlarge(+k);
      selectPage(+k,el.dataset.photo,el.dataset.field);
      if(el.dataset.photo)$('.photo-tools')?.scrollIntoView({block:'nearest'});
      return;
    }
    if(a==='proof'){
      proof=!proof;
      $('#inspector').hidden=proof;
      $('.bookbar').outerHTML=toolbar();
      arrange(true);
      return;
    }
    if(!controls())return;
    const s=part();
    if(a==='align'){
      (s.style??={}).align=k;
      inspect();
      return refresh({section});
    }
    if(a==='otherPhoto')return selectPage(number,plan.pages[number-1].photos.find(f=>f.id!==photo).id);
    if(a==='changeCover'){
      const ids=new Set(book.sections.flatMap(s=>s.ids));
      return dialog('Choose a cover photo','<div class="cover-choices">'+[...ids].map((id,i)=>
        button('cover:'+id,thumb(id),'tile'+(id===photo?' chosen':''),named('Use photo '+(i+1)))).join('')+'</div>','wide');
    }
    if(a==='cover'){
      book.coverId=k;closeModal();
      return update({section:-1,photo:k});
    }
    if(a==='addsec'||a==='addtext'){
      if(book.sections.length>=250)throw new Error('A book can have up to 250 sections.');
      book.sections.splice(section+1,0,{title:'',text:'',ids:[],textOnly:a==='addtext'});
      return update({section:section+1});
    }
    if(a==='drop'){
      if(!confirm('Remove this section from the book? Your library photos will stay in place.'))return;
      book.sections.splice(section,1);
      return update({section:Math.min(section,book.sections.length-1)});
    }
    if(a==='omit'){
      const index=s.ids.indexOf(photo);
      if(index===-1)return;
      s.ids.splice(index,1);
      if(s.sizes)delete s.sizes[photo];
      return update({section});
    }
    const move=(list,i,by)=>{
      if(list[i+by]!==undefined)[list[i],list[i+by]]=[list[i+by],list[i]];
    };
    if(a==='secup'||a==='secdown'){
      const by=a==='secup'?-1:1;
      move(book.sections,section,by);
      return update({section:section+by,photo});
    }
    if(a==='earlier'||a==='later'){
      move(s.ids,s.ids.indexOf(photo),a==='earlier'?-1:1);
      return update({section,photo});
    }
  }

  return {open,close,action,sync,turn,insert,input,change};
})();
