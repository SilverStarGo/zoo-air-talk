// PWA 서비스 워커: 화면 파일(껍데기)만 저장해 두고, 데이터(/api/)는 늘 인터넷에서 새로 받습니다.
// 화면 파일을 바꾸면 VERSION을 올립니다(예전 저장본을 지움).
const VERSION = "zoo-shell-v10";
const SHELL = ["/", "/index.html", "/animals.js", "/chart.js", "/app.js", "/style.css", "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return; // 데이터와 다른 사이트 요청은 브라우저에 맡김 (저장하지 않음)
  }
  // 화면 파일: 인터넷이 되면 새 파일을 받아 저장하고, 안 되면 저장본을 씁니다.
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(e.request).then((hit) => hit || caches.match("/index.html")))
  );
});
