import assert from "node:assert/strict";
import test from "node:test";

import { Store } from "../static/js/store.js";

function resetStore() {
  Store.hosts.clear();
  Store.samples.clear();
  Store.groups.clear();
  Store.listeners.clear();
}

function createFakeCard(hostId) {
  const rttEl = { innerHTML: "" };
  const statusEl = { textContent: "" };
  return {
    dataset: { hostId: String(hostId) },
    setAttribute() {},
    querySelector(selector) {
      if (selector === ".host-card__rtt") return rttEl;
      if (selector === ".host-card__status") return statusEl;
      return null;
    },
    rttEl,
    statusEl,
  };
}

test("renderLive handles non-finite and non-numeric rtt_ms without throwing or rendering NaN/Infinity", async () => {
  const prevDocument = globalThis.document;
  const prevWindow = globalThis.window;
  resetStore();

  const card1 = createFakeCard(1);
  const card2 = createFakeCard(2);
  const card3 = createFakeCard(3);
  const card4 = createFakeCard(4);
  const card5 = createFakeCard(5);
  const cards = [card1, card2, card3, card4, card5];

  const groupsEl = {
    querySelectorAll(selector) {
      if (selector === "[data-host-id]") return cards;
      return [];
    },
    contains() { return false; },
  };

  globalThis.document = {
    getElementById(id) {
      if (id === "groups") return groupsEl;
      return null;
    },
    addEventListener() {},
  };
  globalThis.window = {
    addEventListener() {},
    matchMedia() { return { matches: true }; },
  };

  try {
    const { renderLive } = await import(`../static/js/dashboard.js?case=${Date.now()}`);

    Store.setHosts([
      { id: 1, name: "str-rtt", address: "10.0.0.1", group_name: "lan", target_version: 1 },
      { id: 2, name: "nan-rtt", address: "10.0.0.2", group_name: "lan", target_version: 1 },
      { id: 3, name: "inf-rtt", address: "10.0.0.3", group_name: "lan", target_version: 1 },
      { id: 4, name: "null-rtt", address: "10.0.0.4", group_name: "lan", target_version: 1 },
      { id: 5, name: "ok-rtt", address: "10.0.0.5", group_name: "lan", target_version: 1 },
    ]);

    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: "12.5" });
    Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: Number.NaN });
    Store.addSample({ host_id: 3, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: Number.POSITIVE_INFINITY });
    Store.addSample({ host_id: 4, target_version: 1, ts: "2026-12-06T10:00:00Z", success: false, rtt_ms: null });
    Store.addSample({ host_id: 5, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: 12.34 });

    renderLive();

    // Non-numeric / non-finite / null RTTs fall back to em-dash instead of throwing or rendering NaN/Infinity.
    assert.equal(card1.rttEl.innerHTML, "—");
    assert.equal(card2.rttEl.innerHTML, "—");
    assert.equal(card3.rttEl.innerHTML, "—");
    assert.equal(card4.rttEl.innerHTML, "—");

    // Valid finite RTTs remain formatted to 1 decimal place with the ms unit.
    assert.match(card5.rttEl.innerHTML, /^12\.3<small /);

    // Zero RTT is a valid finite number and stays formatted as 0.0 ms.
    Store.addSample({ host_id: 5, target_version: 1, ts: "2026-12-06T10:00:01Z", success: true, rtt_ms: 0 });
    renderLive();
    assert.match(card5.rttEl.innerHTML, /^0\.0<small /);
  } finally {
    resetStore();
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
  }
});
