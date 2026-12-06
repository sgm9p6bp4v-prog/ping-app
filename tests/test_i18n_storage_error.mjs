import assert from "node:assert/strict";
import test from "node:test";
import { getLang, loadLang, t } from "../static/js/i18n.js";

function withBrowserStubs({ fetchImpl, localStorageImpl }, fn) {
  const prevFetch = globalThis.fetch;
  const prevDocument = globalThis.document;
  const prevLocalStorage = globalThis.localStorage;

  const elements = [
    {
      getAttribute(name) {
        return name === "data-i18n" ? "title" : null;
      },
      textContent: "initial",
    },
  ];

  globalThis.fetch = fetchImpl;
  globalThis.document = {
    documentElement: { lang: "" },
    querySelectorAll() {
      return elements;
    },
  };
  globalThis.localStorage = localStorageImpl;

  return Promise.resolve()
    .then(() => fn({ elements }))
    .finally(() => {
      globalThis.fetch = prevFetch;
      globalThis.document = prevDocument;
      globalThis.localStorage = prevLocalStorage;
    });
}

test("loadLang does not abort when localStorage.setItem throws", async () => {
  await withBrowserStubs(
    {
      fetchImpl: async () => ({ ok: true, async json() { return { title: "Ping Dashboard" }; } }),
      localStorageImpl: {
        setItem() {
          const err = new Error("QuotaExceededError");
          err.name = "QuotaExceededError";
          throw err;
        },
      },
    },
    async ({ elements }) => {
      const lang = await loadLang("it");
      assert.equal(lang, "it");
      assert.equal(getLang(), "it");
      assert.equal(globalThis.document.documentElement.lang, "it");
      assert.equal(t("title", "Fallback"), "Ping Dashboard");
      assert.equal(elements[0].textContent, "Ping Dashboard");
    }
  );
});

test("loadLang does not abort when localStorage is unavailable", async () => {
  await withBrowserStubs(
    {
      fetchImpl: async () => ({ ok: true, async json() { return { title: "Ping Dashboard" }; } }),
      localStorageImpl: undefined,
    },
    async ({ elements }) => {
      const lang = await loadLang("en");
      assert.equal(lang, "en");
      assert.equal(getLang(), "en");
      assert.equal(t("title", "Fallback"), "Ping Dashboard");
      assert.equal(elements[0].textContent, "Ping Dashboard");
    }
  );
});

test("loadLang still persists language when localStorage works normally", async () => {
  const storage = new Map();
  await withBrowserStubs(
    {
      fetchImpl: async () => ({ ok: true, async json() { return { title: "Ping Dashboard" }; } }),
      localStorageImpl: {
        setItem(k, v) {
          storage.set(k, v);
        },
      },
    },
    async ({ elements }) => {
      const lang = await loadLang("en");
      assert.equal(lang, "en");
      assert.equal(storage.get("netping.lang"), "en");
      assert.equal(elements[0].textContent, "Ping Dashboard");
    }
  );
});
