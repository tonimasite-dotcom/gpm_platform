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
  if (payload?.kind === "verification_queue") {
    event.waitUntil(self.registration.showNotification(
      "Новый паспорт на проверку",
      {
        body: "Исполнитель отправил паспорт. Нажмите, чтобы открыть проверку документов.",
        icon: "/icons/Icon-192.png",
        tag: "gpm-verification-queue",
        data: { verificationQueue: true },
      },
    ));
    return;
  }
  const alerts = new Map([
    ["crm_order", ["Новая заявка из CRM", "Одобрите или отклоните публикацию."]],
    ["worker_applied", ["Новый отклик", "Откройте заявку и проверьте отклик."]],
    ["worker_confirmed", ["Исполнитель подтвердил выход", "Посмотрите состав заявки."]],
    ["owner_changed", ["Вам передали заявку", "Проверьте условия и состав заявки."]],
    ["owner_missing", ["Нет ответственного логиста", "Проверьте назначение логиста в CRM."]],
    ["sync_error", ["Ошибка обмена с CRM", "Проверьте синхронизацию заявки."]],
    ["cancel_review", ["Отмена требует согласования", "Проверьте состояние смены перед отменой."]],
    ["crew_short", ["Состав не укомплектован", "До начала не больше 2 часов. Проверьте свободные места."]],
    ["unconfirmed", ["Выход не подтвержден", "До начала не больше 30 минут. Свяжитесь с исполнителями."]],
    ["checkin_missing", ["Нет отметки о приходе", "Смена началась. Проверьте явку исполнителей."]],
  ]);
  if (payload && alerts.has(payload.kind) && validOrderId(payload.order_id)
      && typeof payload.event_id === "string" && /^[a-f0-9]{64}$/.test(payload.event_id)) {
    const [title, body] = alerts.get(payload.kind);
    const number = typeof payload.order_number === "string" ? payload.order_number.slice(0, 80).trim() : "";
    event.waitUntil(self.registration.showNotification(
      number ? title + " № " + number : title,
      { body, icon: "/icons/Icon-192.png", tag: "gpm-logist:" + payload.event_id,
        data: { ownerOrderId: payload.order_id } },
    ));
    return;
  }
  if (payload && ["assignment_declined", "order_cancelled"].includes(payload.kind)
      && validOrderId(payload.order_id) && typeof payload.event_id === "string"
      && /^[a-f0-9]{64}$/.test(payload.event_id)) {
    const number = typeof payload.order_number === "string" ? payload.order_number.slice(0, 80).trim() : "";
    const declined = payload.kind === "assignment_declined";
    const title = declined ? "Исполнитель отказался от заявки" : "Заявка отменена";
    event.waitUntil(self.registration.showNotification(
      number ? title + " № " + number : title,
      {
        body: declined
          ? "Место освободилось. Нажмите, чтобы открыть заявку."
          : "Ваш выход отменен. Нажмите, чтобы открыть список заявок.",
        icon: "/icons/Icon-192.png",
        tag: "gpm-assignment:" + payload.event_id,
        data: declined ? { ownerOrderId: payload.order_id } : { cancelledOrder: true },
      },
    ));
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
  const verification = event.notification.data?.verificationQueue === true;
  const ownerId = event.notification.data?.ownerOrderId;
  const cancelled = event.notification.data?.cancelledOrder === true;
  event.notification.close();
  if (!verification && !cancelled && !validOrderId(id) && !validOrderId(ownerId)) return;
  const target = new URL("/", self.location.origin);
  if (verification) {
    target.searchParams.set("verification_queue", "1");
  } else if (validOrderId(ownerId)) {
    target.searchParams.set("assignment_order", ownerId);
  } else if (!cancelled) {
    target.searchParams.set("order_change", id);
  }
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
