import test from "node:test";
import assert from "node:assert/strict";

test("onCardPointerMove ignores zero-size cards instead of setting NaN/Infinity CSS vars", async () => {
  const docListeners = new Map();
  const rootProps = new Map();

  globalThis.window = {
    innerWidth: 1280,
    innerHeight: 720,
    scrollY: 0,
    matchMedia: () => ({ matches: false }),
    addEventListener: () => {},
  };
  globalThis.document = {
    documentElement: {
      style: {
        setProperty: (k, v) => rootProps.set(k, v),
      },
    },
    body: {
      classList: { add: () => {}, remove: () => {} },
    },
    querySelectorAll: () => [],
    addEventListener: (type, fn) => {
      docListeners.set(type, fn);
    },
  };
  globalThis.IntersectionObserver = class {
    observe() {}
  };
  globalThis.requestAnimationFrame = (cb) => {
    cb();
    return 1;
  };

  const { initMotion } = await import("../static/js/motion.js");
  initMotion();

  const onPointerMove = docListeners.get("pointermove");
  assert.equal(typeof onPointerMove, "function");

  // Zero-width / zero-height card must not receive NaN or Infinity CSS custom properties
  for (const rect of [
    { left: 0, top: 0, width: 0, height: 100 },
    { left: 0, top: 0, width: 100, height: 0 },
    { left: 0, top: 0, width: 0, height: 0 },
  ]) {
    const props = new Map();
    const card = {
      getBoundingClientRect: () => rect,
      style: { setProperty: (k, v) => props.set(k, v) },
    };
    onPointerMove({
      clientX: 10,
      clientY: 20,
      target: { closest: (sel) => (sel === ".host-card" ? card : null) },
    });
    assert.equal(props.size, 0, `expected no CSS vars set for rect ${JSON.stringify(rect)}, got ${JSON.stringify([...props])}`);
  }

  // Valid non-zero card continues to compute expected tilt and pointer percentages
  const validProps = new Map();
  const validCard = {
    getBoundingClientRect: () => ({ left: 100, top: 50, width: 200, height: 100 }),
    style: { setProperty: (k, v) => validProps.set(k, v) },
  };
  onPointerMove({
    clientX: 200,
    clientY: 100,
    target: { closest: (sel) => (sel === ".host-card" ? validCard : null) },
  });
  assert.equal(validProps.get("--card-x"), "50%");
  assert.equal(validProps.get("--card-y"), "50%");
  assert.equal(validProps.get("--card-tilt-x"), "0deg");
  assert.equal(validProps.get("--card-tilt-y"), "0deg");
});
