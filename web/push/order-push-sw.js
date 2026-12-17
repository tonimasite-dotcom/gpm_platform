self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

function validOrderId(id) {
  return typeof id === "string" && id.length > 0 && id.length <= 300;
}

self.addEventListener("push", (event) => {
  let payload;
  try {
    payload = event.data && event.data.json();
  } catch {
    return;
  }
  if (!payload || payload.kind !== "order_change" || !validOrderId(payload.order_id)) return;

  const number = typeof payload.order_number === "string" ? payload.order_number.slice(0, 80).trim() : "";
  event.waitUntil(self.registration.showNotification(
    number ? "Изменилась заявка № " + number : "Изменились условия заявки",
    {
      body: "Логист изменил условия. Нажмите, чтобы посмотреть изменения и ответить.",
      icon: "/icons/Icon-192.png",
      tag: "gpm-order-change:" + payload.order_id,
      data: { orderId: payload.order_id },
    },
  ));
});

self.addEventListener("notificationclick", (event) => {
  const id = event.notification.data?.orderId;
  event.notification.close();
  if (!validOrderId(id)) return;
  const target = new URL("/", self.location.origin);
  target.searchParams.set("order_change", id);
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const current = windows.find((client) => {
      const url = new URL(client.url);
      return url.origin === target.origin && url.pathname === "/";
    });
    if (current) {
      try {
        const opened = await current.navigate(target.href);
        if (opened) return opened.focus();
      } catch {
        // The window may have closed while the notification was being clicked.
      }
    }
    return self.clients.openWindow(target.href);
  })());
});
