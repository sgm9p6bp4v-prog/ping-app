import assert from "node:assert/strict";
import test from "node:test";

import { Store } from "../static/js/store.js";

function resetStore() {
  Store.hosts.clear();
  Store.samples.clear();
  Store.groups.clear();
  Store.listeners.clear();
}

test("addSample ignores non-finite rtt_ms in recomputeStats instead of poisoning avg/min/max", () => {
  resetStore();
  Store.setHosts([{ id: 1, name: "gw", address: "192.168.1.1", group_name: "lan", target_version: 1 }]);

  Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: 10 });
  Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:01Z", success: true, rtt_ms: Number.NaN });
  Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:02Z", success: true, rtt_ms: Number.POSITIVE_INFINITY });
  Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:03Z", success: true, rtt_ms: "20" });
  Store.addSample({ host_id: 1, target_version: 1, ts: "2026-12-06T10:00:04Z", success: true, rtt_ms: 20 });

  const entry = Store.samples.get(1);
  assert.equal(entry.stats.avg, 15);
  assert.equal(entry.stats.min, 10);
  assert.equal(entry.stats.max, 20);
  assert.equal(entry.stats.sent, 5);
  assert.equal(entry.stats.failed, 0);
});

test("addSample preserves valid finite, zero, null, and failed rtt_ms stats", () => {
  resetStore();
  Store.setHosts([{ id: 2, name: "dns", address: "1.1.1.1", group_name: "wan", target_version: 1 }]);

  Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:00Z", success: true, rtt_ms: 0 });
  Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:01Z", success: true, rtt_ms: 12.5 });
  Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:02Z", success: true, rtt_ms: null });
  Store.addSample({ host_id: 2, target_version: 1, ts: "2026-12-06T10:00:03Z", success: false, rtt_ms: null });

  const entry = Store.samples.get(2);
  assert.equal(entry.stats.avg, 6.25);
  assert.equal(entry.stats.min, 0);
  assert.equal(entry.stats.max, 12.5);
  assert.equal(entry.stats.sent, 4);
  assert.equal(entry.stats.failed, 1);
  assert.equal(entry.stats.lossPct, 25);
});
