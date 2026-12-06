import assert from "node:assert/strict";
import test from "node:test";
import { connect } from "../static/js/ws.js";

function withWsStubs(fn) {
  const prevWebSocket = globalThis.WebSocket;
  const prevSetTimeout = globalThis.setTimeout;
  const prevClearTimeout = globalThis.clearTimeout;
  const prevRandom = Math.random;

  const sockets = [];
  const timers = new Map();
  const clearedTimers = [];
  let nextTimerId = 1;

  class FakeWebSocket {
    constructor(url) {
      this.url = url;
      this.closed = false;
      this._listeners = new Map();
      sockets.push(this);
    }
    addEventListener(type, cb) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(cb);
    }
    emit(type, event = {}) {
      for (const cb of this._listeners.get(type) ?? []) cb(event);
    }
    close() {
      this.closed = true;
    }
  }

  globalThis.WebSocket = FakeWebSocket;
  globalThis.setTimeout = (cb, delay) => {
    const id = nextTimerId++;
    timers.set(id, { cb, delay });
    return id;
  };
  globalThis.clearTimeout = (id) => {
    clearedTimers.push(id);
    timers.delete(id);
  };
  Math.random = () => 0;

  return Promise.resolve()
    .then(() => fn({ sockets, timers, clearedTimers }))
    .finally(() => {
      globalThis.WebSocket = prevWebSocket;
      globalThis.setTimeout = prevSetTimeout;
      globalThis.clearTimeout = prevClearTimeout;
      Math.random = prevRandom;
    });
}

test("stop() cancels pending reconnect timer and prevents reopening WebSocket", async () => {
  await withWsStubs(({ sockets, timers, clearedTimers }) => {
    const states = [];
    const client = connect({
      url: "ws://example.test/ws",
      onMessage() {},
      onState(s) { states.push(s); },
    });

    assert.equal(sockets.length, 1);
    sockets[0].emit("close");
    assert.equal(timers.size, 1);
    const [timerId, pending] = [...timers.entries()][0];

    client.stop();

    assert.deepEqual(clearedTimers, [timerId]);
    assert.equal(timers.size, 0);

    // Even if the timer callback were somehow invoked late, it must not reopen.
    const statesBefore = states.length;
    pending.cb();
    assert.equal(sockets.length, 1);
    assert.equal(states.length, statesBefore);
  });
});

test("valid reconnect and message delivery still work when not stopped", async () => {
  await withWsStubs(({ sockets, timers }) => {
    const states = [];
    const messages = [];
    const client = connect({
      url: "ws://example.test/ws",
      onMessage(m) { messages.push(m); },
      onState(s) { states.push(s); },
    });

    assert.equal(sockets.length, 1);
    sockets[0].emit("open");
    sockets[0].emit("message", { data: JSON.stringify({ type: "ping", ok: true }) });
    assert.deepEqual(messages, [{ type: "ping", ok: true }]);

    sockets[0].emit("close");
    assert.equal(timers.size, 1);
    const [[, pending]] = [...timers.entries()];
    pending.cb();

    assert.equal(sockets.length, 2);
    assert.equal(sockets[1].url, "ws://example.test/ws");

    client.stop();
    assert.equal(sockets[1].closed, true);
    sockets[1].emit("close");
    assert.equal(timers.size, 1); // no new timer scheduled after stop
    assert.deepEqual(states, [
      "disconnected",
      "connected",
      "disconnected",
      "disconnected",
      "disconnected",
    ]);
  });
});
