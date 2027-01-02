// Bump CACHE on every release so installed copies are told to reload.
const CACHE='performance-v2-4';
const ASSETS=['./','./index.html','./manifest.webmanifest','./icon-192.png','./icon-512.png','./vendor/zxing-0.23.0.min.js'];
const urls=ASSETS.map(a=>new URL(a,self.location).href);

self.addEventListener('install',event=>event.waitUntil(
 caches.open(CACHE).then(c=>c.addAll(ASSETS.map(a=>new Request(a,{cache:'reload'})))).then(()=>self.skipWaiting())));

self.addEventListener('activate',event=>event.waitUntil(
 caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('performance-v2-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));

// Network first. A good response refreshes the cache, so offline matches the last version seen.
async function respond(request,isApp){
 const cache=await caches.open(CACHE), key=isApp?urls[1]:request.url;
 const cached=()=>cache.match(key);
 try{
  const response=await fetch(request.url,{cache:'no-cache',redirect:isApp?'manual':'follow'});
  if(response.type==='opaqueredirect')return response;
  if(!response.ok)return await cached()||response;
  // Do not cache a captive-portal or unrelated page as the app.
  if(isApp&&!(await response.clone().text()).includes('<meta name="app" content="daily-performance">'))return await cached()||response;
  await (isApp?Promise.all([cache.put(urls[1],response.clone()),cache.put(urls[0],response.clone())]):cache.put(key,response.clone())).catch(()=>{});
  return response;
 }catch(e){return await cached()||Response.error()}
}

self.addEventListener('fetch',event=>{
 const request=event.request, url=new URL(request.url);
 if(request.method!=='GET'||url.origin!==self.location.origin)return;
 const plain=url.origin+url.pathname, isApp=request.mode==='navigate'&&(plain===urls[0]||plain===urls[1]);
 if(isApp||urls.includes(request.url))event.respondWith(respond(request,isApp));
});
