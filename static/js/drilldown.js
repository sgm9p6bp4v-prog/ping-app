/**
 * Full-screen drill-down for the current target of one host.
 */
import { Store } from "./store.js";
import { t } from "./i18n.js";
import { openEdit } from "./editor.js";
import { escapeAttr } from "./util.js";

const WINDOW_MS = 60_000;
let panel, closeButton, editButton, title, age, latest, lastSuccess, bars;
let currentHostId, opener, previousOverflow, unsubscribe, timer;

export function open(hostId, {trigger = document.activeElement} = {}) {
  const host = Store.hosts.get(Number(hostId));
  if (!host) return;
  if (!panel) buildPanel();
  if (!panel.open) {
    opener = trigger;
    previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.showModal();
    closeButton.focus();
    unsubscribe = Store.subscribe((reason, sampleHostId) => {
      if (reason !== "sample" || sampleHostId === currentHostId) refresh();
    });
    timer = setInterval(refresh, 1000);
  }
  currentHostId = host.id;
  refresh();
}

export function close() {
  if (!panel?.open) return;
  panel.close();
  unsubscribe();
  clearInterval(timer);
  document.body.style.overflow = previousOverflow;
  if (/^#host-\d+$/.test(window.location.hash)) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  const fallback = document.querySelector('[data-host-id="' + currentHostId + '"]');
  const returnTo = opener?.isConnected && opener !== document.body ? opener : fallback;
  returnTo?.focus();
  currentHostId = null;
  opener = null;
}

function buildPanel() {
  panel = document.createElement("dialog");
  panel.className = "drill";
  panel.setAttribute("aria-labelledby", "drill-title");
  panel.innerHTML = `
    <button type="button" class="drill__back" id="drill-close">←</button>
    <button type="button" class="drill__edit" id="drill-edit" data-i18n="drill.edit"></button>
    <div class="drill__copy">
      <h1 class="drill__title" id="drill-title"></h1>
      <p data-i18n="drill.chart_title"></p>
    </div>
    <div class="drill__metric">
      <span data-i18n="drill.current"></span>
      <strong id="drill-last"></strong>
      <span id="drill-age"></span>
      <span id="drill-last-success"></span>
    </div>
    <div class="drill__bars" id="drill-bars" role="img"></div>
  `;
  document.body.appendChild(panel);
  closeButton = panel.querySelector("#drill-close");
  editButton = panel.querySelector("#drill-edit");
  title = panel.querySelector("#drill-title");
  age = panel.querySelector("#drill-age");
  latest = panel.querySelector("#drill-last");
  lastSuccess = panel.querySelector("#drill-last-success");
  bars = panel.querySelector("#drill-bars");
  closeButton.addEventListener("click", close);
  editButton.addEventListener("click", () => {
    const hostId = currentHostId;
    close();
    openEdit(hostId);
  });
  panel.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    if (event.shiftKey && document.activeElement === closeButton) {
      event.preventDefault();
      editButton.focus();
    } else if (!event.shiftKey && document.activeElement === editButton) {
      event.preventDefault();
      closeButton.focus();
    }
  });
}

function refresh() {
  const host = Store.hosts.get(currentHostId);
  if (!host) {
    close();
    return;
  }
  title.textContent = host.name;
  closeButton.setAttribute("aria-label", t("drill.close"));
  for (const element of panel.querySelectorAll("[data-i18n]")) {
    element.textContent = t(element.dataset.i18n);
  }
  const now = Date.now();
  const cutoff = now - WINDOW_MS;
  const entry = Store.samples.get(currentHostId);
  const measured = (entry?.samples ?? [])
    .map(sample => ({sample, time: Date.parse(sample.ts)}))
    .filter(({time}) => time <= now)
    .sort((a, b) => a.time - b.time);
  const current = measured.at(-1);
  const windowSamples = measured.filter(({time}) => time >= cutoff);
  latest.textContent = current?.time >= cutoff ? resultLabel(current.sample) : t("drill.no_sample");
  age.textContent = current ? t("drill.age").replace("{seconds}", Math.floor((now - current.time) / 1000)) : "";
  lastSuccess.textContent = entry?.lastSuccess
    ? t("drill.last_success").replace("{rtt}", resultLabel(entry.lastSuccess))
    : "";
  bars.setAttribute("aria-label", t("drill.chart_title"));
  const max = Math.max(1, ...windowSamples.map(({sample}) => isSuccess(sample) ? sample.rtt_ms : 0));
  bars.innerHTML = windowSamples.map(({sample, time}) => {
    const x = (time - cutoff) / WINDOW_MS * 100;
    const ok = isSuccess(sample);
    const height = ok ? Math.max(2, sample.rtt_ms / max * 100) : 2;
    const className = ok ? "drill__bar" : "drill__bar drill__bar--timeout";
    return '<span class="' + className + '" style="--bar-x:' + x + '%;--bar-height:'
      + height + '%" title="' + escapeAttr(resultLabel(sample)) + '"></span>';
  }).join("");
}

function isSuccess(sample) {
  return sample.success && Number.isFinite(sample.rtt_ms);
}

function resultLabel(sample) {
  return isSuccess(sample) ? sample.rtt_ms.toFixed(1) + " ms" : t("drill.timeout");
}
