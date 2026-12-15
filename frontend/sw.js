const files=["/","/cleaning.js","/decision.js","/app.js","/assets.js","/lab.js","/pilot.js","/styles.css"];
self.addEventListener("install",e=>e.waitUntil(caches.open("pvom-shell-v41").then(c=>c.addAll(files))));
self.addEventListener("fetch",e=>{
 const u=new URL(e.request.url);
 if(u.origin===location.origin&&files.includes(u.pathname)&&e.request.method==="GET")
   e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));
});
