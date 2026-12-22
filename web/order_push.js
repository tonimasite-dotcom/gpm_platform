(() => {
  const scope = "/push/";
  let registration;

  const canUsePush = () =>
    window.isSecureContext &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window;

  const applicationKey = (key) => {
    const padded = key + "=".repeat((4 - (key.length % 4)) % 4);
    return Uint8Array.from(
      atob(padded.replace(/-/g, "+").replace(/_/g, "/")),
      (byte) => byte.charCodeAt(0),
    );
  };

  function activated(reg) {
    if (reg.active) return Promise.resolve();
    const worker = reg.installing || reg.waiting;
    if (!worker) return Promise.reject(new Error("Service worker unavailable"));
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => finish(new Error("Activation timed out")), 10000);
      function finish(error) {
        clearTimeout(timer);
        worker.removeEventListener("statechange", onChange);
        if (error) reject(error);
        else resolve();
      }
      function onChange() {
        if (worker.state === "activated") finish();
        if (worker.state === "redundant") finish(new Error("Activation failed"));
      }
      worker.addEventListener("statechange", onChange);
      onChange();
    });
  }

  window.gpmPrepareOrderPush = async (publicKey) => {
    if (!canUsePush()) return "unsupported";
    registration = await navigator.serviceWorker.register("/push/order-push-sw.js", {
      scope,
    });
    await activated(registration);
    if (Notification.permission === "denied") return "denied";
    const current = await registration.pushManager.getSubscription();
    if (!current) return "ready";
    const storedKey = new Uint8Array(current.options.applicationServerKey);
    const expectedKey = applicationKey(publicKey);
    if (
      storedKey.length !== expectedKey.length ||
      storedKey.some((byte, index) => byte !== expectedKey[index])
    ) {
      await current.unsubscribe();
      return "ready";
    }
    return "subscribed";
  };

  window.gpmEnableOrderPush = async (publicKey) => {
    // subscribe may prompt for permission. Call directly from the user's tap.
    const subscription = await registration.pushManager.subscribe({
      applicationServerKey: applicationKey(publicKey),
      userVisibleOnly: true,
    });
    const data = subscription.toJSON();
    return JSON.stringify({ endpoint: data.endpoint, keys: data.keys });
  };

  window.gpmDisableOrderPush = async () => {
    if (!canUsePush()) return;
    const reg = registration || await navigator.serviceWorker.getRegistration(scope);
    if (!reg || new URL(reg.scope).pathname !== scope) return;
    const subscription = await reg.pushManager.getSubscription();
    if (subscription) await subscription.unsubscribe();
    for (const notification of await reg.getNotifications()) notification.close();
  };

  window.gpmTakeVerificationQueue = () => {
    const url = new URL(location.href);
    const value = url.searchParams.get("verification_queue");
    if (value === null) return false;
    url.searchParams.delete("verification_queue");
    history.replaceState(history.state, "", url);
    return value === "1";
  };

  window.gpmTakeAssignmentOrder = () => {
    const url = new URL(location.href);
    const id = url.searchParams.get("assignment_order");
    if (id === null) return null;
    url.searchParams.delete("assignment_order");
    history.replaceState(history.state, "", url);
    return id.length > 0 && id.length <= 300 ? id : null;
  };

  window.gpmTakeOrderChange = () => {
    const url = new URL(location.href);
    const id = url.searchParams.get("order_change");
    if (id === null) return null;
    url.searchParams.delete("order_change");
    history.replaceState(history.state, "", url);
    return id.length > 0 && id.length <= 300 ? id : null;
  };
})();
