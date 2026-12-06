import assert from "node:assert/strict";
import test from "node:test";

function createFakeEl() {
  return {
    textContent: "",
    disabled: false,
    dataset: {},
    addEventListener() {},
  };
}

test("monitoring countdown clears instead of rendering NaN:NaN on invalid expires_at", async () => {
  const prevDocument = globalThis.document;
  const prevWindow = globalThis.window;

  const elements = {
    "monitoring-toggle": createFakeEl(),
    "monitoring-state": createFakeEl(),
    "monitoring-countdown": createFakeEl(),
  };

  globalThis.document = {
    getElementById(id) {
      return elements[id] ?? null;
    },
  };
  globalThis.window = {
    dispatchEvent() {},
  };

  let onWsState = null;
  try {
    ({ onWsState } = await import(`../static/js/monitoring.js?case=${Date.now()}`));

    // Invalid expires_at must not render "NaN:NaN".
    onWsState({ active: true, expires_at: "not-a-valid-date" });
    assert.equal(elements["monitoring-countdown"].textContent, "");

    // Valid future expires_at still formats as MM:SS.
    const futureIso = new Date(Date.now() + 65_000).toISOString();
    onWsState({ active: true, expires_at: futureIso });
    assert.match(elements["monitoring-countdown"].textContent, /^01:0[45]$/);

    // Past expires_at still clamps to "00:00".
    const pastIso = new Date(Date.now() - 5_000).toISOString();
    onWsState({ active: true, expires_at: pastIso });
    assert.equal(elements["monitoring-countdown"].textContent, "00:00");

    // Stopping clears the interval and countdown.
    onWsState({ active: false, expires_at: null });
    assert.equal(elements["monitoring-countdown"].textContent, "");
  } finally {
    if (onWsState) onWsState({ active: false, expires_at: null });
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
  }
});
