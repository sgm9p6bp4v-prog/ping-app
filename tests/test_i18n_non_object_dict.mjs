import assert from "node:assert/strict";
import test from "node:test";
import { loadLang, t } from "../static/js/i18n.js";

function withBrowserStubs(fetchImpl, fn) {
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
  const storage = new Map();

  globalThis.fetch = fetchImpl;
  globalThis.document = {
    documentElement: { lang: "" },
    querySelectorAll() {
      return elements;
    },
  };
  globalThis.localStorage = {
    setItem(k, v) {
      storage.set(k, v);
    },
    getItem(k) {
      return storage.get(k) ?? null;
    },
  };

  return Promise.resolve()
    .then(() => fn({ elements, storage }))
    .finally(() => {
      globalThis.fetch = prevFetch;
      globalThis.document = prevDocument;
      globalThis.localStorage = prevLocalStorage;
    });
}

test("loadLang falls back to empty dict when JSON payload is null", async () => {
  await withBrowserStubs(
    async () => ({ ok: true, async json() { return null; } }),
    async ({ elements }) => {
      const lang = await loadLang("en");
      assert.equal(lang, "en");
      assert.equal(t("title", "Fallback"), "Fallback");
      assert.equal(elements[0].textContent, "initial");
    }
  );
});

test("loadLang falls back to empty dict when JSON payload is an array or primitive", async () => {
  for (const badPayload of [[], "not-an-object", 42]) {
    await withBrowserStubs(
      async () => ({ ok: true, async json() { return badPayload; } }),
      async () => {
        const lang = await loadLang("en");
        assert.equal(lang, "en");
        assert.equal(t("length", "Fallback"), "Fallback");
      }
    );
  }
});

test("loadLang falls back to empty dict when response is not ok", async () => {
  await withBrowserStubs(
    async () => ({ ok: false, async json() { return { title: "Ignored" }; } }),
    async ({ elements }) => {
      const lang = await loadLang("it");
      assert.equal(lang, "it");
      assert.equal(t("title", "Fallback"), "Fallback");
      assert.equal(elements[0].textContent, "initial");
    }
  );
});

test("loadLang applies valid dictionary and persists language", async () => {
  await withBrowserStubs(
    async () => ({ ok: true, async json() { return { title: "Ping Dashboard" }; } }),
    async ({ elements, storage }) => {
      const lang = await loadLang("en");
      assert.equal(lang, "en");
      assert.equal(t("title", "Fallback"), "Ping Dashboard");
      assert.equal(elements[0].textContent, "Ping Dashboard");
      assert.equal(storage.get("netping.lang"), "en");
    }
  );
});
