// Run with node --test test_book_images.js. No browser or network required.
const test=require('node:test');
const {setImmediate}=require('node:timers/promises');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync(require.resolve('./public/book-images.js'),'utf8');

function panel(...ids){
  const images=ids.map(photo=>({
    dataset:{photo}, getAttribute(k){return this[k];},
    setAttribute(k,v){this[k]=v;}, removeAttribute(k){delete this[k];}
  }));
  return {images, querySelectorAll:()=>images};
}

function reader(){
  const requests=[], created=[], revoked=[], messages=[], timers=new Set();
  const book=vm.runInNewContext(source+'\nbookImages',{
    AbortController, Stale:class extends Error {}, window:{addEventListener(){}},
    base:()=>'/api/profile', urls:new Map([['athumb','thumbnail']]),
    notify:message=>messages.push(message),
    setTimeout:fn=>{timers.add(fn);return fn;},clearTimeout:fn=>timers.delete(fn),
    URL:{createObjectURL:blob=>{created.push(blob);return blob;},revokeObjectURL:url=>revoked.push(url)},
    api:(path,body,blob,leaving,signal)=>new Promise((resolve,reject)=>{
      requests.push({path,signal,resolve,reject});
    })
  });
  return {book,requests,created,revoked,messages,timers};
}

test('preloads neighbours once and shares the same image with a new spread',async()=>{
  const {book,requests,revoked}=reader();
  const cover=panel('a'), first=panel('a','b');
  book.show([cover, first, panel('c'), panel('d')]);
  assert.equal(cover.images[0].href,'thumbnail');
  assert.deepEqual(requests.map(r=>r.path),[...'abcd'].map(id=>'/api/profile/media/'+id+'/leaf'));
  requests[0].resolve('full');
  await setImmediate();
  assert.equal(first.images[0].href,'full');
  const zoom=panel('a');
  book.show([zoom,cover,first]);
  assert.equal(zoom.images[0].href,'full');
  assert.equal(requests.length,4);
  book.clear();
  assert.deepEqual(revoked,['full']);
  assert.equal(zoom.images[0].href,undefined);
});

test('a jump prioritizes visible photos and a lock discards late results',async()=>{
  const {book,requests,created}=reader();
  book.show([panel('a','b','c','d'),panel('e')]);
  assert.equal(requests.length,4);
  book.show([panel('e'),panel('a','b'),panel('c','d')]);
  assert.equal(requests.at(-1).path,'/api/profile/media/e/leaf');
  assert.ok(requests[3].signal.aborted);
  book.clear();
  assert.ok(requests.every(r=>r.signal.aborted));
  book.show([panel('a')]);
  requests[0].resolve('stale');
  requests.at(-1).resolve('fresh');
  await setImmediate();
  assert.deepEqual(created,['fresh']);
});

test('a transient failure retries once, then retries on returning',async()=>{
  const {book,requests,timers,messages}=reader();
  const page=panel('a');
  book.show([page]);
  requests[0].reject(new Error());
  await setImmediate();
  assert.equal(timers.size,1);
  [...timers][0]();
  requests[1].reject(new Error());
  await setImmediate();
  assert.equal(messages.length,1);
  assert.equal(page.images[0].dataset.failed,'true');
  book.show([panel(),page]);
  book.show([page]);
  requests[2].resolve('ready');
  await setImmediate();
  assert.equal(page.images[0].href,'ready');
  assert.equal(page.images[0].dataset.failed,undefined);
});

test('long books evict old URLs while keeping nearby photos ready',async()=>{
  const {book,requests,revoked}=reader();
  for(let n=0;n<50;n++){
    book.show([panel(String(n))]);
    requests.at(-1).resolve('blob:'+n);
    await setImmediate();
  }
  assert.equal(revoked.length,14);
  const back=panel('48');
  book.show([back]);
  assert.equal(back.images[0].href,'blob:48');
  assert.equal(requests.length,50);
  book.clear();
  assert.equal(new Set(revoked).size,50);
});
