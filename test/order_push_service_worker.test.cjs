const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("web/push/order-push-sw.js", "utf8");

function setup(windows = []) {
  const handlers = {};
  const notifications = [];
  const opened = [];
  const scope = {
    addEventListener(name, handler) { handlers[name] = handler; },
    location: { origin: "https://app.gpmbot.ru" },
    registration: {
      async showNotification(title, options) { notifications.push({ title, options }); },
    },
    clients: {
      async matchAll(options) {
        assert.equal(options.type, "window");
        assert.equal(options.includeUncontrolled, true);
        return windows;
      },
      async openWindow(url) { opened.push(url); },
    },
  };
  vm.runInNewContext(source, { self: scope, URL });
  const click = async (data) => {
    let closed = false;
    let pending;
    handlers.notificationclick({
      notification: { data, close() { closed = true; } },
      waitUntil(promise) { pending = promise; },
    });
    assert.equal(closed, true);
    await pending;
  };
  return { handlers, notifications, opened, click };
}

test("a push displays an actionable message and opens the precise order", async () => {
  const { handlers, notifications, opened, click } = setup();
  const id = "B/108+Б";
  let pending;
  handlers.push({
    data: { json: () => ({ kind: "order_change", order_id: id, order_number: "108/26" }) },
    waitUntil(promise) { pending = promise; },
  });
  await pending;
  assert.equal(notifications[0].title, "Изменилась заявка № 108/26");
  assert.match(notifications[0].options.body, /Нажмите/);
  await click(notifications[0].options.data);
  const target = new URL(opened[0]);
  assert.equal(target.origin, "https://app.gpmbot.ru");
  assert.equal(target.pathname, "/");
  assert.equal(target.searchParams.get("order_change"), id);
});

test("a push click navigates the existing GPM window and focuses it", async () => {
  let navigated;
  let focused = false;
  const { opened, click } = setup([{
    url: "https://app.gpmbot.ru/#/",
    async navigate(url) {
      navigated = url;
      return { async focus() { focused = true; } };
    },
  }]);
  await click({ orderId: "B/109" });
  assert.equal(new URL(navigated).searchParams.get("order_change"), "B/109");
  assert.equal(focused, true);
  assert.deepEqual(opened, []);
});

test("passport push contains no applicant data and opens the review queue", async () => {
  const { handlers, notifications, opened, click } = setup();
  let pending;
  handlers.push({
    data: { json: () => ({ kind: "verification_queue", private_marker: "synthetic-private" }) },
    waitUntil(promise) { pending = promise; },
  });
  await pending;
  assert.equal(notifications[0].title, "Новый паспорт на проверку");
  assert.doesNotMatch(JSON.stringify(notifications[0]), /synthetic-private/);
  await click(notifications[0].options.data);
  const target = new URL(opened[0]);
  assert.equal(target.searchParams.get("verification_queue"), "1");
  assert.equal(target.searchParams.has("order_change"), false);
});


test("refusal notification opens the owner order, cancellation opens the list", async () => {
  const { handlers, notifications, opened, click } = setup();
  const id = "ORDER/1";
  for (const kind of ["assignment_declined", "order_cancelled"]) {
    let pending;
    handlers.push({
      data: { json: () => ({ kind, order_id: id, order_number: "1", event_id: "a".repeat(64) }) },
      waitUntil(promise) { pending = promise; },
    });
    await pending;
    await click(notifications.at(-1).options.data);
  }
  assert.equal(notifications[0].title, "Исполнитель отказался от заявки № 1");
  assert.equal(new URL(opened[0]).searchParams.get("assignment_order"), id);
  assert.equal(notifications[1].title, "Заявка отменена № 1");
  assert.equal(new URL(opened[1]).search, "");
});

test("two successive revisions report their notification identity without real delivery", async () => {
  const {handlers, notifications} = setup();
  for (const [order_id,revision] of [["QA-1",1],["QA-1",2],["QA-2",1]]) {
    let pending;
    handlers.push({data:{json:()=>({kind:"order_change",order_id,revision})},waitUntil(p){pending=p}});
    await pending;
  }
  assert.equal(notifications.length,3);
  const [a,b,c]=notifications.map(n=>n.options);
  assert.notEqual(a.tag,c.tag);
  console.log("QA_REVISION same_tag",a.tag===b.tag,"renotify",b.renotify===true,"calls",notifications.length);
});
