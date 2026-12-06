import test from "node:test";
import assert from "node:assert/strict";

import { getPingDefaults } from "../static/js/ping-settings.js";

function withLocalStorage(entries, fn) {
  const prev = globalThis.localStorage;
  globalThis.localStorage = {
    getItem(key) {
      return Object.hasOwn(entries, key) ? entries[key] : null;
    },
  };
  try {
    return fn();
  } finally {
    if (prev === undefined) {
      delete globalThis.localStorage;
    } else {
      globalThis.localStorage = prev;
    }
  }
}

test("getPingDefaults falls back to 1s when stored interval is empty or whitespace", () => {
  const emptyResult = withLocalStorage({ "pingme.interval.v4": "" }, () => getPingDefaults());
  assert.equal(emptyResult.interval, 1);

  const spaceResult = withLocalStorage({ "pingme.interval.v4": "   " }, () => getPingDefaults());
  assert.equal(spaceResult.interval, 1);
});

test("getPingDefaults preserves fallback and clamping for null, invalid, and valid intervals", () => {
  assert.equal(withLocalStorage({}, () => getPingDefaults()).interval, 1);
  assert.equal(withLocalStorage({ "pingme.interval.v4": "abc" }, () => getPingDefaults()).interval, 1);
  assert.equal(withLocalStorage({ "pingme.interval.v4": "2.5" }, () => getPingDefaults()).interval, 2.5);
  assert.equal(withLocalStorage({ "pingme.interval.v4": "0,5" }, () => getPingDefaults()).interval, 0.5);
  assert.equal(withLocalStorage({ "pingme.interval.v4": "0.1" }, () => getPingDefaults()).interval, 0.2);
  assert.equal(withLocalStorage({ "pingme.interval.v4": "120" }, () => getPingDefaults()).interval, 60);
});

test("getPingDefaults falls back when localStorage is unavailable", () => {
  const prev = globalThis.localStorage;
  try {
    delete globalThis.localStorage;
    assert.deepEqual(getPingDefaults(), { interval: 1, packets: null });
  } finally {
    if (prev !== undefined) globalThis.localStorage = prev;
  }
});

test("getPingDefaults falls back when localStorage access throws and preserves valid values", () => {
  const prev = globalThis.localStorage;
  globalThis.localStorage = { getItem() { throw new Error("storage blocked"); } };
  try {
    assert.deepEqual(getPingDefaults(), { interval: 1, packets: null });
  } finally {
    if (prev === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = prev;
  }
  assert.deepEqual(
    withLocalStorage({ "pingme.interval.v4": "2.5", "pingme.packets.v4": "8" }, getPingDefaults),
    { interval: 2.5, packets: 8 },
  );
});
