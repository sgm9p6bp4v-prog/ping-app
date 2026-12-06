import assert from "node:assert/strict";
import test from "node:test";
import { Store } from "../static/js/store.js";

test("IP view sorts numeric-looking hostnames after valid IP addresses", async () => {
  const prevDocument = globalThis.document;
  const prevWindow = globalThis.window;
  const prevRaf = globalThis.requestAnimationFrame;
  const groups = {
    dataset: {},
    style: { setProperty() {} },
    querySelectorAll() { return []; },
    contains() { return false; },
  };
  globalThis.document = {
    getElementById(id) { return id === "groups" ? groups : null; },
    addEventListener() {},
  };
  globalThis.window = { addEventListener() {}, matchMedia() { return { matches: true }; } };
  globalThis.requestAnimationFrame = () => 1;
  Store.hosts.clear();
  Store.samples.clear();
  try {
    const { setViewMode, render } = await import(
      `../static/js/dashboard.js?numeric_hostname=${Date.now()}`
    );
    Store.setHosts([
      { id: 1, name: "valid", address: "1.0.0.1", group_name: "default" },
      {
        id: 2, name: "numeric-hostname-leading-zero", address: "000.0.0.1",
        group_name: "default",
      },
      {
        id: 3, name: "numeric-hostname-overflow", address: "256.0.0.1",
        group_name: "default",
      },
      { id: 4, name: "valid-later-ip", address: "2.0.0.1", group_name: "default" },
    ]);
    setViewMode("ip");
    render();
    const positions = [1, 4, 2, 3].map((id) =>
      groups.innerHTML.indexOf(`data-host-id=\"${id}\"`)
    );
    assert.ok(positions.every((position, index) => index === 0 || positions[index - 1] < position));
  } finally {
    Store.hosts.clear();
    Store.samples.clear();
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
    if (prevRaf === undefined) delete globalThis.requestAnimationFrame;
    else globalThis.requestAnimationFrame = prevRaf;
  }
});
