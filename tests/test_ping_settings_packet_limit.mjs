import test from "node:test";
import assert from "node:assert/strict";

import { getPacketLimit } from "../static/js/ping-settings.js";

function withGlobals({ documentImpl, localStorageImpl }, fn) {
  const prevDocument = globalThis.document;
  const prevLocalStorage = globalThis.localStorage;

  if (documentImpl === undefined) {
    delete globalThis.document;
  } else {
    globalThis.document = documentImpl;
  }

  if (localStorageImpl === undefined) {
    delete globalThis.localStorage;
  } else {
    globalThis.localStorage = localStorageImpl;
  }

  try {
    return fn();
  } finally {
    if (prevDocument === undefined) {
      delete globalThis.document;
    } else {
      globalThis.document = prevDocument;
    }
    if (prevLocalStorage === undefined) {
      delete globalThis.localStorage;
    } else {
      globalThis.localStorage = prevLocalStorage;
    }
  }
}

test("getPacketLimit falls back to null when input is missing and localStorage throws", () => {
  const result = withGlobals(
    {
      documentImpl: { getElementById: () => null },
      localStorageImpl: {
        getItem() {
          throw new Error("storage blocked");
        },
      },
    },
    () => getPacketLimit(),
  );
  assert.equal(result, null);
});

test("getPacketLimit falls back to null when input is missing and localStorage is unavailable", () => {
  const result = withGlobals(
    {
      documentImpl: { getElementById: () => null },
      localStorageImpl: undefined,
    },
    () => getPacketLimit(),
  );
  assert.equal(result, null);
});

test("getPacketLimit reads localStorage when document is unavailable", () => {
  const result = withGlobals(
    {
      documentImpl: undefined,
      localStorageImpl: {
        getItem(key) {
          return key === "pingme.packets.v4" ? "12" : null;
        },
      },
    },
    () => getPacketLimit(),
  );
  assert.equal(result, 12);
});

test("getPacketLimit preserves valid DOM input and localStorage fallback behavior", () => {
  const fromInput = withGlobals(
    {
      documentImpl: {
        getElementById(id) {
          return id === "hero-packets" ? { value: "25" } : null;
        },
      },
      localStorageImpl: {
        getItem() {
          return "5";
        },
      },
    },
    () => getPacketLimit(),
  );
  assert.equal(fromInput, 25);

  const infinityInput = withGlobals(
    {
      documentImpl: {
        getElementById(id) {
          return id === "hero-packets" ? { value: "∞" } : null;
        },
      },
      localStorageImpl: undefined,
    },
    () => getPacketLimit(),
  );
  assert.equal(infinityInput, null);

  const fromStorage = withGlobals(
    {
      documentImpl: { getElementById: () => null },
      localStorageImpl: {
        getItem(key) {
          return key === "pingme.packets.v4" ? "15" : null;
        },
      },
    },
    () => getPacketLimit(),
  );
  assert.equal(fromStorage, 15);
});
