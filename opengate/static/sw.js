// OpenGate push service worker — handles Web Push ONLY.
// No caching of any kind: gate data must never be served stale.

// Delivery receipts: tell the server each push actually reached this device and
// whether it was displayed, so a silent failure is visible in the server log.
function receipt(id, stage, detail) {
  return fetch("/api/push/receipt", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id: id || "", stage: stage, detail: detail || ""}),
  }).catch(function () {});
}

self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (event) { event.waitUntil(self.clients.claim()); });

self.addEventListener("push", function (event) {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = {}; }
  const title = data.title || "OpenGate";
  event.waitUntil(
    receipt(data.id, "received").then(function () {
      return self.registration.showNotification(title, {
        body: data.body || "",
        icon: "/static/icons/icon-192.png",
        tag: data.id || undefined,
        data: { url: data.url || "/" },
      });
    }).then(function () {
      shownAt[data.id] = Date.now();
      return receipt(data.id, "shown").then(function () {
        // Is it still active a moment later? Distinguishes "Android hides it"
        // (still active) from "something cancelled it" (gone, close fired).
        return new Promise(function (r) { setTimeout(r, 2000); });
      }).then(function () {
        return self.registration.getNotifications();
      }).then(function (list) {
        return receipt(data.id, "active-after-2s", String(list.length) + " active");
      });
    }, function (err) {
      return receipt(data.id, "show-failed", String(err && err.message || err));
    })
  );
});

const shownAt = {};

self.addEventListener("notificationclose", function (event) {
  const id = event.notification.tag || "";
  const ms = shownAt[id] ? Date.now() - shownAt[id] : -1;
  event.waitUntil(receipt(id, "closed", "after " + ms + "ms"));
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (list) {
      for (const client of list) {
        if (client.url.includes(self.location.host) && "focus" in client) {
          client.navigate(url);
          return client.focus();
        }
      }
      return clients.openWindow(url);
    })
  );
});
