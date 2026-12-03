import assert from "node:assert/strict";
import {createServer} from "node:http";
import {createRequire} from "node:module";
import {createReadStream, statSync} from "node:fs";
import path from "node:path";
import test, {before, after} from "node:test";

const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || "playwright");
const root = path.resolve("static");
let browser, server, origin;

before(async () => {
  const media = {".html": "text/html", ".js": "text/javascript", ".json": "application/json",
    ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2"};
  server = createServer((request, response) => {
    const url = new URL(request.url, "http://fixture.invalid");
    const filename = path.resolve(root, "." + (url.pathname === "/" ? "/index.html" : url.pathname));
    if (!filename.startsWith(root + path.sep) || !statSync(filename, {throwIfNoEntry: false})?.isFile()) {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, {"Content-Type": media[path.extname(filename)] || "application/octet-stream"});
    createReadStream(filename).pipe(response);
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  origin = "http://127.0.0.1:" + server.address().port;
  browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE || undefined,
    args: ["--disable-background-networking", "--disable-dev-shm-usage"]});
});

after(async () => {
  await browser?.close();
  await new Promise(resolve => server ? server.close(resolve) : resolve());
});

async function fixture(fn, {width = 1280, interval = null, touch = false, fallback = false} = {}) {
  const context = await browser.newContext({viewport: {width, height: 900}, hasTouch: touch});
  const writes = [];
  const hosts = [
    {id: 1, name: "Alpha", address: "192.0.2.10", group_name: "default", interval_s: 5, enabled: true, target_version: 1},
    {id: 2, name: "Beta", address: "192.0.2.11", group_name: "default", interval_s: 30, enabled: true, target_version: 1},
  ];
  try {
    if (interval !== null) {
      await context.addInitScript(value => localStorage.setItem("pingme.interval.v4", value), interval);
    }
    await context.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin) return route.abort();
      const pathname = url.pathname;
      if (!pathname.startsWith("/api/")) return route.continue();
      let json = [];
      let status = 200;
      if (request.method() === "PATCH") {
        const id = Number(pathname.split("/").at(-1));
        writes.push({id, body: request.postDataJSON()});
        status = id === 2 ? 409 : 200;
        json = status === 409 ? {detail: "Fixture rejection"} : Object.assign(hosts[0], writes.at(-1).body);
      } else if (pathname === "/api/hosts") json = hosts;
      else if (pathname === "/api/groups") json = [{name: "default", enabled: true, collapsed: false}];
      else if (pathname === "/api/info") json = {hostname: "fixture", lan_ip: "unavailable", version: "test"};
      else if (pathname === "/api/network/interfaces") {
        json = {selected: "auto", interfaces: [{name: "auto", label: "auto · fixture0"}],
          configured: fallback ? "fixture1" : "auto", fallback};
      }
      else if (pathname === "/api/monitoring") json = {running: true, state: "running"};
      return route.fulfill({status, json});
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    async function waitForSettings() {
      await page.waitForFunction(() => document.getElementById("hero-interval").style.getPropertyValue("--input-ch"));
      await page.waitForLoadState("networkidle");
    }
    await page.goto(origin);
    await waitForSettings();
    await fn(page, writes, waitForSettings);
  } finally { await context.close(); }
}

for (const interval of [null, "7"]) {
  test(`P-D5 startup keeps server intervals (default=${interval})`, async () => {
    await fixture(async (page, writes, waitForSettings) => {
      assert.deepEqual(writes, [], "opening the page PATCHed existing hosts");
      await page.reload();
      await waitForSettings();
      assert.deepEqual(writes, [], "reloading while measuring PATCHed existing hosts");
      await page.locator("#hero-interval").fill("4");
      await page.locator("#hero-interval").blur();
      assert.deepEqual(writes, []);
      await page.locator("#fab-add").click();
      assert.equal(await page.locator("#editor-interval").inputValue(), "4");
      await page.locator("#editor-cancel").click();
      await page.locator("#hero-interval-apply").click();
      await page.waitForFunction(() => document.querySelector("#hero-interval-result")?.textContent.includes("Beta"));
      assert.equal(writes.length, 2);
      const result = await page.locator("#hero-interval-result").innerText();
      assert.match(result, /Saved: Alpha/);
      assert.match(result, /Failed: Beta/);
    }, {interval});
  });
}

