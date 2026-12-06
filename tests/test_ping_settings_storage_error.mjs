import assert from "node:assert/strict";
import test from "node:test";

import { initPingSettings } from "../static/js/ping-settings.js";
import { Store } from "../static/js/store.js";

function makeInput(initialValue = "") {
  const listeners = new Map();
  const props = new Map();
  return {
    value: initialValue,
    placeholder: "",
    disabled: false,
    style: {
      setProperty(name, value) {
        props.set(name, value);
      },
      getPropertyValue(name) {
        return props.get(name) ?? "";
      },
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    async dispatch(type, ev = {}) {
      for (const fn of listeners.get(type) ?? []) {
        await fn(ev);
      }
    },
    blur() {},
    select() {},
  };
}

function makeButton() {
  const listeners = new Map();
  return {
    disabled: false,
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    async click() {
      for (const fn of listeners.get("click") ?? []) {
        await fn();
      }
    },
  };
}

function withDomAndStorage(localStorageImpl, fn) {
  const prevDocument = globalThis.document;
  const prevLocalStorage = globalThis.localStorage;
  const prevHosts = new Map(Store.hosts);

  const intervalInput = makeInput();
  const packetsInput = makeInput();
  const applyButton = makeButton();
  const resultOutput = { textContent: "" };

  const elements = new Map([
    ["hero-interval", intervalInput],
    ["hero-packets", packetsInput],
    ["hero-interval-apply", applyButton],
    ["hero-interval-result", resultOutput],
  ]);

  globalThis.document = {
    getElementById(id) {
      return elements.get(id) ?? null;
    },
  };
  globalThis.localStorage = localStorageImpl;
  Store.hosts.clear();

  return Promise.resolve()
    .then(() => fn({ intervalInput, packetsInput, applyButton, resultOutput }))
    .finally(() => {
      globalThis.document = prevDocument;
      if (prevLocalStorage === undefined) {
        delete globalThis.localStorage;
      } else {
        globalThis.localStorage = prevLocalStorage;
      }
      Store.hosts.clear();
      for (const [k, v] of prevHosts) Store.hosts.set(k, v);
    });
}

test("initPingSettings and handlers do not throw when localStorage throws", async () => {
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

  await withDomAndStorage(throwingStorage, async ({ intervalInput, packetsInput, applyButton, resultOutput }) => {
    initPingSettings();
    assert.equal(intervalInput.value, 1);
    assert.equal(packetsInput.value, 10);

    intervalInput.value = "2.5";
    await intervalInput.dispatch("input");
    assert.equal(intervalInput.style.getPropertyValue("--input-ch"), "3");

    await intervalInput.dispatch("blur");
    assert.equal(intervalInput.value, 2.5);

    packetsInput.value = "25";
    await packetsInput.dispatch("input");
    assert.equal(packetsInput.style.getPropertyValue("--input-ch"), "2");

    await packetsInput.dispatch("blur");
    assert.equal(packetsInput.value, "25");

    await applyButton.click();
    assert.equal(intervalInput.value, 2.5);
    assert.equal(resultOutput.textContent, "ping.interval_unchanged");
  });
});

test("initPingSettings and handlers do not throw when localStorage is unavailable", async () => {
  await withDomAndStorage(undefined, async ({ intervalInput, packetsInput, applyButton }) => {
    initPingSettings();
    assert.equal(intervalInput.value, 1);
    assert.equal(packetsInput.value, 10);

    intervalInput.value = "3";
    await intervalInput.dispatch("input");
    await intervalInput.dispatch("blur");
    assert.equal(intervalInput.value, 3);

    packetsInput.value = "15";
    await packetsInput.dispatch("input");
    await packetsInput.dispatch("blur");
    assert.equal(packetsInput.value, "15");

    await applyButton.click();
    assert.equal(intervalInput.value, 3);
  });
});

test("initPingSettings restores and persists values when localStorage works normally", async () => {
  const backing = new Map([
    ["pingme.interval.v4", "2.5"],
    ["pingme.packets.v4", "12"],
  ]);
  const workingStorage = {
    getItem(k) {
      return backing.has(k) ? backing.get(k) : null;
    },
    setItem(k, v) {
      backing.set(k, String(v));
    },
  };

  await withDomAndStorage(workingStorage, async ({ intervalInput, packetsInput, applyButton }) => {
    initPingSettings();
    assert.equal(intervalInput.value, 2.5);
    assert.equal(packetsInput.value, "12");

    intervalInput.value = "4";
    await intervalInput.dispatch("input");
    assert.equal(backing.get("pingme.interval.v4"), "4");

    intervalInput.value = "999";
    await intervalInput.dispatch("blur");
    assert.equal(intervalInput.value, 60);
    assert.equal(backing.get("pingme.interval.v4"), "60");

    packetsInput.value = "30";
    await packetsInput.dispatch("input");
    assert.equal(backing.get("pingme.packets.v4"), "30");

    packetsInput.value = "5000";
    await packetsInput.dispatch("blur");
    assert.equal(packetsInput.value, "1000");
    assert.equal(backing.get("pingme.packets.v4"), "1000");

    intervalInput.value = "5";
    await applyButton.click();
    assert.equal(backing.get("pingme.interval.v4"), "5");
  });
});
