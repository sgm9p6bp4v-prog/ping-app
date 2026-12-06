import test from "node:test";
import assert from "node:assert/strict";

import { Store } from "../static/js/store.js";

function resetStore() {
  Store.hosts.clear();
  Store.samples.clear();
  Store.groups.clear();
  Store.listeners.clear();
}

test("upsertGroup escalates to structure when next adds an Object.prototype key name as own property", () => {
  resetStore();
  const reasons = [];
  Store.subscribe((reason) => reasons.push(reason));

  Store.upsertGroup({ name: "lan", enabled: true, collapsed: false });
  assert.deepEqual(reasons, ["structure"]);

  // Adding an own key whose name exists on Object.prototype (e.g. "toString")
  // must be detected as a change over the union of own keys.
  Store.upsertGroup({ name: "lan", enabled: true, collapsed: false, toString: "custom" });
  assert.deepEqual(reasons, ["structure", "structure"]);
});

test("upsertGroup keeps identical payloads on cheap path and detects normal own-key changes", () => {
  resetStore();
  const reasons = [];
  Store.subscribe((reason) => reasons.push(reason));

  Store.upsertGroup({ name: "lan", enabled: true, collapsed: false });
  Store.upsertGroup({ name: "lan", enabled: true, collapsed: false });
  Store.upsertGroup({ name: "lan", enabled: true, collapsed: true });
  Store.upsertGroup({ name: "lan", enabled: true, collapsed: true, extra: 1 });
  Store.upsertGroup({ name: "lan", enabled: true, collapsed: true });

  assert.deepEqual(reasons, ["structure", "group", "structure", "structure", "structure"]);
});
