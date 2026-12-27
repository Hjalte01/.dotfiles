"use strict";

// One in-memory cache for the open book. The reader supplies the visible
// spread first, then its neighbours in the order they should be warmed.
const bookImages=(()=>{
  const cache=new Map(), active=new Map(), failures=new Map();
  const wanted=new Map(), visible=new Set();
  const concurrency=4, capacity=36;

  function trim(){
    for(const [id,url] of cache){
      if(cache.size<=capacity)break;
      if(wanted.has(id))continue;
      URL.revokeObjectURL(url);
      cache.delete(id);
    }
  }
  function paint(id){
    const url=cache.get(id)||urls.get(id+'thumb');
    for(const image of wanted.get(id)){
      if(url&&image.getAttribute('href')!==url)image.setAttribute('href',url);
      if(failures.get(id)?.done)image.dataset.failed='true';
      else delete image.dataset.failed;
    }
  }
  function cancel(id){
    active.get(id)?.abort();
    active.delete(id);
    clearTimeout(failures.get(id)?.timer);
    failures.delete(id);
  }
  async function load(id){
    const request=new AbortController();
    active.set(id,request);
    const timeout=setTimeout(()=>request.abort(),12000);
    try{
      const blob=await api(base()+'/media/'+id+'/leaf',undefined,true,false,request.signal);
      // A lock or page jump may have cancelled even a completed response.
      if(active.get(id)!==request)return;
      cache.set(id,URL.createObjectURL(blob));
      failures.delete(id);
      trim();
      paint(id);
    }catch(error){
      if(active.get(id)!==request)return;
      if(error instanceof Stale)return clear();
      const failure=failures.get(id);
      if(!failure){
        const retry={timer:setTimeout(()=>{retry.timer=null;pump();},800)};
        failures.set(id,retry);
      }else{
        failure.done=true;
        paint(id);
        if(visible.has(id))notify('A photo couldn’t load. Return to this page to retry.');
      }
    }finally{
      clearTimeout(timeout);
      if(active.get(id)===request){
        active.delete(id);
        pump();
      }
    }
  }
  function pump(){
    const queue=[...wanted.keys()];
    for(const id of queue){
      const failure=failures.get(id);
      if(cache.has(id)||active.has(id)||failure?.timer||failure?.done)continue;
      if(active.size>=concurrency){
        if(!visible.has(id))break;
        // A jump should not wait behind speculative work.
        const last=queue.findLast(key=>active.has(key)&&!visible.has(key));
        if(!last)break;
        cancel(last);
      }
      load(id);
    }
  }
  function show(panels){
    const previous=new Set(visible);
    wanted.clear();
    visible.clear();
    panels.forEach((panel,index)=>{
      for(const image of panel.querySelectorAll('image[data-photo]')){
        const id=image.dataset.photo;
        if(!wanted.has(id))wanted.set(id,[]);
        wanted.get(id).push(image);
        if(!index)visible.add(id);
      }
    });
    for(const id of active.keys())if(!wanted.has(id))cancel(id);
    for(const [id,failure] of failures){
      if(!wanted.has(id)||(failure.done&&visible.has(id)&&!previous.has(id)))cancel(id);
    }
    for(const id of wanted.keys())paint(id);
    trim();
    pump();
  }
  function clear(){
    for(const nodes of wanted.values())for(const image of nodes)image.removeAttribute('href');
    show([]);
    for(const url of cache.values())URL.revokeObjectURL(url);
    cache.clear();
  }
  window.addEventListener('online',()=>{
    for(const id of failures.keys())if(!active.has(id))cancel(id);
    pump();
  });
  return {show,clear};
})();