test("P-D6 only the current result is prominent and the window uses timestamps", async () => {
  await fixture(async page => {
    await page.evaluate(async () => {
      const {Store} = await import("/js/store.js");
      const {open} = await import("/js/drilldown.js");
      const now = Date.now();
      const sample = (age, ms) => ({host_id: 1, target_version: 1, ts: new Date(now - age).toISOString(),
        success: ms !== null, rtt_ms: ms});
      for (const [age, value] of [[61000, 25], [5000, 10], [200, null]]) Store.addSample(sample(age, value));
      open(1);
    });
    assert.match(await page.locator("#drill-last").innerText(), /Timeout/i);
    assert.match(await page.locator("#drill-last-success").innerText(), /10\.0 ms/);
    assert.equal(await page.locator(".drill__bar").count(), 2);
    await page.evaluate(async () => {
      const {Store} = await import("/js/store.js");
      Store.upsertHost({...Store.hosts.get(1), name: "Renamed"});
      Store.addSample({host_id: 1, target_version: 1, ts: new Date().toISOString(), success: true, rtt_ms: 0});
    });
    assert.equal(await page.locator("#drill-title").innerText(), "Renamed");
    assert.equal(await page.locator("#drill-last").innerText(), "0.0 ms");
  });
});

for (const intervalMs of [200, 5000, 60_000]) {
  test(`P-D6 timestamps at ${intervalMs / 1000}s and after a pause`, async () => {
    await fixture(async page => {
      const now = new Date("2026-01-01T00:02:00Z");
      await page.clock.setFixedTime(now);
      await page.evaluate(async (step) => {
        const {Store} = await import("/js/store.js");
        const {open} = await import("/js/drilldown.js");
        for (let age = 120_000; age >= 0; age -= step) {
          Store.addSample({host_id: 1, target_version: 1, ts: new Date(Date.now() - age).toISOString(),
            success: true, rtt_ms: 3});
        }
        open(1);
      }, intervalMs);
      assert.equal(await page.locator(".drill__bar").count(), 60_000 / intervalMs + 1);
      await page.clock.setFixedTime(new Date(now.getTime() + 61_000));
      await page.waitForFunction(() => document.getElementById("drill-last").textContent === "No recent sample");
      assert.equal(await page.locator(".drill__bar").count(), 0);
      assert.match(await page.locator("#drill-age").innerText(), /61 s/);
      assert.match(await page.locator("#drill-last-success").innerText(), /3\.0 ms/);
    });
  });
}

test("P-D1 browser clears old samples and ignores delayed sample frames", async () => {
  await fixture(async page => {
    await page.evaluate(async () => {
      const {Store} = await import("/js/store.js");
      const {open} = await import("/js/drilldown.js");
      const sample = {host_id: 1, target_version: 1, ts: new Date().toISOString(),
        success: true, rtt_ms: 17};
      Store.addSample(sample);
      open(1);
      Store.upsertHost({...Store.hosts.get(1), address: "192.0.2.50", target_version: 2});
      Store.addSample(sample);
    });
    assert.equal(await page.locator("#drill-last").innerText(), "No recent sample");
    assert.equal(await page.locator("#drill-last-success").innerText(), "");
    assert.equal(await page.locator(".drill__bar").count(), 0);
  });
});

test("P-D8 hero identifies the missing configured adapter and effective route", async () => {
  await fixture(async page => {
    const text = await page.locator("#hero-host-target").innerText();
    assert.match(text, /fixture1 unavailable.*auto.*fixture0/);
  }, {fallback: true});
});

for (const width of [375, 1280]) {
  test(`P-D7 direct edit and focus isolation at ${width}px`, async () => {
    await fixture(async page => {
      if (process.env.PING_VISUAL === "1") {
        await page.screenshot({path: path.join(process.env.PING_BROWSER_EVIDENCE || ".", `ping-hero-${width}.png`), animations: "disabled"});
      }
      const card = page.locator('[data-host-id="1"]').first();
      await card.focus();
      if (width === 375) await card.tap();
      else await page.keyboard.press("Enter");
      assert.equal(await page.evaluate(() => document.activeElement.id), "drill-close");
      for (let index = 0; index < 3; index++) {
        await page.keyboard.press("Tab");
        assert.ok(await page.evaluate(() => Boolean(document.activeElement.closest("dialog[open]"))));
      }
      assert.equal(await page.getByRole("dialog", {name: "Alpha"}).count(), 1);
      if (process.env.PING_VISUAL === "1") {
        await page.evaluate(async () => {
          const {Store} = await import("/js/store.js");
          for (let index = 30; index >= 0; index--) {
            const last = index === 0;
            Store.addSample({host_id: 1, target_version: 1, ts: new Date(Date.now() - index * 1900).toISOString(),
              success: !last, rtt_ms: last ? null : 8 + (index * 7) % 18});
          }
        });
        await page.screenshot({path: path.join(process.env.PING_BROWSER_EVIDENCE || ".", `ping-details-${width}.png`), animations: "disabled"});
      }
      await page.keyboard.press("Escape");
      assert.equal(await page.evaluate(() => document.activeElement.dataset.hostId), "1");
      if (width === 375) await card.tap();
      else await page.keyboard.press("Enter");
      if (width === 375) await page.locator("#drill-edit").tap();
      else await page.locator("#drill-edit").click();
      assert.equal(await page.locator("#editor-name").inputValue(), "Alpha");
    }, {width, touch: width === 375});
  });
}
