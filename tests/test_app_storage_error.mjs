import assert from "node:assert/strict";
import test from "node:test";

function makeElement(id = "") {
  const listeners = new Map();
  const attrs = new Map();
  return {
    id,
    dataset: {},
    style: { setProperty() {} },
    textContent: "",
    innerHTML: "",
    value: "",
    hidden: false,
    disabled: false,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    click() {
      for (const fn of listeners.get("click") ?? []) fn({ target: this, preventDefault() {} });
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    contains() { return false; },
    getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0 }; },
  };
}

async function withAppStubs({ localStorageImpl, cacheKey }, fn) {
  const prev = {
    document: globalThis.document,
    window: globalThis.window,
    location: globalThis.location,
    localStorage: globalThis.localStorage,
    fetch: globalThis.fetch,
    WebSocket: globalThis.WebSocket,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    MutationObserver: globalThis.MutationObserver,
    ResizeObserver: globalThis.ResizeObserver,
    IntersectionObserver: globalThis.IntersectionObserver,
  };

  const elements = new Map();
  const getEl = (id) => {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  };

  const doc = {
    documentElement: { dataset: {}, lang: "", style: { setProperty() {} } },
    body: makeElement("body"),
    getElementById: getEl,
    querySelector() { return null; },
    querySelectorAll() { return []; },
    addEventListener() {},
    createElement(tag) { return makeElement(tag); },
  };

  const loc = { protocol: "http:", host: "127.0.0.1:8000", hash: "", pathname: "/", search: "" };
  const win = {
    location: loc,
    addEventListener() {},
    dispatchEvent() {},
    matchMedia() { return { matches: false, addEventListener() {} }; },
    history: { replaceState() {} },
  };

  let wsConnected = false;
  class FakeWebSocket {
    constructor() { wsConnected = true; }
    addEventListener() {}
    close() {}
  }

  globalThis.document = doc;
  globalThis.window = win;
  globalThis.location = loc;
  globalThis.localStorage = localStorageImpl;
  globalThis.fetch = async (url) => ({
    ok: true,
    status: 200,
    async json() {
      if (String(url).includes("/i18n/")) return {};
      if (String(url).includes("/api/info")) return { hostname: "h", lan_ip: "127.0.0.1", version: "1" };
      if (String(url).includes("/api/network/interfaces")) return { selected: "auto", interfaces: [] };
      if (String(url).includes("/api/monitoring")) return { active: false, expires_at: null, duration_s: 1800 };
      return [];
    },
  });
  globalThis.WebSocket = FakeWebSocket;
  globalThis.requestAnimationFrame = () => 0;
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.IntersectionObserver = class { observe() {} disconnect() {} };

  try {
    await import(`../static/js/app.js?${cacheKey}`);
    await new Promise((r) => setTimeout(r, 30));
    await fn({ doc, elements, wsConnected });
  } finally {
    Object.assign(globalThis, prev);
  }
}

test("app boots and toggles theme/view when localStorage throws", async () => {
  const throwingStorage = {
    getItem() {
      const err = new Error("SecurityError");
      err.name = "SecurityError";
      throw err;
    },
    setItem() {
      const err = new Error("QuotaExceededError");
      err.name = "QuotaExceededError";
      throw err;
    },
  };

  await withAppStubs(
    { localStorageImpl: throwingStorage, cacheKey: "throwing" },
    ({ doc, elements, wsConnected }) => {
      assert.equal(doc.documentElement.dataset.theme, "light");
      assert.equal(wsConnected, true);

      elements.get("theme-dark").click();
      assert.equal(doc.documentElement.dataset.theme, "dark");

      elements.get("view-ip").click();
      assert.equal(elements.get("view-ip").getAttribute("aria-pressed"), "true");
    }
  );
});

test("app boots when localStorage is unavailable", async () => {
  await withAppStubs(
    { localStorageImpl: undefined, cacheKey: "unavailable" },
    ({ doc, wsConnected }) => {
      assert.equal(doc.documentElement.dataset.theme, "light");
      assert.equal(wsConnected, true);
    }
  );
});

test("app still reads and persists theme and view when localStorage works", async () => {
  const store = new Map([
    ["netping.theme", "dark"],
    ["netping.lang", "en"],
    ["netping.view", "ip"],
  ]);
  const workingStorage = {
    getItem(k) { return store.has(k) ? store.get(k) : null; },
    setItem(k, v) { store.set(k, String(v)); },
  };

  await withAppStubs(
    { localStorageImpl: workingStorage, cacheKey: "working" },
    ({ doc, elements, wsConnected }) => {
      assert.equal(doc.documentElement.dataset.theme, "dark");
      assert.equal(wsConnected, true);
      assert.equal(elements.get("view-ip").getAttribute("aria-pressed"), "true");

      elements.get("theme-light").click();
      assert.equal(store.get("netping.theme"), "light");

      elements.get("view-groups").click();
      assert.equal(store.get("netping.view"), "groups");
    }
  );
});
