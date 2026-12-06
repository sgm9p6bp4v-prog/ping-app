import assert from "node:assert/strict";
import test from "node:test";
import { loadLang, t } from "../static/js/i18n.js";

function withBrowserStubs(fetchImpl, elementKeys, fn) {
  const prevFetch = globalThis.fetch;
  const prevDocument = globalThis.document;
  const prevLocalStorage = globalThis.localStorage;

  const elements = elementKeys.map((key) => ({
    getAttribute(name) {
      return name === "data-i18n" ? key : null;
    },
    textContent: "initial",
  }));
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

test("t() ignores Object.prototype keys and falls back properly", async () => {
  await withBrowserStubs(
    async () => ({ ok: true, async json() { return { greeting: "Hello" }; } }),
    [],
    async () => {
      await loadLang("en");
      assert.equal(t("toString", "Fallback"), "Fallback");
      assert.equal(t("constructor"), "constructor");
      assert.equal(t("valueOf", "Fallback"), "Fallback");
      assert.equal(t("missing.key", "Fallback"), "Fallback");
      assert.equal(t("missing.key"), "missing.key");
      assert.equal(t("greeting", "Fallback"), "Hello");
    }
  );
});

test("applyDict() does not overwrite elements for Object.prototype keys", async () => {
  await withBrowserStubs(
    async () => ({ ok: true, async json() { return { title: "Ping Dashboard" }; } }),
    ["toString", "constructor", "title"],
    async ({ elements }) => {
      await loadLang("en");
      assert.equal(elements[0].textContent, "initial");
      assert.equal(elements[1].textContent, "initial");
      assert.equal(elements[2].textContent, "Ping Dashboard");
    }
  );
});
