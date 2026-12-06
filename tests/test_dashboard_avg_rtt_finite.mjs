import assert from "node:assert/strict";
import test from "node:test";

import { Store } from "../static/js/store.js";

function resetStore() {
  Store.hosts.clear();
  Store.samples.clear();
  Store.groups.clear();
  Store.listeners.clear();
}

test("renderLive computes avg RTT metric using only finite numeric rtt_ms values", async () => {
  const prevDocument = globalThis.document;
  const prevWindow = globalThis.window;
  resetStore();

  const elements = {
    groups: {
      querySelectorAll() { return []; },
      contains() { return false; },
    },
    "metric-active-hosts": { textContent: "" },
    "metric-avg-rtt": { textContent: "" },
    "metric-packets-total": { textContent: "" },
    "metric-packets-sent": { textContent: "" },
    "metric-packets-returned": { textContent: "" },
    "metric-packets-lost": { textContent: "" },
    "metric-stop-percent": { textContent: "", dataset: {} },
  };

  globalThis.document = {
    getElementById(id) {
      return elements[id] ?? null;
    },
    addEventListener() {},
  };
  globalThis.window = {
    addEventListener() {},
    matchMedia() { return { matches: true }; },
  };

  try {
    const { renderLive } = await import(`../static/js/dashboard.js?avg_case=${Date.now()}`);

    Store.setHosts([
      { id: 1, name: "bad-rtt", address: "10.0.0.1", group_name: "lan", target_version: 1 },
      { id: 2, name: "ok-rtt", address: "10.0.0.2", group_name: "lan", target_version: 1 },
    ]);

    // Only non-finite / non-numeric / null / failed samples -> falls back to "-- ms".
    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: Number.NaN });
    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:01Z", success: true, rtt_ms: Number.POSITIVE_INFINITY });
    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:02Z", success: true, rtt_ms: "12.5" });
    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:03Z", success: true, rtt_ms: null });
    Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:04Z", success: false, rtt_ms: 50 });

    renderLive();
    assert.equal(elements["metric-avg-rtt"].textContent, "-- ms");

    // Adding valid finite RTTs (including 0) averages only the valid finite samples: (0 + 10 + 20) / 3 = 10.0 ms.
    Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:05Z", success: true, rtt_ms: 0 });
    Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:06Z", success: true, rtt_ms: 10 });
    Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:07Z", success: true, rtt_ms: 20 });

    renderLive();
    assert.equal(elements["metric-avg-rtt"].textContent, "10.0 ms");
  } finally {
    resetStore();
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
  }
});
